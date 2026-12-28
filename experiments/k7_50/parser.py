"""SRC-050 — К7."""

import json
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
from lxml import html

URL = 'https://k7.su/events'
SOURCE = 'k7_50'


def clean(text):
    return ' '.join(text.split())


def fetch(client, url):
    response = client.get(url)
    response.raise_for_status()
    return html.fromstring(response.text)


def listings(root):
    for script in root.xpath('//script[contains(.,"allEvents")]/text()'):
        payload = json.loads(script.split('push(', 1)[1].rsplit(')', 1)[0])
        _, marker, content = payload[1].partition('"allEvents":')
        if marker:
            yield from json.JSONDecoder().raw_decode(content.lstrip())[0]


def parse(client, root, now):
    for item in listings(root):
        url = urljoin(URL, '/events/' + item['slug'])
        day = item['date'].split('T')[0]
        clock = item.get('time')
        start = datetime.fromisoformat(day + 'T' + clock) if clock else None
        hall = item.get('hallName') or item.get('location')
        venue = 'К7, ' + hall if hall else 'К7'
        description = None
        try:
            page = fetch(client, url)
            blocks = page.xpath('//*[contains(@class,"rich-text")]')
            if blocks:
                description = clean(' '.join(blocks[0].itertext()))
        except httpx.HTTPError as error:
            print(error, file=sys.stderr)
        yield (
            item['title'],
            start,
            venue,
            description,
            url,
            item.get('ticketUrl'),
        )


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
