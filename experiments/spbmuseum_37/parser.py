"""
Эксперимент: парсер событий Музея истории Санкт-Петербурга (источник 37).

Страница списка (https://spbmuseum.ru/events/events/) даёт ссылки и даты,
всё остальное (время, место, описание, условия билетов) берём с карточки
каждого события.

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

URL = 'https://spbmuseum.ru/events/events/'
SITE = 'https://spbmuseum.ru'
SOURCE = 'spbmuseum_37'
OUTPUT_DIR = Path('data')

# Время событий на сайте московское.
TZ = ZoneInfo('Europe/Moscow')

# Настоящая карточка события: /events/events/<номер>/. Всё остальное
# (языковая версия, фильтры, архив) под шаблон не подпадает.
EVENT_RE = re.compile(r'/events/events/\d+/?$')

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


def parse_date(text):
    """'18 декабря 2026' -> '2026-12-18'. Без года берём текущий."""
    m = re.search(r'(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?', text.lower())
    if m is None or m.group(2) not in MONTHS:
        return None
    year = m.group(3) or str(datetime.now().year)
    return f'{year}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}'


def parse_card(url, fallback_date):
    """Разбирает одну карточку события. None - если карточку пропускаем."""
    soup = get_soup(url)
    head = soup.select_one('.museum-detail-text__head')
    if head is None:
        return None
    description = clean(head.get_text(' '))

    # Дата начала: сначала span.event_date с годом ('с 18 декабря 2026'),
    # если его нет - дата со страницы списка.
    date_tag = soup.select_one('.event_date')
    starts_at = None
    if date_tag:
        starts_at = parse_date(clean(date_tag.get_text(' ')))
    if starts_at is None:
        starts_at = fallback_date
    if starts_at is None:
        return None

    # Время из строк 'Время проведения: 18 и 19 декабря в 15:00'
    # или 'Начало в 14.00'. Ленивый поиск доходит до первого времени.
    m = re.search(r'(?:Время проведения|Начало).*?(\d{1,2})[:.](\d{2})', description)
    if m is not None:
        hour, minute = int(m.group(1)), int(m.group(2))
        # '2026-12-18' -> datetime в московской зоне -> ISO UTC, как в 19.
        day = datetime.fromisoformat(starts_at)
        starts_at = day.replace(
            hour=hour, minute=minute, tzinfo=TZ,
        ).astimezone(ZoneInfo('UTC')).isoformat()
    # Если времени нет - остаётся 'YYYY-MM-DD' без выдуманной полуночи.

    venue_tag = soup.select_one('.props.icon-location a')

    # Билеты: онлайн-продажи на карточках нет, билеты - по телефону.
    # Есть цена - unknown (запись по телефону), нет цены - бесплатное (none).
    tickets = 'unknown' if re.search(r'стоимость|цена|руб', description, re.I) else 'none'
    # Если позже появится кнопка покупки - пометим link_available.
    for a in soup.select('.news-detail a[href]'):
        if re.search(r'ticket|tickets|bilety|ticketscloud', a['href'], re.I):
            tickets = 'link_available'
            break

    return Event(
        title=clean(soup.select_one('h1').get_text(' ')),
        starts_at=starts_at,
        venue=clean(venue_tag.get_text(' ')) if venue_tag else None,
        description=description,
        url=url,
        tickets=tickets,
    )


def parse_spbmuseum(soup):
    """Собирает события: со списка берём ссылки и даты,
    затем дозаполняем каждую карточку."""
    events = []
    seen = set()
    for a in soup.find_all('a', href=True):
        if not EVENT_RE.search(a['href']):
            continue
        url = urljoin(SITE, a['href'])
        if url in seen:
            continue
        seen.add(url)

        # Дата лежит рядом со ссылкой - поднимаемся к родителю,
        # в тексте которого она есть.
        block = a
        date = None
        for _ in range(5):
            if block.parent is None:
                break
            block = block.parent
            date = parse_date(clean(block.get_text(' ')))
            if date is not None:
                break

        try:
            event = parse_card(url, date)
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
    ap = argparse.ArgumentParser(description='Парсер событий Музея истории СПб')
    ap.add_argument('--url', type=str, default=URL, help='URL списка событий')
    args = ap.parse_args()

    save_events(parse_spbmuseum(get_soup(args.url)))
