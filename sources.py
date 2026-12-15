"""Парсеры бирж фриланса."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional, Sequence
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup


log = logging.getLogger(__name__)


@dataclass
class Listing:
    source: str
    title: str
    url: str
    description: str = ""
    price: str = ""
    external_id: str = ""

    @property
    def search_text(self) -> str:
        return " ".join((self.title, self.description, self.price))


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip()


def _node_text(node) -> str:
    return _clean(node.get_text(" ", strip=True)) if node is not None else ""


def _url_id(url: str, pattern: str) -> str:
    match = re.search(pattern, url)
    return match.group(1) if match else url


def _unique(items: Iterable[Listing]) -> List[Listing]:
    result: List[Listing] = []
    seen = set()
    for item in items:
        if not item.url or not item.title:
            continue
        if item.url in seen:
            continue
        seen.add(item.url)
        result.append(item)
    return result


def _select_text(node, selectors: Sequence[str]) -> str:
    if node is None:
        return ""
    for selector in selectors:
        found = node.select_one(selector)
        if found is not None:
            text = _node_text(found)
            if text:
                return text
    return ""


def _price_from_text(text: str) -> str:
    match = re.search(r"\d[\d\s\u00a0]{1,12}\s*(?:₽|руб\.?|рублей|\$|€)", text)
    return _clean(match.group(0)) if match else ""


def _anchor_container(anchor, selectors: Sequence[str], min_len: int = 80, max_levels: int = 7):
    """Ищет ближайший родительский блок карточки объявления."""
    for selector in selectors:
        try:
            found = anchor.find_parent(selector)
        except Exception:
            found = None
        if found is not None:
            return found

    node = anchor.parent
    for _ in range(max_levels):
        if node is None:
            break
        if len(_node_text(node)) >= min_len:
            return node
        node = node.parent
    return anchor.parent


def parse_fl(soup: BeautifulSoup, base_url: str) -> List[Listing]:
    """FL.ru: карточки .b-post, ссылки .b-post__link."""
    anchors = soup.select("a.b-post__link")
    if not anchors:
        anchors = [
            a for a in soup.find_all("a", href=True)
            if re.search(r"/projects/\d+/", a.get("href", ""))
        ]

    items: List[Listing] = []
    for anchor in anchors:
        href = anchor.get("href") or ""
        if not re.search(r"/projects/\d+/", href):
            continue

        title = _node_text(anchor) or _clean(anchor.get("title", ""))
        if not title:
            continue

        card = _anchor_container(
            anchor,
            ("div.b-post", "div[class*='b-post']", "article"),
            min_len=100,
        )
        description = (
            _select_text(card, (".b-post__txt", ".b-post__description", ".b-post__body"))
            or _node_text(card)
        )
        price = _select_text(card, (".b-post__price", "[class*='price']")) or _price_from_text(description)
        url = urljoin(base_url, href)

        items.append(Listing(
            source="fl",
            title=title,
            url=url,
            description=description,
            price=price,
            external_id=_url_id(url, r"/projects/(\d+)"),
        ))
    return _unique(items)


def parse_kwork(soup: BeautifulSoup, base_url: str) -> List[Listing]:
    """Kwork: карточки want-card, ссылки на /projects/<id>."""
    anchors = []
    for anchor in soup.find_all("a", href=True):
        href = anchor.get("href", "")
        path = urlparse(urljoin(base_url, href)).path
        if re.fullmatch(r"/projects/\d+(?:/.*)?", path):
            anchors.append(anchor)

    items: List[Listing] = []
    for anchor in anchors:
        title = _node_text(anchor)
        if not title:
            continue

        card = _anchor_container(
            anchor,
            ("div.want-card", "div.wants-card", "div.card", "article"),
            min_len=100,
        )
        description = _select_text(card, (
            ".wants-card__description",
            ".want-card__description",
            "[class*='description-text']",
            "[class*='description']",
        )) or _node_text(card)
        price = _price_from_text(_node_text(card))
        url = urljoin(base_url, anchor["href"])

        items.append(Listing(
            source="kwork",
            title=title,
            url=url,
            description=description,
            price=price,
            external_id=_url_id(url, r"/projects/(\d+)"),
        ))
    return _unique(items)


def _clean_markdown(text: str) -> str:
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = text.replace("**", " ").replace("__", " ")
    lines = []
    for line in text.splitlines():
        line = _clean(line)
        if line and line not in ("Показать полностью", "Скрыть"):
            lines.append(line)
    return " ".join(lines)


def parse_kwork_markdown(text: str, base_url: str = "https://kwork.ru/projects") -> List[Listing]:
    """Резервный парсер Kwork для markdown-выдачи Jina Reader."""
    pattern = re.compile(
        r"^# \[(.+?)\]\((https://kwork\.ru/projects/\d+)\)\s*$",
        re.MULTILINE,
    )
    matches = list(pattern.finditer(text))
    items: List[Listing] = []

    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.end():end]
        if index + 1 == len(matches):
            block = re.split(r"\*\*Статистика биржи|На фриланс бирже", block, maxsplit=1)[0]

        price_match = re.search(
            r"(?:Желаемый бюджет|Цена до|Цена)\s*:?\s*(?:до)?\s*([\d\s\u00a0]{1,12}₽)",
            block,
            flags=re.IGNORECASE,
        )
        price = _clean(price_match.group(1)) if price_match else ""

        description_block = block
        if "Показать полностью" in description_block:
            description_block = description_block.split("Показать полностью", 1)[1]
        description_block = re.split(
            r"Желаемый бюджет|Допустимый: до|Цена до:|Цена\s*:|Покупатель:",
            description_block,
            maxsplit=1,
        )[0]
        description = _clean_markdown(description_block)

        url = match.group(2)
        items.append(Listing(
            source="kwork",
            title=_clean(match.group(1)),
            url=url,
            description=description[:1500],
            price=price,
            external_id=_url_id(url, r"/projects/(\d+)"),
        ))
    return _unique(items)


def parse_fl_markdown(text: str, base_url: str = "https://www.fl.ru/projects/") -> List[Listing]:
    """Резервный парсер FL.ru для markdown-выдачи Jina Reader."""
    text = re.split(r"^## Отзывы пользователей", text, maxsplit=1, flags=re.MULTILINE)[0]
    pattern = re.compile(
        r"^## \[(.+?)\]\((https://www\.fl\.ru/projects/\d+/[^)]+)\)\s*$",
        re.MULTILINE,
    )
    matches = list(pattern.finditer(text))
    items: List[Listing] = []

    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.end():end]

        lines = [line.strip() for line in block.splitlines() if line.strip()]
        price = ""
        if lines and len(lines[0]) <= 80 and (
            "₽" in lines[0] or "договоренности" in lines[0].lower() or "собеседования" in lines[0].lower()
        ):
            price = _clean_markdown(lines[0])

        url = match.group(2)
        items.append(Listing(
            source="fl",
            title=_clean(match.group(1)),
            url=url,
            description=_clean_markdown(block)[:1500],
            price=price,
            external_id=_url_id(url, r"/projects/(\d+)"),
        ))
    return _unique(items)


def parse_freelance_markdown(text: str, base_url: str = "https://freelance.ru/task") -> List[Listing]:
    """Резервный парсер Freelance.ru для markdown-выдачи Jina Reader."""
    pattern = re.compile(
        r'^\[(.+?)\]\((https://freelance\.ru/task/view/\d+)(?:\s+"[^"]*")?\)\s*$',
        re.MULTILINE,
    )
    matches = list(pattern.finditer(text))
    items: List[Listing] = []

    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        block = text[match.end():end]
        price_match = re.search(r"Гонорар\s*\n+\s*([^\n]+)", block)
        price = _clean_markdown(price_match.group(1)) if price_match else ""
        url = match.group(2)
        items.append(Listing(
            source="freelance",
            title=_clean(match.group(1)),
            url=url,
            description=_clean_markdown(block)[:1500],
            price=price,
            external_id=_url_id(url, r"/task/view/(\d+)"),
        ))
    return _unique(items)


def parse_freelance_ru(soup: BeautifulSoup, base_url: str) -> List[Listing]:
    """Freelance.ru: ссылки вида /task/view/<id>."""
    anchors = [
        a for a in soup.find_all("a", href=True)
        if re.search(r"/task/view/\d+", a.get("href", ""))
    ]

    items: List[Listing] = []
    for anchor in anchors:
        title = _node_text(anchor) or _clean(anchor.get("title", ""))
        if not title:
            continue

        card = _anchor_container(anchor, ("article", "li", "[class*='task']", "[class*='item']"), min_len=120)
        description = _select_text(card, (
            "[class*='description']",
            "[class*='excerpt']",
            "[class*='preview']",
            "p",
        )) or _node_text(card)
        price = _price_from_text(_node_text(card))
        url = urljoin(base_url, anchor["href"])

        items.append(Listing(
            source="freelance",
            title=title,
            url=url,
            description=description,
            price=price,
            external_id=_url_id(url, r"/task/view/(\d+)"),
        ))
    return _unique(items)


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    url: str
    parser: Callable[[BeautifulSoup, str], List[Listing]]


SOURCES = [
    Source("fl", "FL.ru", "https://www.fl.ru/projects/?kind=1", parse_fl),
    Source("kwork", "Kwork", "https://kwork.ru/projects", parse_kwork),
    Source("freelance", "Freelance.ru", "https://freelance.ru/task", parse_freelance_ru),
]


JINA_MARKDOWN_PARSERS = {
    "fl": parse_fl_markdown,
    "kwork": parse_kwork_markdown,
    "freelance": parse_freelance_markdown,
}


def _fetch_via_jina(
    session,
    source: Source,
    timeout: int = 90,
    jina_api_key: str = "",
) -> List[Listing]:
    headers = {"Accept": "text/plain"}
    if jina_api_key:
        headers["Authorization"] = f"Bearer {jina_api_key}"

    response = session.get(f"https://r.jina.ai/{source.url}", headers=headers, timeout=timeout)
    response.raise_for_status()
    markdown = response.content.decode("utf-8", errors="replace")
    parser = JINA_MARKDOWN_PARSERS[source.key]
    items = parser(markdown, source.url)
    log.info("%s (Jina Reader): получено объявлений — %d", source.name, len(items))
    if not items:
        log.warning("%s (Jina Reader): карточки не найдены, возможно, изменилась выдача Reader.", source.name)
    return items


def fetch_source(
    session,
    source: Source,
    timeout: int = 25,
    use_jina: bool = True,
    jina_api_key: str = "",
) -> List[Listing]:
    """Загружает страницу источника и возвращает список объявлений.

    Jina Reader используется первым: Kwork без JS отдаёт пустой HTML, а FL.ru
    часто отвечает таймаутом. Прямой запрос остаётся запасным вариантом.
    """
    can_use_jina = use_jina and source.key in JINA_MARKDOWN_PARSERS
    if can_use_jina:
        try:
            items = _fetch_via_jina(session, source, jina_api_key=jina_api_key)
            if items:
                return items
            log.warning("%s: Jina Reader вернул пусто, пробую прямой запрос", source.name)
        except Exception as exc:
            log.warning("%s: Jina Reader не сработал (%s), пробую прямой запрос", source.name, exc)

    try:
        response = session.get(source.url, timeout=timeout)
        response.raise_for_status()

        try:
            html = response.content.decode("utf-8")
        except UnicodeDecodeError:
            html = response.content.decode(response.apparent_encoding or "cp1251", errors="replace")

        soup = BeautifulSoup(html, "html.parser")
        items = source.parser(soup, source.url)
        log.info("%s: получено объявлений — %d", source.name, len(items))
    except Exception:
        raise

    if not items:
        page_title = _node_text(soup.title)
        log.warning(
            "%s: не найдено ни одного объявления. Возможна смена вёрстки или блокировка. "
            "Заголовок страницы: %r",
            source.name,
            page_title[:120],
        )
    return items
