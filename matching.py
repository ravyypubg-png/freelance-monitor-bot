"""Поиск ключевых слов в тексте объявления."""

import re
from typing import Optional


# Шаблоны намеренно заданы основами слов, чтобы ловить падежи и формы:
# «парсер», «парсера», «парсинг», «спарсить», «scraper», «scraping» и т.п.
KEYWORD_PATTERNS = [
    # Русский
    r"парс\w*",
    r"скрап\w*",
    r"(?:сбор\w*|собра\w*|собира\w*|собер\w*)\s+(?:данн\w*|информац\w*|баз\w*|контакт\w*)",
    r"(?:выгруз\w*|выгрузить)\s+(?:данн\w*|информац\w*|баз\w*|товар\w*)",
    r"извлеч\w*\s+данн\w*",
    # Английский
    r"pars(?:e|er|ers|es|ed|ing)\b",
    r"scrap(?:e|er|ers|es|ed|ing)\b",
    r"crawl(?:er|ers|ing|s|ed)?\b",
    r"(?:extract|collect|gather)\w*\s+(?:data|emails?|leads?|contacts?)\b",
    r"data\s+(?:extraction|mining|harvesting)\b",
    r"lead\s+generation\b",
    # Библиотеки для разработки Telegram-ботов
    r"\b(?:aiogram|telethon|pyrogram|telebot)\b",
]

KEYWORD_RE = re.compile("|".join(f"(?:{p})" for p in KEYWORD_PATTERNS), re.IGNORECASE)

# Для Telegram-ботов требуем оба смысловых блока в тексте: «телеграм/тг/tg»
# и «бот/bot». Тогда «нужен телеграм-канал» или «нужен бот для Discord»
# не сработают, а «бот для Telegram», «тг бот», «telegram bot» — сработают.
TELEGRAM_RE = re.compile(
    r"\b(?:телеграм(?:а|у|е|ом|ы|ов|ам|ами|ах)?|телеграмм|telegram|тг|tg)\b",
    re.IGNORECASE,
)
BOT_RE = re.compile(
    r"(?:\bбот(?:а|у|е|ы|ов|ам|ами|ах)?\b|\bчат[- ]?бот(?:а|у|е|ы|ов|ам|ами|ах)?\b|"
    r"\bbots?\b|\bchatbots?\b)",
    re.IGNORECASE,
)

# MAX-боты. «max» сам по себе — обычное слово, поэтому требуем связку с ботом
# или явный контекст мессенджера MAX.
MAX_BOT_RE = re.compile(
    r"(?<![a-zа-яё])(?:"
    r"max[\s_-]*(?:бот\w*|чат[\s_-]?бот\w*|bots?|chatbots?)|"
    r"(?:бот\w*|чат[\s_-]?бот\w*|bots?|chatbots?)[\s_-]*(?:для|под|в|for)?[\s_-]*max|"
    r"maxbot\w*"
    r")(?![a-zа-яё])",
    re.IGNORECASE,
)
MAX_MESSENGER_RE = re.compile(
    r"(?<![a-zа-яё])(?:"
    r"max[\s_-]*(?:мессенджер\w*|messenger\w*)|"
    r"(?:мессенджер\w*|messenger\w*)[\s_-]*max|"
    r"max\.ru"
    r")(?![a-zа-яё])",
    re.IGNORECASE,
)


def normalize(text: str) -> str:
    """Приводит текст к виду, удобному для поиска."""
    text = (text or "").replace("ё", "е").replace("Ё", "Е")
    return re.sub(r"\s+", " ", text).strip()


def find_keyword(text: str) -> Optional[str]:
    """Возвращает первое найденное ключевое слово или None."""
    text = normalize(text).lower()
    match = KEYWORD_RE.search(text)
    if match:
        return match.group(0)

    telegram = TELEGRAM_RE.search(text)
    if telegram and BOT_RE.search(text):
        return telegram.group(0)

    max_bot = MAX_BOT_RE.search(text)
    if max_bot:
        return max_bot.group(0)

    max_messenger = MAX_MESSENGER_RE.search(text)
    if max_messenger and BOT_RE.search(text):
        return max_messenger.group(0)
    return None


def make_snippet(text: str, keyword: str, width: int = 260) -> str:
    """Короткий фрагмент описания вокруг совпадения."""
    text = normalize(text)
    if not text:
        return ""

    pos = text.lower().find((keyword or "").lower())
    start = max(0, pos - 80) if pos >= 0 else 0
    snippet = text[start:start + width]

    if start > 0:
        snippet = "…" + snippet
    if start + width < len(text):
        snippet += "…"
    return snippet
