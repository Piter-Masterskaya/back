"""Афиша. Брусницын."""

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import httpx
from lxml import html

URL = 'https://brusnitsyn.spb.ru/afisha'
SOURCE = 'brusnitsyn_47'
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


def lines(node):
    for br in node.xpath('.//br'):
        br.tail = '\n' + (br.tail or '')
    return [clean(x) for x in node.text_content().splitlines() if clean(x)]


def starts(schedule, reference):
    """Извлекает даты и время с учётом перехода через Новый год."""
    # Один интервал выставки хранится одной записью с датой открытия.
    span = re.search(
        r'(?<![\d.])(\d{1,2})\s*[-–—]\s*(\d{1,2})\s+'
        r'([а-яё]+)(?:\s+(20\d\d))?[, ]+с?\s*(' + CLOCK + ')',
        schedule,
        re.I,
    )
    if span and span[3].lower() in MONTHS:
        month = MONTHS[span[3].lower()]
        year = (
            int(span[4])
            if span[4]
            else reference.year
            + int(reference.month - month > 6)
            - int(month - reference.month > 6)
        )
        try:
            if int(span[1]) <= int(span[2]):
                date(year, month, int(span[2]))
                hour, minute = map(int, span[5].split(':'))
                yield datetime(
                    year, month, int(span[1]), hour, minute, tzinfo=TIMEZONE
                ).isoformat()
        except ValueError:
            return
        return
    numeric = re.search(
        r'с\s+(\d{1,2})\.(\d{1,2})\s+'
        r'по\s+(\d{1,2})\.(\d{1,2}),?\s+ежедневно\s+с\s+(' + CLOCK + ')',
        schedule,
        re.I,
    )
    if numeric:
        day_number, month_number, end_day, end_month = map(
            int, numeric.groups()[:4]
        )
        year = (
            reference.year
            + int(reference.month - month_number > 6)
            - int(month_number - reference.month > 6)
        )
        try:
            if date(year, month_number, day_number) <= date(
                year + int(end_month < month_number), end_month, end_day
            ):
                hour, minute = map(int, numeric[5].split(':'))
                yield datetime(
                    year,
                    month_number,
                    day_number,
                    hour,
                    minute,
                    tzinfo=TIMEZONE,
                ).isoformat()
        except ValueError:
            return
        return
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


def week(root):
    for block in nodes(root, 't-text'):
        current = None
        for line in lines(block):
            if re.fullmatch(r'[а-яё]+,\s*' + DAY.pattern, line, re.I):
                current = line
                continue
            time = TIMES.match(line)
            if current and time:
                time_end = time.end()
                tail = line[time_end:]
                end = re.match(r'^\s*[-–—]\s*' + CLOCK, tail)
                if end:
                    range_end = end.end()
                    tail = tail[range_end:]
                ambiguous = re.match(r'^\s+' + CLOCK, tail)
                if ambiguous:
                    second_end = ambiguous.end()
                    tail = tail[second_end:]
                title = tail.strip(' –—-')
                schedule = current + ' ' + line[: len(line) - len(tail)]
                parts = re.split(
                    r'\s+в\s+(?=театр|мастерской|падел-клубе'
                    r'|архитектурный|лектории|клубе)',
                    title,
                    maxsplit=1,
                    flags=re.I,
                )
                venue = 'Брусницын'
                if len(parts) > 1:
                    venue += ', ' + re.sub(r'\s+\d{1,2}\+$', '', parts[1])
                yield parts[0], schedule, venue, line, URL, None
            elif line.startswith(('🔸', '🧡')):
                yield (
                    line[1:].split(' (')[0].split(',')[0].strip(),
                    line,
                    'Брусницын',
                    line,
                    URL,
                    None,
                )


def parse(page, now):
    """Возвращает события из HTML без повторяющихся записей."""
    root = html.document_fromstring(page)
    source = week(root)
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


def main():
    cli = argparse.ArgumentParser()
    cli.add_argument(
        '--output',
        type=Path,
        default=Path(__file__).parent / 'data/sample_output.json',
    )
    cli.add_argument('--html-file', '--html', dest='html', type=Path)
    cli.add_argument('--as-of', type=date.fromisoformat)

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
