"""Афиша. Особняк Мясникова."""

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import httpx
from lxml import html

URL = 'https://osobnyak-myasnikova.ru/afisha/'
SOURCE = 'myasnikov_46'
TIMEZONE = ZoneInfo('Europe/Moscow')

MONTHS = {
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

MONTHS.update(
    {
        name: i
        for i, name in enumerate(
            (
                'janvier février mars avril mai juin juillet '
                'août septembre octobre novembre décembre'
            ).split(),
            1,
        )
    }
)
CLOCK = r'(?:[01]?\d|2[0-3]):[0-5]\d'
DAY = re.compile(
    r'(?<![\d.])(\d{1,2}(?:(?:,\s*|\s+и\s+)\d{1,2})*)\s+('
    + '|'.join(MONTHS)
    + r')\b(?:\s+(20\d\d))?',
    re.I,
)
TIMES = re.compile(
    r'^[\s,]*(?:в|с|à)?\s*('
    + CLOCK
    + r'(?:(?:,\s*|\s+и\s+)'
    + CLOCK
    + r')*)\b',
    re.I,
)


def clean(text: str) -> str:
    """Удаляет невидимые символы и лишние пробелы."""
    text = re.sub(r'[\ufeff\u200b\u200e]', '', text)
    return re.sub(r'\s+', ' ', text).strip()


def nodes(root, name):
    return root.xpath(
        './/*[contains(concat(" ", normalize-space(@class), " "), $name)]',
        name=f' {name} ',
    )


def starts(schedule, reference):
    """Извлекает даты и время с учётом перехода через Новый год."""
    for match in DAY.finditer(schedule):
        days, month, year = match.groups()
        if re.search(r'\d\s*[-–—]\s*$', schedule[: match.start()]):
            continue
        month_number = MONTHS[month.lower()]
        event_year = (
            int(year)
            if year
            else reference.year
            + int(reference.month - month_number > 6)
            - int(month_number - reference.month > 6)
        )
        date_end = match.end()
        clock = TIMES.match(schedule[date_end:])
        times = re.findall(CLOCK, clock[1]) if clock else [None]
        for day_number in re.findall(r'\d+', days):
            try:
                day = date(event_year, month_number, int(day_number))
            except ValueError:
                continue
            for value in times:
                if value:
                    hour, minute = map(int, value.split(':'))
                    yield datetime(
                        event_year,
                        month_number,
                        day.day,
                        hour,
                        minute,
                        tzinfo=TIMEZONE,
                    ).isoformat()
                else:
                    yield day.isoformat()


def cards(root):
    group, subtitle, venue = (
        'content__card-item',
        'content__card-subtitle',
        'Особняк Мясникова',
    )
    for card in nodes(root, group):
        links = card.xpath(
            './/*[contains(@class,"content__card-title")]//a[@href]'
        )
        when = nodes(card, subtitle)
        if links and when:
            a = links[0]
            yield (
                clean(a.text_content()),
                clean(when[0].text_content()),
                venue,
                None,
                urljoin(URL, a.get('href')),
                None,
            )


def parse(page, now):
    """Возвращает события из HTML без повторяющихся записей."""
    root = html.document_fromstring(page)
    source = cards(root)
    seen = set()
    for title, raw, venue, description, url, ref in source:
        if not title or urlsplit(url).scheme not in ('https', 'http'):
            continue
        for start in list(
            starts(
                raw,
                ref or now.date(),
            )
        ) or [None]:
            identity = (url, title, start or raw)
            if identity in seen:
                continue
            seen.add(identity)
            has_time = start and len(start) > 10
            info = description
            if not has_time and raw not in (info or ''):
                info = (info + ' ' if info else '') + raw
            yield {
                'title': title,
                'starts_at': datetime.fromisoformat(start).strftime(
                    '%Y-%m-%d %H:%M:%S'
                )
                if has_time
                else None,
                'venue': venue,
                'description': info,
                'url': url,
                'ticket_url': None,
                'tickets': 'unknown',
                'source': SOURCE,
                'collected_at': now.isoformat(),
            }


def enrich(client, events):
    cache = {}
    for event in events:
        url = event['url']
        if urlsplit(url).hostname != urlsplit(URL).hostname:
            continue
        if url not in cache:
            cache[url] = None
            try:
                response = client.get(url)
                response.raise_for_status()
                doc = html.fromstring(response.text)
                values = doc.xpath(
                    '//*[contains(@class,"mainBlock__text")]/p//text()'
                )
                if not values:
                    values = doc.xpath('//*[@itemprop="description"]//text()')
                if not values:
                    values = doc.xpath('//meta[@name="description"]/@content')
                text = clean(' '.join(values))
                while len(text) > 1:
                    mid = len(text) // 2
                    right_start = mid + 1
                    if text[mid] != ' ' or text[:mid] != text[right_start:]:
                        break
                    text = text[:mid]
                cache[url] = text or None
            except (
                httpx.HTTPError,
                ValueError,
                html.etree.ParserError,
            ) as error:
                print(url, error, file=sys.stderr)
        if cache[url]:
            event['description'] = ' '.join(
                filter(None, [event['description'], cache[url]])
            )


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument(
        '--output',
        type=Path,
        default=Path(__file__).parent / 'data/sample_output.json',
    )
    cli.add_argument('--html-file', '--html', dest='html', type=Path)
    cli.add_argument('--as-of', type=date.fromisoformat)
    cli.add_argument('--details', action='store_true')
    args = cli.parse_args()
    now = datetime.now(TIMEZONE).replace(microsecond=0)
    if args.as_of:
        now = datetime.combine(args.as_of, datetime.min.time(), TIMEZONE)
    with httpx.Client(timeout=20, follow_redirects=True) as client:
        if args.html:
            page = args.html.read_text(encoding='utf-8')
        else:
            response = client.get(URL)
            response.raise_for_status()
            page = response.text
        events = list(parse(page, now))
        if not events:
            raise ValueError(
                'Нет подходящих событий. Проверьте разметку и доступ'
            )
        if args.details:
            enrich(client, events)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(events, ensure_ascii=False, indent=2) + chr(10),
        encoding='utf-8',
    )
    print(len(events), args.output)


if __name__ == '__main__':
    try:
        main()
    except (
        ValueError,
        httpx.HTTPError,
        OSError,
        html.etree.ParserError,
    ) as exc:
        sys.exit(str(exc))
