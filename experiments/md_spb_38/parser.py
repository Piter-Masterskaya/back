"""
Эксперимент: парсер календаря событий Музея Достоевского (источник SRC-038).

Скачивает календарь, находит события и сохраняет их в JSON.

Запуск:
    python parser.py

Зависимости: pip install -r requirements.txt

Важно: в исходной ссылке задачи стоит параметр year=2434 - это битый
параметр, при нём сайт отдаёт пустой календарь. Правильная ссылка -
без параметров: сайт сам подставляет текущий год.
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

URL = 'https://www.md.spb.ru/kalendar_sobytij/'
SITE = 'https://www.md.spb.ru'
SOURCE = 'md_spb_38'
VENUE = 'Музей Ф. М. Достоевского (Кузнечный пер., 5/2)'
OUTPUT_DIR = Path('data')

# Настоящая карточка события: /kalendar_sobytij/<Название_номер>/.
# Навигация (вкладки календаря) под этот шаблон не подпадает.
EVENT_HREF_RE = re.compile(r'/kalendar_sobytij/[^/?#]+_\d+/?$')

# На сайте месяц написан словом: '11 декабря, 16:00'.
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
    starts_at: str  # 'YYYY-MM-DD HH:MM' или 'YYYY-MM-DD', если время не указано
    venue: str | None
    description: str | None
    url: str
    ticket_url: str | None  # ссылка на tickets.md.spb.ru, если продажа открыта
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


def parse_date(card_text):
    """Достаёт дату из текста карточки.

    Форматы календаря: '11 декабря, 16:00' (разовые события) и
    'До 13 декабря' (выставки - берём дату окончания периода).
    Года в дате календаря нет, поэтому берём текущий.
    """
    now = datetime.now()
    m = re.search(r'(\d{1,2})\s+([а-яё]+)', card_text.lower())
    if m is None:
        return None
    month = MONTHS.get(m.group(2))
    if month is None:
        return None
    starts_at = f'{now.year:04d}-{month:02d}-{int(m.group(1)):02d}'

    t = re.search(r'(\d{1,2}):(\d{2})', card_text)
    if t is not None:
        starts_at += f' {int(t.group(1)):02d}:{t.group(2)}'
    return starts_at


def get_card(link):
    """Находит карточку события вокруг ссылки: идём вверх по родителям,
    пока не встретим дату."""
    card = link
    for _ in range(4):
        if card.parent is None:
            break
        card = card.parent
        if re.search(
            r'(\d{1,2}\s+[а-яё]+|до\s+\d{1,2}\s+[а-яё]+)',
            card.get_text(' ', strip=True).lower(),
        ):
            break
    return card


def get_event_data(link):
    """Разбирает одно событие по ссылке на его страницу. None - если пропуск."""
    full_url = urljoin(SITE, link.get('href', ''))
    card = get_card(link)
    card_text = clean(card.get_text(' '))

    # Ссылка в календаре называется 'Перейти на страницу события',
    # поэтому название берём из заголовков карточки.
    title = clean(link.get_text(' '))
    if title == 'Перейти на страницу события' or len(title) < 3:
        title = ''
        for heading in card.find_all(re.compile(r'^h[1-4]$')):
            text = clean(heading.get_text(' '))
            if len(text) > 3:
                title = text
                break

    starts_at = parse_date(card_text)
    if title == '' or starts_at is None:
        return None

    # Билеты: продажа идёт через tickets.md.spb.ru (Ticketscloud).
    ticket_url = None
    for a in card.find_all('a', href=True):
        if 'tickets.md.spb.ru' in a.get('href', ''):
            ticket_url = a.get('href', '')
            break
    if ticket_url:
        tickets = 'link_available'
    elif 'билет' in card_text.lower():
        tickets = 'unknown'
    else:
        tickets = 'none'

    return Event(
        title=title,
        starts_at=starts_at,
        venue=VENUE,
        description=None,  # категории в карточке ненадёжны: попадает текст фильтра
        url=full_url,
        ticket_url=ticket_url,
        tickets=tickets,
    )


def parse_md_spb(soup):
    """Собирает события: ориентируемся на ссылки на страницы событий,
    а не на CSS-классы карточек (мы их заранее не знаем)."""
    events = []
    seen_keys = set()
    for link in soup.find_all('a', href=True):
        href = link.get('href', '')
        if EVENT_HREF_RE.search(href) is None:
            continue
        try:
            event = get_event_data(link)
        except (ValueError, AttributeError) as e:
            # Сломанная карточка не должна ронять весь сбор.
            print(f'[WARNING] Пропущена карточка: {e}', file=sys.stderr)
            continue
        if event is None:
            continue
        # Ссылку на событие может дублировать другая карточка - убираем.
        if event.url in seen_keys:
            continue
        seen_keys.add(event.url)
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
        description='Парсер календаря событий Музея Достоевского'
    )
    ap.add_argument('--url', type=str, default=URL, help='URL календаря')
    args = ap.parse_args()

    save_events(parse_md_spb(get_soup(args.url)))
