"""
Эксперимент: парсер выставок KGallery (источник 34).

Скачивает страницу выставок, разбирает карточки Tilda и печатает их в JSON.

    python parser.py

Зависимости: pip install -r requirements.txt
"""

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from html import unescape
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from constants import (
    BASE_URL,
    MAX_SAMPLE_EVENTS,
    MONTHS,
    REQUEST_TIMEOUT,
    SOURCE,
    URL,
    USER_AGENT,
    VENUE,
)

COLLECTED_AT = datetime.now().astimezone().isoformat(timespec='seconds')
HEADERS = {'User-Agent': USER_AGENT}


@dataclass
class Event:
    """Одно мероприятие в общем формате проекта."""

    title: str
    starts_at: datetime | None
    venue: str | None
    description: str | None
    url: str
    ticket_url: str | None
    tickets: str
    source: str = SOURCE
    collected_at: str = COLLECTED_AT


def clean(text):
    """Очищает текст от HTML-тегов и лишних пробелов."""
    if not text:
        return None
    text = unescape(text)
    return re.sub(r'\s+', ' ', BeautifulSoup(text, 'lxml').get_text(' ')).strip() or None


def parse_range(text):
    """Извлекает дату начала и окончания выставки из диапазона."""
    if not text:
        return None
    match = re.search(
        r'(\d{1,2})\s+([а-яё]+)\s+(\d{4})',
        text,
        re.I,
    )
    if not match:
        match = re.search(r'(\d{1,2})\s+([а-яё]+)', text, re.I)
    if not match:
        return None

    day = int(match.group(1))
    month = MONTHS.get(match.group(2).lower())
    year = int(match.group(3)) if len(match.groups()) > 2 and match.group(3) else datetime.now().year
    if month:
        return datetime(year, month, day)
    return None


def print_events(events):
    """Проверяет и выводит список мероприятий в UTF-8 JSON."""
    if not events:
        raise SystemExit('Событий не найдено: возможно, изменилась вёрстка сайта.')
    sys.stdout.reconfigure(encoding='utf-8')
    sample = events[:MAX_SAMPLE_EVENTS]
    print(json.dumps([asdict(event) for event in sample], ensure_ascii=False, indent=2, default=str))


def run():
    """Скачивает страницу KGallery и разбирает карточки выставок."""
    response = httpx.get(URL, headers=HEADERS, timeout=REQUEST_TIMEOUT, follow_redirects=True)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'lxml')
    events = []
    seen = set()

    for card in soup.select('.t772__col'):
        title_link = card.select_one('.t-card__title a[href], a.t-card__link')
        if title_link is None:
            continue
        title = clean(title_link.get_text(' '))
        raw_href = title_link.get('href')
        if not title or not raw_href:
            continue
        event_url = urljoin(BASE_URL, raw_href)
        if event_url in seen:
            continue
        seen.add(event_url)

        date_block = card.select_one('.t-card__uptitle')
        date_text = clean(date_block.get_text(' ') if date_block else None)
        description_block = card.select_one('.t-card__descr')
        description = clean(description_block.get_text(' ') if description_block else None)
        events.append(
            Event(
                title=title,
                starts_at=parse_range(date_text),
                venue=VENUE,
                description=description,
                url=event_url,
                ticket_url=None,
                tickets='unknown',
            )
        )

    print_events(events)


def main():
    """Разбирает аргументы и запускает сбор KGallery."""
    parser = argparse.ArgumentParser(description='Сбор выставок KGallery (SRC-034)')
    parser.parse_args()
    run()


if __name__ == '__main__':
    main()
