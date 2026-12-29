"""
Эксперимент: парсер календаря событий Музея Достоевского (источник 38).

Календарь (https://www.md.spb.ru/kalendar_sobytij/) показывает вкладки
"Сейчас в музее", "Анонс событий" и "Архив" - это GET-параметры одной
страницы. Архив не собираем. Со списка берём ссылки и даты сеансов,
с карточки каждого события - описание и ссылки на регистрацию/билеты.

Запуск:
    python parser.py

Зависимости: pip install -r requirements.txt
"""
import argparse
import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
from bs4 import BeautifulSoup

URL = 'https://www.md.spb.ru/kalendar_sobytij/'
SITE = 'https://www.md.spb.ru'
SOURCE = 'md_spb_38'
OUTPUT_DIR = Path('data')

# Время событий на сайте московское.
TZ = ZoneInfo('Europe/Moscow')

# Служебные карточки календаря, не являющиеся культурными мероприятиями.
EXCLUDE_TYPES = {'Информация'}

MONTHS = {
    'января': 1, 'февраля': 2, 'марта': 3, 'апреля': 4,
    'мая': 5, 'июня': 6, 'июля': 7, 'августа': 8,
    'сентября': 9, 'октября': 10, 'ноября': 11, 'декабря': 12,
}

HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (compatible; CulturalEventsBot/1.0; '
        '+https://example.com/bot)'
    )
}

# Момент, когда страницы были скачаны. Один на весь запуск.
COLLECTED_AT = datetime.now().astimezone().isoformat(timespec='seconds')


@dataclass
class Event:
    """Одно мероприятие. Общий формат для всех источников."""
    title: str
    # ISO 8601 UTC с временем либо 'YYYY-MM-DD', если время не указано
    starts_at: str
    venue: str | None
    description: str | None
    url: str
    ticket_url: str | None
    tickets: str  # link_available | unknown | none
    source: str = SOURCE
    collected_at: str = COLLECTED_AT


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
        raise SystemExit(f'Не удалось загрузить страницу {url}: {e}')


def find_date(text):
    """Первая дата-месяц в тексте -> 'YYYY-MM-DD'. Год - из текста либо текущий."""
    for m in re.finditer(r'(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?', text.lower()):
        if m.group(2) in MONTHS:
            year = m.group(3) or str(datetime.now().year)
            return f'{year}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}'
    return None


def find_time(text):
    """Первое время ('в 17.00', '15 декабря, 16:00') -> (часы, минуты) или None."""
    m = re.search(r'(?:в\s*|,\s*)(\d{1,2})[.:](\d{2})', text)
    return (int(m.group(1)), int(m.group(2))) if m else None


def to_iso(date_str, time_pair):
    """'YYYY-MM-DD' + (часы, минуты) -> ISO UTC; без времени - только дата."""
    day = datetime.fromisoformat(date_str)
    if time_pair is not None:
        return day.replace(
            hour=time_pair[0], minute=time_pair[1], tzinfo=TZ,
        ).astimezone(ZoneInfo('UTC')).isoformat()
    return date_str


def classify_tickets(description, soup, date, time_pair):
    """Статус билетов и ссылка на покупку/регистрацию по карточке события.

    Приоритет: внешняя ссылка (timepad, tickets.md.spb.ru) -> link_available;
    регистрация или цена в тексте -> unknown; бесплатно -> none.
    Общую кнопку "Купить билет" в шапке (tickets.md.spb.ru без /event/)
    не трогаем - она не про конкретное событие.
    """
    for a in soup.select('div.left-col a[href]'):
        href = a['href']
        if 'timepad' in href:
            return 'link_available', urljoin(SITE, href)
        if re.search(r'tickets\.md\.spb\.ru/event/', href):
            link = urljoin(SITE, href)
            # Достроим сеанс, если сайт отдал ссылку без даты и времени.
            if date is not None and time_pair is not None \
                    and not re.search(r'/\d{4}-\d{2}-\d{2}/', link):
                link += f'/{date}/{time_pair[0]:02d}:{time_pair[1]:02d}'
            return 'link_available', link
    if re.search(r'по регистрации', description, re.I):
        return 'unknown', None
    if re.search(r'стоимость|цена|руб|входному билету', description, re.I):
        return 'unknown', None
    if re.search(r'вход свободный|бесплатно', description, re.I):
        return 'none', None
    return 'unknown', None


def parse_card(url, list_date, list_time):
    """Разбирает одну карточку события. None - если карточку пропускаем."""
    soup = get_soup(url)
    block = soup.select_one('div.left-col')
    if block is None:
        return None
    description = clean(block.get_text(' '))

    # Дата и время: сначала сеанс со списка (div.lid), потом текст карточки.
    starts_at = None
    date = list_date
    time_pair = list_time or find_time(description)
    if date is None:
        date = find_date(description)
    if date is not None:
        starts_at = to_iso(date, time_pair)
    if starts_at is None:
        return None

    tickets, ticket_url = classify_tickets(description, soup, date, time_pair)

    return Event(
        title=clean(soup.h1.get_text(' ')),
        starts_at=starts_at,
        venue='Музей Достоевского (Кузнечный пер., 5/2)',
        description=description,
        url=url,
        ticket_url=ticket_url,
        tickets=tickets,
    )


def parse_cards(soup):
    """Список карточек календаря: (url, дата сеанса, время сеанса)."""
    items = []
    for card in soup.select('div.description'):
        link = card.select_one('a.event-title')
        if link is None:
            continue
        event_type = card.select_one('div.type')
        if event_type and clean(event_type.get_text()) in EXCLUDE_TYPES:
            continue
        lid = card.select_one('div.lid')
        lid_text = clean(lid.get_text(' ')) if lid else ''
        items.append((urljoin(SITE, link['href']),
                      find_date(lid_text), find_time(lid_text)))
    return items


def parse_md_spb(base_url):
    """Собирает события с вкладок "Сейчас в музее" и "Анонс событий"."""
    sep = '&' if '?' in base_url else '?'
    events = []
    seen = set()
    for tab_url in [base_url, f'{base_url}{sep}mode=announces']:
        for url, date, time_pair in parse_cards(get_soup(tab_url)):
            if url in seen:
                continue
            seen.add(url)
            try:
                event = parse_card(url, date, time_pair)
            except httpx.RequestError:
                # Сломанная карточка не должна ронять весь сбор.
                continue
            time.sleep(0.3)  # пауза - вежливость к сайту источника
            if event is not None:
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
    ap = argparse.ArgumentParser(description='Парсер календаря Музея Достоевского')
    ap.add_argument('--url', type=str, default=URL, help='URL календаря событий')
    args = ap.parse_args()

    save_events(parse_md_spb(args.url))
