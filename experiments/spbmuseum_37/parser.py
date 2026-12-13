"""
Эксперимент: парсер афиши Музея истории Санкт-Петербурга (источник SRC-037).

Скачивает страницу событий, находит мероприятия и сохраняет их в JSON.

Запуск:
    python parser.py

Зависимости: pip install -r requirements.txt
"""
import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

URL = 'https://spbmuseum.ru/events/events/'
SITE = 'https://spbmuseum.ru'
SOURCE = 'spbmuseum_37'
OUTPUT_DIR = Path('data')

# Ссылки на разделы, которые не являются событием.
EXCLUDED_HREFS = ('/events/events/', '/events/archive/')

# На сайте месяц написан словом: "19 декабря".
MONTHS = {
    'января': 1, 'февраля': 2, 'марта': 3, 'апреля': 4,
    'мая': 5, 'июня': 6, 'июля': 7, 'августа': 8,
    'сентября': 9, 'октября': 10, 'ноября': 11, 'декабря': 12,
}

# Момент, когда страница была скачана. Один на весь запуск.
COLLECTED_AT = datetime.now().astimezone().isoformat(timespec='seconds')

HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (compatible; CulturalEventsBot/1.0; '
        '+https://example.com/bot)'
    )
}


@dataclass
class Event:
    """Одно мероприятие. Общий формат для всех источников."""
    title: str
    starts_at: str  # 'YYYY-MM-DD' или период 'YYYY-MM-DD — YYYY-MM-DD'
    venue: str | None
    description: str | None
    url: str
    ticket_url: str | None
    tickets: str  # link_available | unknown | none
    source: str = SOURCE  # id источника, часть ключа события
    collected_at: str = COLLECTED_AT  # когда скачана страница (ISO 8601)


def clean(text):
    """Убирает неразрывные пробелы, переносы и лишние пробелы."""
    if text is None:
        return ''
    text = text.replace('\xa0', ' ')
    return re.sub(r'\s+', ' ', text).strip()


def get_soup(url):
    """Скачивает страницу и возвращает её как дерево HTML."""
    try:
        r = httpx.get(
            url,
            headers=HEADERS,
            timeout=15,
            follow_redirects=True,
        )
        r.raise_for_status()
        return BeautifulSoup(r.text, 'lxml')
    except httpx.RequestError as e:
        raise SystemExit(f'Не удалось загрузить страницу: {e}')


def parse_dates(card_text):
    """Ищет даты мероприятия в тексте карточки.

    Форматы: '19 декабря' или период '18 декабря 2026 — 19 декабря 2026'.
    Года в дате может не быть - берём текущий.
    """
    now = datetime.now()
    dates = []
    for day, month_name, year in re.findall(
        r'(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?', card_text.lower()
    ):
        month = MONTHS.get(month_name)
        if month is None:
            continue
        dates.append((int(day), month, int(year) if year else now.year))
    if not dates:
        return None
    start = dates[0]
    result = f'{start[2]:04d}-{start[1]:02d}-{start[0]:02d}'
    # Период: вторая дата отличается от первой.
    if len(dates) > 1 and dates[1] != start:
        end = dates[1]
        result += f' — {end[2]:04d}-{end[1]:02d}-{end[0]:02d}'
    return result


def get_card(link):
    """Находит карточку события вокруг ссылки: идём вверх по родителям,
    пока не встретим дату."""
    card = link
    for _ in range(4):
        if card.parent is None:
            break
        card = card.parent
        if re.search(r'\d{1,2}\s+[а-яё]+', card.get_text(' ', strip=True).lower()):
            break
    return card


def get_venue(card_text):
    """У музея 10 филиалов, название филиала обычно в карточке.
    Обрезаем совпадение по концу ключевого слова, чтобы не захватить
    лишний текст после него."""
    match = re.search(
        r'[А-ЯЁ][а-яё]+(?:\s+[а-яё]+){0,3}\s+'
        r'(?:дом-музей|музей|крепость|квартира|дворец|павильон)',
        card_text,
    )
    return match.group(0).strip() if match else None


def get_event_data(link):
    """Разбирает одно мероприятие по ссылке на карточку. None - если пропуск."""
    full_url = urljoin(SITE, link.get('href', ''))
    card = get_card(link)
    card_text = clean(card.get_text(' '))

    # Заголовок: сначала из ссылки, затем из заголовков карточки.
    title = clean(link.get_text(' '))
    if len(title) < 3:
        title = ''
        for heading in card.find_all(re.compile(r'^h[1-4]$')):
            text = clean(heading.get_text(' '))
            if len(text) > 3:
                title = text
                break

    starts_at = parse_dates(card_text)
    if title == '' or starts_at is None:
        return None

    # Билеты: есть ли ссылка на покупку внутри карточки.
    ticket_url = None
    for a in card.find_all('a', href=True):
        if 'билет' in clean(a.get_text(' ')).lower() or 'ticket' in a.get('href', ''):
            ticket_url = urljoin(SITE, a.get('href', ''))
            break
    tickets = 'link_available' if ticket_url else 'unknown'

    return Event(
        title=title,
        starts_at=starts_at,
        venue=get_venue(card_text),
        # Подробное описание живёт на странице-карточке события.
        description=None,
        url=full_url,
        ticket_url=ticket_url,
        tickets=tickets,
    )


def parse_spbmuseum(soup):
    """Собирает события: ориентируемся на ссылки на страницы событий,
    а не на CSS-классы карточек (мы их заранее не знаем)."""
    events = []
    seen_keys = set()
    for link in soup.find_all('a', href=True):
        href = link.get('href', '')
        # Настоящая карточка события: /events/events/<число>/.
        # Всё остальное (фильтры, языковая версия ENG, архив) отсекаем.
        if re.fullmatch(r'/events/events/\d+/?', href.rstrip('?')) is None:
            continue
        try:
            event = get_event_data(link)
        except (ValueError, AttributeError) as e:
            # Сломанная карточка не должна ронять весь сбор.
            print(f'[WARNING] Пропущена карточка: {e}', file=sys.stderr)
            continue
        if event is None:
            continue
        # Ссылка на событие может повторяться в вёрстке - дубли убираем.
        key = f'{event.url}|{event.starts_at}'
        if key in seen_keys:
            continue
        seen_keys.add(key)
        events.append(event)
    return events


def save_events(events):
    """Сохраняет события в JSON. Пустой результат считаем ошибкой."""
    if len(events) == 0:
        raise SystemExit('Событий не найдено: возможно, изменилась вёрстка.')

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / 'example_output.json'
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(
            [asdict(e) for e in events],
            f,
            ensure_ascii=False,
            indent=2,
        )
    print(f'[INFO] Событий: {len(events)}, файл: {output_path}')


if __name__ == '__main__':
    ap = argparse.ArgumentParser(
        description='Парсер афиши Музея истории Санкт-Петербурга'
    )
    ap.add_argument('--url', type=str, default=URL, help='URL афиши')
    args = ap.parse_args()

    save_events(parse_spbmuseum(get_soup(args.url)))
