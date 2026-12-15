from bs4 import BeautifulSoup

from matching import find_keyword
from sources import (
    parse_fl,
    parse_fl_markdown,
    parse_freelance_markdown,
    parse_freelance_ru,
    parse_kwork,
    parse_kwork_markdown,
)


def test_keywords_ru_and_en():
    assert find_keyword("Нужен парсер на Python")
    assert find_keyword("Сбор данных с маркетплейсов")
    assert find_keyword("Нужно собрать базу компаний")
    assert find_keyword("Web scraper for product pages")
    assert find_keyword("Need a parser for a website")
    assert find_keyword("Нужен телеграм-бот для магазина")
    assert find_keyword("Разработка бота для Telegram")
    assert find_keyword("Написать бота в тг")
    assert find_keyword("Нужен бот для телеграма")
    assert find_keyword("TG bot for notifications")
    assert find_keyword("Доработать бота на aiogram")
    assert not find_keyword("Нужен дизайнер логотипа")
    assert not find_keyword("Собственные данные компании")
    assert not find_keyword("Нужно написать текст телеграммы")
    assert not find_keyword("Нужен чат-бот с оплатой")
    assert not find_keyword("Нужен бот для Discord")
    assert not find_keyword("Нужен телеграм-канал для продвижения")


def test_max_bot_keywords():
    assert find_keyword("Нужен Max-бот для доставки")
    assert find_keyword("Разработка бота для Max")
    assert find_keyword("Написать бота в MAX")
    assert find_keyword("Нужен бот для мессенджера Max")
    assert find_keyword("Чат-бот под MAX для заказов")
    assert find_keyword("MaxBot для уведомлений")
    assert find_keyword("MAX bot API integration")
    assert not find_keyword("Нужен бот для Discord")
    assert not find_keyword("Max price 5000, нужен дизайнер")
    assert not find_keyword("Нужен просто MAX без бота")


def test_fl_parser():
    html = """
    <div class="b-post">
      <a class="b-post__link" href="/projects/123/nuzhen-parser.html">Нужен парсер на Python</a>
      <div class="b-post__txt">Собрать данные с сайта конкурента.</div>
      <div class="b-post__price">5 000 ₽</div>
    </div>
    """
    items = parse_fl(BeautifulSoup(html, "html.parser"), "https://www.fl.ru/projects/")
    assert len(items) == 1
    assert items[0].title == "Нужен парсер на Python"
    assert items[0].url == "https://www.fl.ru/projects/123/nuzhen-parser.html"
    assert items[0].external_id == "123"


def test_kwork_parser():
    html = """
    <div class="card want-card">
      <a class="wants-card__header-title" href="/projects/456/parser">5 парсеров python</a>
      <div class="wants-card__description">Нужно написать парсеры для пяти сайтов.</div>
      <div class="wants-card__price">15 000 ₽</div>
    </div>
    """
    items = parse_kwork(BeautifulSoup(html, "html.parser"), "https://kwork.ru/projects")
    assert len(items) == 1
    assert items[0].title == "5 парсеров python"
    assert items[0].external_id == "456"


def test_freelance_parser():
    html = """
    <article>
      <h2><a href="/task/view/789">Парсер товаров</a></h2>
      <p>Нужно собрать данные о ценах конкурентов с нескольких площадок.</p>
      <div class="price">Гонорар 5 000 ₽</div>
    </article>
    """
    items = parse_freelance_ru(BeautifulSoup(html, "html.parser"), "https://freelance.ru/task")
    assert len(items) == 1
    assert items[0].title == "Парсер товаров"
    assert items[0].external_id == "789"


def test_kwork_markdown_parser():
    md = """
# [Нужен парсер товаров](https://kwork.ru/projects/999)

Краткое описание...

Показать полностью

Нужно собрать данные с сайта конкурента и выгрузить в Excel.

Скрыть

Желаемый бюджет: до

 3 000 ₽

Покупатель:[buyer](https://kwork.ru/user/buyer)
"""
    items = parse_kwork_markdown(md)
    assert len(items) == 1
    assert items[0].title == "Нужен парсер товаров"
    assert items[0].external_id == "999"
    assert "собрать данные" in items[0].description
    assert items[0].price == "3 000 ₽"


def test_fl_markdown_parser():
    md = """
## [Парсинг данных конкурентов](https://www.fl.ru/projects/5532499/parsing.html)

по результатам собеседования

Ищем исполнителя с опытом парсинга данных.

Заказ 5 часов назад

## Отзывы пользователей

## [Другой заказ](https://www.fl.ru/projects/1/other.html)
"""
    items = parse_fl_markdown(md)
    assert len(items) == 1
    assert items[0].external_id == "5532499"
    assert "парсинга данных" in items[0].description


def test_freelance_markdown_parser():
    md = """
[Нужен сборщик данных](https://freelance.ru/task/view/18027 "Нужен сборщик данных")

Нужно собрать данные с нескольких сайтов.

Гонорар

5 000 ₽/ заказ

Срок: 4 дня
"""
    items = parse_freelance_markdown(md)
    assert len(items) == 1
    assert items[0].external_id == "18027"
    assert "собрать данные" in items[0].description
    assert items[0].price == "5 000 ₽/ заказ"
