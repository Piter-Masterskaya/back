"""
Эксперимент: парсер событий Zarenkov Gallery (источник 35).

Скачивает карточки событий и детальные страницы и печатает данные в JSON.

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
    return re.sub(r'\s+', ' ', BeautifulSoup(text, 'lxml').get_text(' ')).strip() or None


def parse_date(text):
    """Преобразует дату диапазона или русскую дату в datetime."""
    if not text:
        return None
    match = re.search(r'(\d{1,2})[.\s]+([а-яё]+)?', text.lower())
    if not match:
        return None
    day = int(match.group(1))
    month_name = match.group(2)
    if month_name:
        month = MONTHS.get(month_name)
    else:
        separated = re.search(r'\b(\d{1,2})\.(\d{1,2})(?:\.(\d{4}))?', text)
        if not separated:
            return None
        day = int(separated.group(1))
        month = int(separated.group(2))
    if month:
        return datetime(datetime.now().year, month, day)
    return None


def print_events(events):
    """Проверяет и выводит список мероприятий в UTF-8 JSON."""
    if not events:
        raise SystemExit('Событий не найдено: возможно, изменилась вёрстка сайта.')
    sys.stdout.reconfigure(encoding='utf-8')
    sample = events[:MAX_SAMPLE_EVENTS]
    print(json.dumps([asdict(event) for event in sample], ensure_ascii=False, indent=2, default=str))


def run():
    """Собирает карточки Zarenkov Gallery и данные детальных страниц."""
    response = httpx.get(URL, headers=HEADERS, timeout=REQUEST_TIMEOUT, follow_redirects=True)
    response.raise_for_status()
    soup = BeautifulSoup(response.text, 'lxml')
    events = []
    seen = set()

    for card in soup.select('.heading__item'):
        title_tag = card.select_one('.heading-item__title')
        link = card.select_one('a.heading-item__link[href], .heading-item__img a[href]')
        if title_tag is None or link is None:
            continue
        title = clean(title_tag.get_text(' '))
        raw_href = link.get('href')
        if not title or not raw_href:
            continue
        event_url = urljoin(BASE_URL, raw_href)
        if event_url in seen:
            continue
        seen.add(event_url)

        description = None
        date_text = None
        ticket_url = None
        try:
            detail_response = httpx.get(
                event_url,
                headers=HEADERS,
                timeout=REQUEST_TIMEOUT,
                follow_redirects=True,
            )
            detail_response.raise_for_status()
            detail = BeautifulSoup(detail_response.text, 'lxml')
            date_tag = detail.select_one('.event-top__date')
            date_text = clean(date_tag.get_text(' ') if date_tag else None)
            description_tag = detail.select_one('.event-bottom__texts')
            description = clean(description_tag.get_text(' ') if description_tag else None)
            buy_link = detail.select_one('a.event-bottom__btn[href]')
            if buy_link:
                ticket_url = urljoin(BASE_URL, buy_link.get('href'))
        except httpx.HTTPError:
            pass

        events.append(
            Event(
                title=title,
                starts_at=parse_date(date_text),
                venue=VENUE,
                description=description,
                url=event_url,
                ticket_url=ticket_url,
                tickets='link_available' if ticket_url else 'unknown',
            )
        )

    print_events(events)


def main():
    """Разбирает аргументы и запускает сбор Zarenkov Gallery."""
    parser = argparse.ArgumentParser(description='Сбор событий Zarenkov Gallery (SRC-035)')
    parser.parse_args()
    run()


if __name__ == '__main__':
    main()
