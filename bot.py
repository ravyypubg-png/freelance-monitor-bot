"""Telegram-бот: мониторит биржи фриланса и присылает подходящие заказы."""

from __future__ import annotations

import argparse
import html
import logging
import os
import sqlite3
import sys
import time
from datetime import datetime
from typing import Dict, Iterable, List, Optional

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from matching import find_keyword, make_snippet
from sources import SOURCES, Listing, Source, fetch_source


load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "bot.db")
LOG_PATH = os.path.join(BASE_DIR, "bot.log")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CHAT_ID = os.getenv("TELEGRAM_CHAT_ID", "").strip()
TELEGRAM_PROXY = os.getenv("TELEGRAM_PROXY", "").strip()
JINA_READER = os.getenv("JINA_READER", os.getenv("JINA_FALLBACK", "true")).strip().lower() not in (
    "0", "false", "no", "нет",
)
JINA_API_KEY = os.getenv("JINA_API_KEY", "").strip()
POLL_INTERVAL = max(60, int(os.getenv("POLL_INTERVAL", "150")))
SEND_EXISTING = os.getenv("SEND_EXISTING_ON_FIRST_RUN", "false").strip().lower() in ("1", "true", "yes", "да")

log = logging.getLogger("freelance-bot")


def setup_logging() -> None:
    # Чтобы кириллица, ₽ и эмодзи не роняли print/log в консоли Windows.
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except (ValueError, OSError):
                pass

    formatter = logging.Formatter("%(asctime)s | %(levelname)s | %(message)s", "%Y-%m-%d %H:%M:%S")
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    if root.handlers:
        return

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(formatter)
    root.addHandler(console)

    file_handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
    file_handler.setFormatter(formatter)
    root.addHandler(file_handler)


