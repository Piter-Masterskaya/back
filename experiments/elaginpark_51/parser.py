"""Афиша. Елагин остров."""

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

URL = 'https://t.me/s/elaginpark'
SOURCE = 'elaginpark_51'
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


EVENT = re.compile(
    r'\b(?:фотовыставк|лекци|концерт|выставк|мастер[-‑ ]класс'
    r'|спектакл|фест|кинопоказ|кинотеатр|забег|экскурси|'
    r'встреч[ауи]|диджей|conférence|concert|atelier|projection|exposition)\w*',
    re.I,
)
REPORT = re.compile(
    r'\b(?:состоял(?:ся|ась|ось|ись)|прош(?:[её]л|ла|ли|ло)'
    r'|отмен\w*|фотоотч[её]т|спасибо всем)\b',
    re.I,
)


NUMERIC = re.compile(
    r'(?<![\d.])(\d{1,2})\.(0?[1-9]|1[0-2])'
    r'(?:\.(20\d\d))?(?!\d)(?:[/, ]+(?:в )?(' + CLOCK + r'))?'
)


def normalized(row):
    def replace(m):
        d, month, year, time = m.groups()
        name = list(MONTHS)[int(month) - 1]
        return clean(f"{d} {name} {year or ''} {time or ''}")

    return NUMERIC.sub(replace, row)


def telegram(root, now):
    channel = URL.split('/')[-1]
    posts = root.xpath('//*[@data-post]')
    if not posts:
        raise ValueError(
            'Нет data-post. Проверьте доступность публичного превью'
        )
    for post in posts:
        pid = post.get('data-post')
        content = nodes(post, 'tgme_widget_message_text')
        if not content or not re.fullmatch(channel + r'/\d+', pid):
            continue
        rows = lines(content[0])
        body = '\n'.join(rows)
        rows = [
            re.sub(r'\b(\d{1,2})\s*h\s*(\d{2})\b', r'\1:\2', r) for r in rows
        ]
        if (
            not EVENT.search(body)
            or REPORT.search(body)
            or not DAY.search(normalized(body))
        ):
            continue
        stamp = post.xpath('.//time/@datetime')
        ref = (
            datetime.fromisoformat(stamp[0].replace('Z', '+00:00'))
            .astimezone(TIMEZONE)
            .date()
            if stamp
            else None
        )
        venue = (
            'Большой каток Елагина острова'
            if re.search(r'Больш\w+ катк\w* Елагина острова', body, re.I)
            else None
        )
        for line in rows:
            place = re.match(
                r'^(?:📍\s*|(?:место(?: проведения)?|адрес'
                r'|lieu|adresse)\s*:\s*)(.+)',
                line,
                re.I,
            )
            if place:
                venue = place[1].strip()
                break
        if not venue and re.search(r'в Парке на Елагином острове', body, re.I):
            venue = 'Парк на Елагином острове'
        if (
            not venue
            and 'в Стеклодувной мастерской' in body
            and 'на Творческой даче' in body
        ):
            venue = 'Стеклодувная мастерская и Творческая дача'
        yield from post_events(
            rows, body, venue, ref or now.date(), 'https://t.me/' + pid
        )


def post_events(rows, body, venue, reference, post_url):
    """Связывает строки расписания с анонсами одной публикации."""
    candidates = []
    multiple = sum(line.startswith('📍') for line in rows) > 1
    for i, row in enumerate(rows):
        if re.match(r'^(?:📍|адрес|место проведения|lieu|adresse)', row, re.I):
            continue
        if re.search(
            r'\b(?:ауд\.?|аудитория|каб\.?)\s*\d+\.\d+', row, re.I
        ) and not DAY.search(row):
            continue
        match = DAY.search(normalized(row))
        if not match or re.search(
            r'регистраци|при[её]м заявок|дедлайн'
            r'|подать заявку|стартов\w+ номер',
            row,
            re.I,
        ):
            continue
        if re.search(r'\bдо\s*$', normalized(row)[: match.start()], re.I):
            continue
        title, location, text = rows[0], venue, body
        if (
            multiple
            and i
            and i + 1 < len(rows)
            and rows[i + 1].startswith('📍')
        ):
            title = rows[i - 1]
            location = rows[i + 1].lstrip('📍 ').strip()
            section_start, section_end = i - 1, i + 2
            text = '\n'.join(rows[section_start:section_end])
        address = re.search(CLOCK + r'/([^/\n]+)$', row)
        dates = list(starts(normalized(row), reference))
        candidates.append(
            (title, row, address[1] if address else location, text, dates)
        )
    timed = {
        (title, dt[:10])
        for title, _, _, _, dates in candidates
        for dt in dates
        if len(dt) > 10
    }
    for title, row, location, text, dates in candidates:
        for dt in dates:
            if (title, dt) not in timed:
                yield title, row, location, text, post_url, dt


def parse(page, now):
    """Возвращает события из HTML без повторяющихся записей."""
    root = html.document_fromstring(page)
    source = telegram(root, now)
    seen = set()
    for title, raw, venue, description, url, start in source:
        if not title or urlsplit(url).scheme not in ('https', 'http'):
            continue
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
