"""SRC-053 — Подписные экскурсии."""

import json
import re
import sys
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin
from zoneinfo import ZoneInfo

import httpx
from lxml import html

URL = 'https://www.podpisnie.ru/podpisnye-ekskursii/'
SOURCE = 'podpisnie_53'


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


def descriptions(client):
    """Связывает экскурсии с календарём по ссылке на билет."""
    try:
        calendar = fetch(client, urljoin(URL, '/events/'))
        scripts = calendar.xpath('//script[contains(.,"let events")]/text()')
        for script in scripts:
            payload = script.split('`', 2)[1]
            for item in json.loads(payload).values():
                if item.get('link_event') and item.get('descr'):
                    fragment = html.fragment_fromstring(
                        item['descr'], create_parent=True
                    )
                    yield (
                        item['link_event'],
                        clean(' '.join(fragment.itertext())),
                    )
    except (httpx.HTTPError, ValueError, IndexError) as error:
        print('Календарь недоступен', error, file=sys.stderr)


def parse(client, root, now):
    details = dict(descriptions(client))
    blocks = root.xpath('//div[@class="total-submit"]')
    for block in blocks:
        links = block.xpath('./a[@href]')
        titles = block.xpath('./span')
        if not links or not titles:
            continue
        link = links[0]
        label = clean(link.text_content())
        match = re.search(
            r'(\d{1,2} [а-яё]+)(?: (\d{4}))? (\d{1,2}:\d{2})', label, re.I
        )
        if not match:
            raise ValueError(f'Неизвестный формат даты {label}')
        start = start_time(match[1], match[3], now, match[2])
        yield (
            clean(titles[0].text_content()),
            start,
            'Санкт-Петербург',
            details.get(urljoin(URL, link.get('href'))),
            URL,
            link.get('href'),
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
