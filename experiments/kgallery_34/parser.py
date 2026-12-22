"""Парсер выставок KGallery (источник 34)."""

import argparse
import json
import logging
import re
import sys
from dataclasses import asdict, dataclass
from datetime import date, datetime
from html import unescape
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

LOGGER = logging.getLogger(__name__)
HEADERS = {'User-Agent': USER_AGENT}
DATE_PATTERN = re.compile(
    rf'(\d{{1,2}})\s+({"|".join(map(re.escape, MONTHS))})(?:\s+(\d{{4}}))?' r'|(\d{1,2})[./](\d{1,2})(?:[./](\d{4}))?',
    re.IGNORECASE,
)


@dataclass
class Event:
    """Одно мероприятие в общем формате проекта."""

    title: str
    starts_at: datetime | None
    ends_at: datetime | None
    venue: str | None
    description: str | None
    url: str
    ticket_url: str | None
    tickets: str
    source: str
    collected_at: str


def clean(text: str | None) -> str | None:
    """Очищает HTML-текст от тегов и лишних пробелов."""
    if not text:
        return None
    text = BeautifulSoup(unescape(text), 'lxml').get_text(' ')
    return re.sub(r'\s+', ' ', text).strip() or None


def parse_range(
    text: str | None,
    reference_date: date | None = None,
) -> tuple[datetime | None, datetime | None]:
    """Извлекает даты периода и восстанавливает отсутствующий год."""
    if not text:
        return None, None
    reference_date = reference_date or date.today()
    matches = list(DATE_PATTERN.finditer(text))
    if not matches:
        return None, None

    def parts(match: re.Match) -> tuple[int, int, int | None]:
        """Возвращает день, месяц и указанный на странице год."""
        if match.group(1):
            return (
                int(match.group(1)),
                MONTHS.get(match.group(2).lower(), 0),
                int(match.group(3)) if match.group(3) else None,
            )
        return (
            int(match.group(4)),
            int(match.group(5)),
            int(match.group(6)) if match.group(6) else None,
        )

    def make_date(item: tuple[int, int, int | None], year: int) -> datetime:
        """Создаёт дату из частей и выбранного года."""
        return datetime(year, item[1], item[0])

    items = [parts(match) for match in matches]
    if text.strip().lower().startswith('до '):
        item = items[-1]
        end = make_date(item, item[2] or reference_date.year)
        if item[2] is None and end.date() < reference_date:
            end = end.replace(year=end.year + 1)
        return None, end

    start_item = items[0]
    if len(items) == 1:
        start = make_date(start_item, start_item[2] or reference_date.year)
        if start_item[2] is None and start.date() < reference_date:
            start = start.replace(year=start.year + 1)
        return start, None

    end_item = items[1]
    if start_item[2] is not None:
        start_year = start_item[2]
    elif end_item[2] is not None:
        start_year = end_item[2] - ((start_item[1], start_item[0]) > (end_item[1], end_item[0]))
    else:
        candidates = []
        for year in range(reference_date.year - 1, reference_date.year + 2):
            start = make_date(start_item, year)
            end_year = year + ((end_item[1], end_item[0]) < (start_item[1], start_item[0]))
            end = make_date(end_item, end_year)
            if start.date() <= reference_date <= end.date():
                distance = 0
            elif reference_date < start.date():
                distance = (start.date() - reference_date).days
            else:
                distance = (reference_date - end.date()).days
            candidates.append((distance, start, end))
        _, start, end = min(candidates, key=lambda candidate: candidate[0])
        return start, end

    start = make_date(start_item, start_year)
    end_year = end_item[2] or start_year
    if end_item[2] is None and ((end_item[1], end_item[0]) < (start_item[1], start_item[0])):
        end_year += 1
    end = make_date(end_item, end_year)
    return (start, end) if end >= start else (None, None)


def is_current(
    starts_at: datetime | None,
    ends_at: datetime | None,
    reference_date: date,
) -> bool:
    """Проверяет, не завершилась ли выставка к указанной дате."""
    if ends_at:
        return ends_at.date() >= reference_date
    return starts_at is None or starts_at.date() >= reference_date


