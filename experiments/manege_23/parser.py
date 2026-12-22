import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from html import unescape
from urllib.parse import parse_qs, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

SOURCE = 'manege_23'
SOURCE_URL = 'https://manege.spb.ru/categories/events/'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CulturalEventsParser/1.0)', 'Accept-Language': 'ru-RU,ru;q=0.9'}
COLLECTED_AT = datetime.now().astimezone().isoformat(timespec='seconds')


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
    """Очищает текст от HTML-тегов, пробелов и неразрывных пробелов."""
    if not text:
        return None
    text = unescape(text)
    return re.sub(r'\s+', ' ', BeautifulSoup(text, 'lxml').get_text(' ')).strip() or None


def parse_calendar_url(url):
    """Извлекает дату начала и окончания из ссылки Google Calendar."""
    if not url:
        return None, None
    dates = parse_qs(urlparse(url).query).get('dates', [''])[0]
    match = re.match(r'(\d{8})T(\d{6})Z/(\d{8})T(\d{6})Z', dates)
    if not match:
        return None, None
    start_raw, start_time, end_raw, end_time = match.groups()
    try:
        start = datetime.strptime(start_raw + start_time, '%Y%m%d%H%M%S')
        end = datetime.strptime(end_raw + end_time, '%Y%m%d%H%M%S')
        return start.strftime('%Y-%m-%dT%H:%M:%S'), end.strftime('%Y-%m-%dT%H:%M:%S')
    except ValueError:
        return None, None


def parse_detail(client, event_url):
    """Получает описание и ссылку на билеты со страницы мероприятия."""
    description = None
    ticket_url = None
    try:
        response = client.get(event_url, timeout=20.0)
        response.raise_for_status()
        detail = BeautifulSoup(response.text, 'lxml')
        for selector in ('article', '.post__content', '.event__content', 'main'):
            block = detail.select_one(selector)
            if block:
                description = clean(block.get_text(' '))
                if description:
                    break
        if not description:
            meta = detail.select_one('meta[name="description"]')
            description = clean(meta.get('content')) if meta else None

        for link in detail.select('a[href]'):
            text = clean(link.get_text(' '))
            href = link.get('href')
            if href and ('билет' in (text or '').lower() or 'ticket' in href.lower()):
                ticket_url = urljoin(event_url, href)
                break
    except httpx.HTTPError:
        pass
    return description, ticket_url


def parse_date_text(text):
    """Преобразует русскую дату вида «25 сентября 2026» в datetime."""
    if not text:
        return None
    match = re.search(r'(\d{1,2})\s+([А-Яа-я]+)\s+(\d{4})', text)
    if not match:
        return None
    months = {
        'января': 1,
        'февраля': 2,
        'марта': 3,
        'апреля': 4,
        'мая': 5,
        'июня': 6,
        'июля': 7,
        'августа': 8,
        'сентября': 9,
        'октября': 10,
        'ноября': 11,
        'декабря': 12,
    }
    day, month_name, year = match.groups()
    month = months.get(month_name.lower())
    if month:
        return datetime(int(year), month, int(day))
    return None


def print_events(events):
    """Проверяет и выводит найденные мероприятия в UTF-8 JSON."""
    if not events:
        raise SystemExit('Событий не найдено: возможно, изменилась вёрстка сайта.')
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps([asdict(event) for event in events], ensure_ascii=False, indent=2, default=str))


def run():
    """Собирает афишу Манежа и передает ее в print_events."""
    events = []
    seen = set()

    with httpx.Client(headers=HEADERS, follow_redirects=True) as client:
        for page in range(1, 6):
            url = SOURCE_URL if page == 1 else f'{SOURCE_URL}?paged={page}'
            response = client.get(url, timeout=20.0)
            if response.status_code == 404:
                break
            response.raise_for_status()
            soup = BeautifulSoup(response.text, 'lxml')
            cards = soup.select('div.flow__entry.post')
            if not cards:
                break

            for card in cards:
                title_link = card.select_one('.card__title')
                if title_link is None:
                    continue
                title = clean(title_link.get_text(' '))
                href = title_link.get('href')
                if not title or not href:
                    continue

                event_url = urljoin(SOURCE_URL, href)
                if event_url in seen:
                    continue
                seen.add(event_url)

                meta = card.select_one('.card__meta__info')
                date_text = clean(meta.get_text(' ') if meta else None)
                calendar_link = card.select_one('a[href*="calendar.google.com"]')
                google_url = calendar_link.get('href') if calendar_link else None
                start, end = parse_calendar_url(google_url)
                starts_at = datetime.strptime(start, '%Y-%m-%dT%H:%M:%S') if start else parse_date_text(date_text)
                venue = None
                if google_url:
                    location = parse_qs(urlparse(google_url).query).get('location', [None])[0]
                    venue = unescape(location) if location else None
                description, ticket_url = parse_detail(client, event_url)
                events.append(
                    Event(
                        title=title,
                        starts_at=starts_at,
                        venue=venue,
                        description=description,
                        url=event_url,
                        ticket_url=ticket_url,
                        tickets='link_available' if ticket_url else 'unknown',
                    )
                )

    print_events(events)


def main():
    """Разбирает аргументы и запускает сбор афиши."""
    parser = argparse.ArgumentParser(description='Сбор афиши Манежа (SRC-023)')
    parser.parse_args()
    run()


if __name__ == '__main__':
    main()
