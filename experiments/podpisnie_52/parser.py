"""SRC-052 — Подписные издания — календарь."""

import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
from lxml import html

URL = 'https://www.podpisnie.ru/events/'
SOURCE = 'podpisnie_52'


def clean(text):
    return ' '.join(text.split())


def fetch(client, url):
    response = client.get(url)
    response.raise_for_status()
    return html.fromstring(response.text)


MONTHS = (
    'января февраля марта апреля мая июня июля августа '
    'сентября октября ноября декабря'
).split()


def start_time(label, clock, now, year=None):
    day, name = label.lower().split()
    month = MONTHS.index(name) + 1
    if not year:
        year = (
            now.year + int(now.month - month > 6) - int(month - now.month > 6)
        )
    return datetime.strptime(f'{year}-{month}-{day} {clock}', '%Y-%m-%d %H:%M')


def parse(client, root, now):
    scripts = root.xpath('//script[contains(.,"let events")]/text()')
    active = root.xpath('//a[contains(@class,"item_active")]/@href')
    years = re.findall(r'year=(\d{4})', ' '.join(active))
    year = int(years[0]) if years else now.year
    for script in scripts:
        payload = script.split('`', 2)[1]
        for item in json.loads(payload).values():
            title = clean(item['title'])
            start = start_time(item['eventDate'], item['startTime'], now, year)
            fragment = html.fragment_fromstring(
                item.get('descr') or '', create_parent=True
            )
            description = clean(' '.join(fragment.itertext()))
            venue = 'Подписные издания'
            if 'подписные экскурсии' in title.lower():
                venue = 'Санкт-Петербург'
            yield title, start, venue, description, URL, item.get('link_event')


def collect(client, now):
    root = fetch(client, URL)
    events = {}
    for title, start, venue, description, url, ticket in parse(
        client, root, now
    ):
        if not title:
            continue
        ticket = urljoin(URL, ticket) if ticket else None
        key = (title, start, url, ticket)
        events[key] = {
            'title': title,
            'starts_at': start.strftime('%Y-%m-%d %H:%M:%S')
            if start
            else None,
            'venue': venue,
            'description': description or None,
            'url': url,
            'ticket_url': ticket,
            'tickets': 'link_available' if ticket else 'unknown',
            'source': SOURCE,
            'collected_at': now.isoformat(),
        }
    if not events:
        raise ValueError('Нет событий. Проверьте расписание и разметку.')
    return list(events.values())


def main():
    now = datetime.now(ZoneInfo('Europe/Moscow')).replace(microsecond=0)
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        events = collect(client, now)
    path = Path(__file__).parent / 'data/sample_output.json'
    path.parent.mkdir(exist_ok=True)
    path.write_text(
        json.dumps(events, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )
    print(len(events), path)


if __name__ == '__main__':
    try:
        main()
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as error:
        sys.exit(str(error))
