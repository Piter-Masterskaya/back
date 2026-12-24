import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

SOURCE = 'hermitage_25'
SOURCE_URL = 'https://www.hermitagemuseum.org/hermitagetheatre/afisha/'
API_URL = 'https://www.hermitagemuseum.org/api/other/load/hermitagetheatre_afisha'
HEADERS = {'User-Agent': 'Mozilla/5.0 (compatible; CulturalEventsParser/1.0)', 'Accept-Language': 'ru-RU,ru;q=0.9'}
COLLECTED_AT = datetime.now().astimezone().isoformat(timespec='seconds')


@dataclass
class Event:
    """Одно мероприятие или сеанс в общем формате проекта."""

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


def deduplicate(events):
    """Удаляет повторяющиеся записи по названию, времени и ссылке."""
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
        raise SystemExit('Событий не найдено: возможно, изменилась вёрстка API.')
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps([asdict(event) for event in events], ensure_ascii=False, indent=2, default=str))


def run():
    """Обходит страницы афиши Эрмитажа и собирает объекты Event."""
    events = []
    with httpx.Client(headers=HEADERS, follow_redirects=True) as client:
        for page in range(1, 6):
            response = client.get(API_URL, params={'lng': 'ru', 'page': page}, timeout=20.0)
            response.raise_for_status()
            payload = response.json()
            data = payload.get('data', {})
            elements = data.get('elements', [])
            if not elements:
                break

            for item in elements:
                title = clean(item.get('head') or item.get('head_en'))
                if not title:
                    continue

                date_raw = item.get('datetime')
                time_raw = clean(item.get('startTime'))
                starts_at = None
                if date_raw:
                    try:
                        date_part = datetime.strptime(str(date_raw)[:10], '%Y-%m-%d').date()
                        time_match = re.match(r'(\d{1,2})[.:](\d{2})', time_raw or '')
                        if time_match:
                            starts_at = datetime(
                                date_part.year,
                                date_part.month,
                                date_part.day,
                                int(time_match.group(1)),
                                int(time_match.group(2)),
                            )
                        else:
                            starts_at = datetime.combine(date_part, datetime.min.time())
                    except ValueError:
                        starts_at = None

                location = clean(item.get('location') or item.get('location_en'))
                address = clean(item.get('address') or item.get('address_en'))
                venue = f'{location}, {address}' if location and address else location or address
                description = clean(item.get('text') or item.get('subhead'))
                link = item.get('link')
                event_url = urljoin(SOURCE_URL, link) if link else SOURCE_URL

                events.append(
                    Event(
                        title=title,
                        starts_at=starts_at,
                        venue=venue,
                        description=description,
                        url=event_url,
                        ticket_url='https://tickets.hermitagemuseum.org',
                        tickets='unknown',
                    )
                )

            if page >= int(data.get('totalPages') or page):
                break

    events = deduplicate(events)
    print_events(events)


def main():
    """Разбирает аргументы и запускает сбор афиши Эрмитажа."""
    parser = argparse.ArgumentParser(description='Сбор афиши Эрмитажа (SRC-025)')
    parser.parse_args()
    run()


if __name__ == '__main__':
    main()
