"""
Эксперимент: парсер афиши Музея Пушкина (источник 40).

Скачивает главную страницу, разбирает карточки афиши и печатает их в JSON.

    python parser.py

Зависимости: pip install -r requirements.txt
"""

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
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
    """Очищает текст от лишних пробелов и HTML-тегов."""
    if not text:
        return None
    return re.sub(r'\s+', ' ', BeautifulSoup(text, 'lxml').get_text(' ')).strip() or None


def parse_start(text):
    """Извлекает дату начала из строки периода или использует год текущего сезона."""
    if not text:
        return None
    normalized = text.replace('года', '').strip()
    match = re.search(
        r'(\d{1,2})\s+([а-яё]+)(?:\s+(\d{4}))?',
        normalized,
        re.I,
    )
    if not match:
        return None
    day = int(match.group(1))
    month = MONTHS.get(match.group(2).lower())
    year = int(match.group(3)) if match.group(3) else datetime.now().year
    if month:
        return datetime(year, month, day)
    return None


def deduplicate(events):
    """Удаляет повторяющиеся карточки по названию, времени и ссылке."""
    result = []
    seen = set()
    for event in events:
        key = (event.title, event.starts_at, event.url)
        if key not in seen:
            seen.add(key)
            result.append(event)
    return result


def print_events(events):
    """Проверяет и выводит найденные мероприятия в UTF-8 JSON."""
    if not events:
        raise SystemExit('Событий не найдено: возможно, изменилась вёрстка сайта.')
    sys.stdout.reconfigure(encoding='utf-8')
    sample = events[:MAX_SAMPLE_EVENTS]
    print(json.dumps([asdict(event) for event in sample], ensure_ascii=False, indent=2, default=str))


def run():
    """Скачивает главную страницу Музея Пушкина и разбирает карточки."""
    response = httpx.get(URL, headers=HEADERS, timeout=REQUEST_TIMEOUT, follow_redirects=True)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'lxml')
    events = []

    for card in soup.select('div.col-lg-4.col-md-6.col-sm-12.mb-4'):
        title_tag = card.select_one('.card-title')
        if title_tag is None:
            continue
        title = clean(title_tag.get_text(' '))
        detail_link = card.select_one('a[href]')
        if not title or detail_link is None:
            continue

        raw_href = detail_link.get('href')
        if not raw_href:
            continue
        event_url = urljoin(BASE_URL, raw_href)

        date_tag = card.select_one('.badge')
        date_text = clean(date_tag.get_text(' ') if date_tag else None)
        venue_tag = card.select_one('h5[mt-6], h5.text-uppercase')
        venue = clean(venue_tag.get_text(' ') if venue_tag else None)
        description_tag = card.select_one('.card-text')
        description = clean(description_tag.get_text(' ') if description_tag else None)

        ticket_link = card.select_one('a.btn-danger[href], a[href*="tickets.museumpushkin.ru"]')
        ticket_url = urljoin(BASE_URL, ticket_link.get('href')) if ticket_link else None

        events.append(
            Event(
                title=title,
                starts_at=parse_start(date_text),
                venue=venue,
                description=description,
                url=event_url,
                ticket_url=ticket_url,
                tickets='link_available' if ticket_url else 'unknown',
            )
        )

    print_events(deduplicate(events))


def main():
    """Разбирает аргументы и запускает сбор Музея Пушкина."""
    parser = argparse.ArgumentParser(description='Сбор афиши Музея Пушкина (SRC-040)')
    parser.parse_args()
    run()


if __name__ == '__main__':
    main()