class Storage:
    def __init__(self, path: str = DB_PATH):
        self.conn = sqlite3.connect(path)
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS seen (
                source TEXT NOT NULL,
                external_id TEXT NOT NULL,
                url TEXT NOT NULL,
                title TEXT NOT NULL,
                first_seen TEXT NOT NULL,
                PRIMARY KEY (source, external_id)
            );
            CREATE TABLE IF NOT EXISTS subscribers (
                chat_id INTEGER PRIMARY KEY,
                added_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS meta (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def is_seen(self, item: Listing) -> bool:
        cur = self.conn.execute(
            "SELECT 1 FROM seen WHERE source = ? AND external_id = ?",
            (item.source, item.external_id),
        )
        return cur.fetchone() is not None

    def mark_seen(self, item: Listing) -> None:
        self.conn.execute(
            "INSERT OR IGNORE INTO seen(source, external_id, url, title, first_seen) VALUES(?, ?, ?, ?, ?)",
            (item.source, item.external_id, item.url, item.title, datetime.now().isoformat(timespec="seconds")),
        )

    def get_meta(self, key: str, default: str = "") -> str:
        cur = self.conn.execute("SELECT value FROM meta WHERE key = ?", (key,))
        row = cur.fetchone()
        return row[0] if row else default

    def set_meta(self, key: str, value: str) -> None:
        self.conn.execute(
            "INSERT INTO meta(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    def add_subscriber(self, chat_id: int) -> bool:
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO subscribers(chat_id, added_at) VALUES(?, ?)",
            (chat_id, datetime.now().isoformat(timespec="seconds")),
        )
        self.conn.commit()
        return cur.rowcount > 0

    def remove_subscriber(self, chat_id: int) -> bool:
        cur = self.conn.execute("DELETE FROM subscribers WHERE chat_id = ?", (chat_id,))
        self.conn.commit()
        return cur.rowcount > 0

    def subscribers(self) -> List[int]:
        return [row[0] for row in self.conn.execute("SELECT chat_id FROM subscribers ORDER BY added_at")]

    def commit(self) -> None:
        self.conn.commit()


class Telegram:
    def __init__(self, token: str, proxy: str = ""):
        self.token = token
        self.session = requests.Session()
        if proxy:
            self.session.proxies.update({"http": proxy, "https": proxy})
        self.base = f"https://api.telegram.org/bot{token}"

    def api(self, method: str, request_timeout: int = 35, **params):
        try:
            response = self.session.post(f"{self.base}/{method}", json=params, timeout=request_timeout)
        except requests.RequestException as exc:
            # Не пишем URL запроса в лог: в нём содержится токен бота.
            raise RuntimeError(f"Telegram {method}: сетевая ошибка ({type(exc).__name__})") from None
        try:
            payload = response.json()
        except ValueError:
            raise RuntimeError(f"Telegram {method}: HTTP {response.status_code}, ответ не JSON") from None
        if not payload.get("ok"):
            raise RuntimeError(payload.get("description", f"Telegram API error in {method}"))
        return payload["result"]

    def get_updates(self, offset: Optional[int], timeout: int = 25):
        params = {"timeout": timeout, "allowed_updates": ["message"]}
        if offset is not None:
            params["offset"] = offset
        return self.api("getUpdates", request_timeout=timeout + 10, **params)

    def send(self, chat_id: int, text: str) -> None:
        self.api(
            "sendMessage",
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            disable_web_page_preview=False,
        )


def source_name(key: str) -> str:
    for source in SOURCES:
        if source.key == key:
            return source.name
    return key


def format_listing(item: Listing, keyword: str = "") -> str:
    lines = [
        f"🆕 <b>{html.escape(item.title)}</b>",
        f"📍 {html.escape(source_name(item.source))}",
    ]
    if item.price:
        lines.append(f"💰 {html.escape(item.price)}")

    snippet = make_snippet(item.description, keyword) if keyword else make_snippet(item.description, "")
    if snippet and snippet.lower() not in item.title.lower():
        lines.append(html.escape(snippet))

    url = html.escape(item.url, quote=True)
    lines.append(f'🔗 <a href="{url}">Открыть объявление</a>')
    return "\n".join(lines)


def build_session() -> requests.Session:
    session = requests.Session()
    session.headers.update({
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/131.0.0.0 Safari/537.36"
        ),
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "ru-RU,ru;q=0.9,en-US;q=0.8,en;q=0.7",
        "Cache-Control": "no-cache",
    })
    retry = Retry(
        total=2,
        backoff_factor=1.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset(["GET"]),
    )
    session.mount("https://", HTTPAdapter(max_retries=retry))
    session.mount("http://", HTTPAdapter(max_retries=retry))
    return session


def notify_subscribers(telegram: Telegram, storage: Storage, item: Listing, keyword: str) -> None:
    text = format_listing(item, keyword)
    for chat_id in storage.subscribers():
        try:
            telegram.send(chat_id, text)
            log.info("Отправлено в %s: [%s] %s", chat_id, item.source, item.title)
        except Exception as exc:
            log.error("Не удалось отправить в %s: %s", chat_id, exc)


def run_cycle(session: requests.Session, telegram: Optional[Telegram], storage: Storage) -> None:
    """Один проход по всем источникам."""
    for source in SOURCES:
        seeded = storage.get_meta(f"seeded:{source.key}") == "1"
        try:
            items = fetch_source(
                session,
                source,
                use_jina=JINA_READER,
                jina_api_key=JINA_API_KEY,
            )
        except Exception as exc:
            log.error("%s: ошибка загрузки — %s", source.name, exc)
            continue

        if not items:
            continue

        if not seeded:
            # Первый успешный запуск: не засыпаем старыми объявлениями.
            if SEND_EXISTING:
                for item in items:
                    keyword = find_keyword(item.search_text)
                    if keyword and not storage.is_seen(item):
                        if telegram is not None:
                            notify_subscribers(telegram, storage, item, keyword)
                        else:
                            log.info("[DRY-RUN] %s | %s | %s", source.name, item.title, keyword)
            for item in items:
                storage.mark_seen(item)
            storage.set_meta(f"seeded:{source.key}", "1")
            storage.commit()
            log.info("%s: стартовая синхронизация завершена (%d объявлений)", source.name, len(items))
            continue

        for item in items:
            if storage.is_seen(item):
                continue

            keyword = find_keyword(item.search_text)
            if keyword:
                log.info("Найдено: [%s] %s (%s)", source.name, item.title, keyword)
                if telegram is not None:
                    notify_subscribers(telegram, storage, item, keyword)
                else:
                    log.info("[DRY-RUN] %s | %s | %s", item.url, item.title, keyword)

            storage.mark_seen(item)
        storage.commit()


def debug_once() -> int:
    """Печатает текущие совпадения и выходит. Telegram не нужен."""
    session = build_session()
    total = 0
    for source in SOURCES:
        print(f"\n=== {source.name} ===")
        try:
            items = fetch_source(
                session,
                source,
                use_jina=JINA_READER,
                jina_api_key=JINA_API_KEY,
            )
        except Exception as exc:
            print(f"Ошибка загрузки: {exc}")
            continue
        found = 0
        for item in items:
            keyword = find_keyword(item.search_text)
            if keyword:
                found += 1
                total += 1
                print(f"- {item.title} [{keyword}]")
                print(f"  {item.url}")
        print(f"Совпадений: {found} из {len(items)}")
    print(f"\nВсего совпадений: {total}")
    return 0


def handle_message(telegram: Telegram, storage: Storage, message: Dict) -> None:
    chat = message.get("chat") or {}
    chat_id = chat.get("id")
    text = (message.get("text") or "").strip()
    if not chat_id or not text:
        return

    command = text.split()[0].split("@")[0].lower()
    if command == "/start":
        new = storage.add_subscriber(chat_id)
        telegram.send(
            chat_id,
            "✅ Подписка активна.\n\n"
            "Буду присылать новые объявления с ключевыми словами "
            "«парсер», «сбор данных», «parser», «scraper», "
            "«телеграм-бот», «бот для Telegram», «тг бот», «aiogram», "
            "«Max-бот», «бот для Max» и похожими.\n"
            f"Проверка источников — каждые {POLL_INTERVAL} сек.\n\n"
            "Команды: /stop — отписаться, /status — состояние.",
        )
        log.info("Подписчик %s %s", chat_id, "добавлен" if new else "уже был")
    elif command == "/stop":
        removed = storage.remove_subscriber(chat_id)
        telegram.send(chat_id, "🔕 Подписка отключена." if removed else "Вы и так не подписаны.")
    elif command in ("/status", "/help"):
        sources = ", ".join(s.name for s in SOURCES)
        telegram.send(
            chat_id,
            "ℹ️ <b>Статус</b>\n"
            f"Источники: {html.escape(sources)}\n"
            f"Интервал: {POLL_INTERVAL} сек.\n"
            f"Подписчиков: {len(storage.subscribers())}\n\n"
            "/start — подписаться, /stop — отписаться.",
        )
    else:
        telegram.send(chat_id, "Не понял команду. Доступно: /start, /stop, /status.")


def run_bot() -> int:
    if not BOT_TOKEN:
        print("BOT_TOKEN не задан. Скопируйте .env.example в .env и укажите токен от @BotFather.")
        print("Для проверки без Telegram: python bot.py --once")
        return 1

    setup_logging()
    storage = Storage()
    telegram = Telegram(BOT_TOKEN, TELEGRAM_PROXY)
    session = build_session()

    try:
        telegram.api("deleteWebhook", drop_pending_updates=False)
        me = telegram.api("getMe")
        log.info("Бот запущен: @%s", me.get("username", "?"))
        if CHAT_ID:
            try:
                chat_id = int(CHAT_ID)
                storage.add_subscriber(chat_id)
                log.info("Chat ID из .env добавлен в подписчики: %s", chat_id)
            except ValueError:
                log.error("TELEGRAM_CHAT_ID должен быть числом, получено: %r", CHAT_ID)
    except Exception as exc:
        log.error("Не удалось связаться с Telegram: %s", exc)
        return 1

    offset: Optional[int] = None
    next_parse = 0.0

    try:
        while True:
            try:
                updates = telegram.get_updates(offset)
                for update in updates:
                    offset = update["update_id"] + 1
                    message = update.get("message")
                    if message:
                        handle_message(telegram, storage, message)
            except Exception as exc:
                log.error("Ошибка polling Telegram: %s", exc)
                time.sleep(5)

            if time.time() >= next_parse:
                log.info("Проверяю биржи…")
                run_cycle(session, telegram, storage)
                next_parse = time.time() + POLL_INTERVAL
                log.info("Следующая проверка через %d сек.", POLL_INTERVAL)
    except KeyboardInterrupt:
        log.info("Остановлено пользователем")
        return 0
    finally:
        storage.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Telegram-бот мониторинга заказов на парсинг")
    parser.add_argument("--once", action="store_true", help="показать текущие совпадения и выйти")
    args = parser.parse_args()

    if args.once:
        setup_logging()
        return debug_once()
    return run_bot()


if __name__ == "__main__":
    raise SystemExit(main())