def get_soup(url: str) -> BeautifulSoup:
    """Скачивает страницу сайта и возвращает её HTML-дерево."""
    try:
        response = httpx.get(
            url,
            headers=HEADERS,
            timeout=REQUEST_TIMEOUT,
            follow_redirects=True,
        )
        response.raise_for_status()
    except httpx.HTTPError:
        LOGGER.exception('Не удалось загрузить страницу: %s', url)
        raise
    return BeautifulSoup(response.text, 'lxml')


def find_ticket_url(soup: BeautifulSoup) -> str | None:
    """Ищет опубликованную ссылку покупки на странице выставки."""
    for link in soup.select('a[href]'):
        href = link.get('href', '').strip()
        label = (clean(link.get_text(' ')) or '').lower()
        if (
            href
            and not href.startswith('#')
            and not href.lower().startswith('javascript:')
            and ('билет' in label or 'radario' in href.lower() or 'tickets.' in href.lower())
        ):
            return urljoin(BASE_URL, href)
    return None


def collect_events(reference_date: date | None = None) -> list[Event]:
    """Собирает актуальные выставки и билетные ссылки с их страниц."""
    reference_date = reference_date or date.today()
    collected_at = datetime.now().astimezone().isoformat(timespec='seconds')
    soup = get_soup(URL)
    events = []
    seen = set()

    for card in soup.select('.t772__col'):
        title_link = card.select_one('.t-card__title a[href], a.t-card__link[href]')
        if title_link is None:
            continue
        title = clean(title_link.get_text(' '))
        raw_href = title_link.get('href')
        if not title or not raw_href:
            continue
        event_url = urljoin(BASE_URL, raw_href)
        if event_url in seen:
            continue
        seen.add(event_url)

        date_tag = card.select_one('.t-card__uptitle')
        date_text = clean(date_tag.get_text(' ') if date_tag else None)
        starts_at, ends_at = parse_range(date_text, reference_date)
        if date_text and starts_at is None and ends_at is None:
            LOGGER.warning(
                'Не удалось определить период выставки %s; карточка пропущена.',
                title,
            )
            continue
        if not is_current(starts_at, ends_at, reference_date):
            continue

        description_tag = card.select_one('.t-card__descr')
        description = clean(description_tag.get_text(' ') if description_tag else None)
        ticket_url = None
        detail_text = ''
        try:
            detail = get_soup(event_url)
            ticket_url = find_ticket_url(detail)
            detail_text = detail.get_text(' ').lower()
        except httpx.HTTPError as error:
            LOGGER.warning(
                'Не удалось прочитать страницу выставки %s: %s',
                event_url,
                error,
            )

        tickets = 'link_available' if ticket_url else 'none' if 'вход свободный' in detail_text else 'unknown'
        events.append(
            Event(
                title=title,
                starts_at=starts_at,
                ends_at=ends_at,
                venue=VENUE,
                description=description,
                url=event_url,
                ticket_url=ticket_url,
                tickets=tickets,
                source=SOURCE,
                collected_at=collected_at,
            )
        )
    return events


def print_events(events: list[Event]) -> None:
    """Выводит первые пять найденных мероприятий в JSON."""
    if not events:
        LOGGER.warning('Актуальные выставки не найдены.')
    sys.stdout.reconfigure(encoding='utf-8')
    print(
        json.dumps(
            [asdict(event) for event in events[:MAX_SAMPLE_EVENTS]],
            ensure_ascii=False,
            indent=2,
            default=str,
        )
    )


def main() -> None:
    """Разбирает аргументы и запускает сбор KGallery."""
    parser = argparse.ArgumentParser(description='Сбор выставок KGallery (SRC-034)')
    parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
    try:
        print_events(collect_events())
    except httpx.HTTPError as error:
        raise SystemExit(1) from error


if __name__ == '__main__':
    main()
