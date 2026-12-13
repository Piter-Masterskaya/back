import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from html import unescape

import httpx
from bs4 import BeautifulSoup

SOURCE = 'rusmuseum_24'
SOURCE_URL = 'https://ticket.rusmuseum.ru/?id=6&sid=304'
API_URL = 'https://ticket.rusmuseum.ru/api/afisha'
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
    """Очищает HTML-строку от тегов и лишних пробелов."""
    if not text:
        return None
    text = unescape(text)
    return re.sub(r'\s+', ' ', BeautifulSoup(text, 'lxml').get_text(' ')).strip() or None


def deduplicate(events):
    """Удаляет повторяющиеся сеансы по названию, времени и ссылке."""
    result = []
    seen = set()
    for event in events:
        key = (event.title, event.starts_at, event.url)
        if key not in seen:
            seen.add(key)
            result.append(event)
    return result


def print_events(events):
    """Проверяет и выводит найденные сеансы в UTF-8 JSON."""
    if not events:
        raise SystemExit('Событий не найдено: возможно, изменилась вёрстка API.')
    sys.stdout.reconfigure(encoding='utf-8')
    print(json.dumps([asdict(event) for event in events], ensure_ascii=False, indent=2, default=str))


def run():
    """Загружает API Русского музея и объединяет мероприятия с сеансами."""
    with httpx.Client(headers=HEADERS, follow_redirects=True) as client:
        response = client.get(API_URL, params={'id': 6, 'sid': 304, 'lang': 'ru'}, timeout=20.0)
        response.raise_for_status()
        payload = response.json()

    response_data = payload.get('response', payload)
    venues = response_data.get('venues', [])
    calendar = response_data.get('calendar', [])
    actions = response_data.get('action', [])

    venue_by_id = {
        str(item.get('seatroot_id')): {
            'name': clean(item.get('seatroot_ru')),
            'address': clean(item.get('address_ru')),
        }
        for item in venues
    }
    sessions_by_event = {}
    for session in calendar:
        sessions_by_event.setdefault(str(session.get('event_id', '')), []).append(session)

    events = []
    for action in actions:
        title = clean(action.get('event_ru'))
        if not title:
            continue

        venue = venue_by_id.get(str(action.get('seatroot_id')), {})
        venue_name = venue.get('name')
        venue_address = venue.get('address')
        if venue_name and venue_address:
            venue_text = venue_name if venue_address in venue_name else f'{venue_name}, {venue_address}'
        else:
            venue_text = venue_name or venue_address

        description = clean(action.get('descript_ru'))
        sessions = sessions_by_event.get(str(action.get('event_id', '')), [])
        if not sessions:
            sessions = [{}]

        for session in sessions:
            date_text = clean(session.get('eventday'))
            time_text = clean(session.get('eventtime'))
            starts_at = None
            if date_text:
                try:
                    starts_at = datetime.strptime(
                        f'{date_text} {time_text or ""}'.strip(),
                        '%d.%m.%Y %H:%M',
                    )
                except ValueError:
                    starts_at = None

            available = int(action.get('totalticketcount') or 0)
            events.append(
                Event(
                    title=title,
                    starts_at=starts_at,
                    venue=venue_text,
                    description=description,
                    url=SOURCE_URL,
                    ticket_url=SOURCE_URL,
                    tickets='link_available' if available > 0 else 'unknown',
                )
            )

    events = deduplicate(events)
    print_events(events)


def main():
    """Разбирает аргументы и запускает сбор билетов Русского музея."""
    parser = argparse.ArgumentParser(description='Сбор билетов Русского музея (SRC-024)')
    parser.parse_args()
    run()


if __name__ == '__main__':
    main()
