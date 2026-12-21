"""
Эксперимент: парсер концертной афиши ГМП «Исаакиевский собор» (источник SRC-026).

Парсит HTML-страницу афиши https://cathedral.ru/ru/concerts, извлекает концерты,
даты, площадки проведения, статус билетов, проверяет дубликаты и сохраняет
в data/sample_output.json.

Запуск:
    python parser.py

Зависимости:
    pip install -r requirements.txt
"""

import hashlib
import json
import re
import sqlite3
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

MSK = timezone(timedelta(hours=3))
SOURCE_ID = 'cathedral_26'
BASE_URL = 'https://cathedral.ru'
AFISHA_URL = 'https://cathedral.ru/ru/concerts'

MONTHS_SHORT_RU = {
    'янв': 1,
    'фев': 2,
    'мар': 3,
    'апр': 4,
    'мая': 5,
    'май': 5,
    'июн': 6,
    'июл': 7,
    'авг': 8,
    'сен': 9,
    'окт': 10,
    'ноя': 11,
    'дек': 12,
}


@dataclass
class Event:
    title: str
    starts_at: str
    venue: str
    description: str | None
    url: str
    ticket_url: str | None
    tickets: str
    source: str
    collected_at: str

    def uid(self) -> str:
        raw = f'{self.source}|{self.title.lower()}|{self.starts_at}|{self.venue.lower()}'
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def deduplicate(events: list[Event], db_path: Path) -> tuple[int, int]:
    """Сохраняет события в локальный SQLite (в .gitignore) и считает новые/обновленные."""
    conn = sqlite3.connect(db_path)
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS seen_events (
            uid TEXT PRIMARY KEY,
            tickets TEXT NOT NULL,
            updated_at TEXT NOT NULL
        )
        """
    )
    new_or_changed = 0
    for ev in events:
        uid = ev.uid()
        row = conn.execute('SELECT tickets FROM seen_events WHERE uid = ?', (uid,)).fetchone()
        if row is None or row[0] != ev.tickets:
            new_or_changed += 1
        conn.execute(
            """
            INSERT INTO seen_events (uid, tickets, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(uid) DO UPDATE SET
                tickets = excluded.tickets,
                updated_at = excluded.updated_at
            """,
            (uid, ev.tickets, ev.collected_at),
        )
    conn.commit()
    conn.close()
    return len(events), new_or_changed


def parse_afisha(max_pages: int = 2) -> list[Event]:
    headers = {'User-Agent': 'Mozilla/5.0 (compatible; PiterMasterskayaBot/0.1)'}
    collected_at = datetime.now(MSK).isoformat(timespec='seconds')
    events: list[Event] = []
    seen_keys: set[str] = set()

    for page in range(1, max_pages + 1):
        url = AFISHA_URL if page == 1 else f'{AFISHA_URL}?page={page}'
        try:
            resp = httpx.get(url, headers=headers, timeout=15.0, follow_redirects=True)
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            print(f'[ERROR] Не удалось загрузить {url}: {exc}', file=sys.stderr)
            break

        soup = BeautifulSoup(resp.text, 'lxml')
        rows = soup.select('div.concert-row')
        if not rows:
            break

        for row in rows:
            link = row.select_one('a.title')
            if not link:
                continue

            title = link.get_text(' ', strip=True)
            href = str(link.get('href') or '').strip()
            if not title or not href:
                continue
            full_url = urljoin(BASE_URL, href)

            day_el = row.select_one('.day')
            month_el = row.select_one('.month')
            year_el = row.select_one('.year')
            time_el = row.select_one('.time')
            if not (day_el and month_el and year_el and time_el):
                continue

            day = int(day_el.get_text(strip=True))
            month_str = month_el.get_text(strip=True).lower().rstrip('.')[:3]
            month = MONTHS_SHORT_RU.get(month_str)
            if not month:
                continue
            year = int(year_el.get_text(strip=True))
            time_str = time_el.get_text(strip=True)
            starts_at = f'{year:04d}-{month:02d}-{day:02d} {time_str}:00'

            # Извлекаем площадку из "Место проведения: ..."
            row_text = row.get_text('\n', strip=True)
            venue_match = re.search(r'Место проведения:\s*([^\n\r]+)', row_text)
            venue = venue_match.group(1).strip(' .') if venue_match else 'Музей-памятник «Исаакиевский собор»'

            # Извлекаем название программы из заголовков внутри .content
            content_headers = [
                h.get_text(' ', strip=True) for h in row.select('.content h2, .content h3') if h.get_text(strip=True)
            ]
            description = ' — '.join(content_headers) if content_headers else None

            buy_el = row.select_one("a.btn-red, a[href*='tickets.cathedral.ru']")
            if buy_el:
                tickets = 'available'
                ticket_url = urljoin(BASE_URL, str(buy_el.get('href') or ''))
            elif re.search(r'проданы|нет билетов', row_text, re.I):
                tickets = 'sold_out'
                ticket_url = None
            else:
                tickets = 'unknown'
                ticket_url = None

            dedup_key = f'{title}|{starts_at}|{venue}'
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)

            events.append(
                Event(
                    title=title,
                    starts_at=starts_at,
                    venue=venue,
                    description=description,
                    url=full_url,
                    ticket_url=ticket_url,
                    tickets=tickets,
                    source=SOURCE_ID,
                    collected_at=collected_at,
                )
            )

    return events


def main() -> None:
    base_dir = Path(__file__).resolve().parent
    data_dir = base_dir / 'data'
    data_dir.mkdir(exist_ok=True)

    events = parse_afisha()
    total, fresh = deduplicate(events, base_dir / '.state.db')
    print(f'[{SOURCE_ID}] Собрано: {total}, новых или изменивших статус: {fresh}')

    out_path = data_dir / 'sample_output.json'
    out_path.write_text(
        json.dumps([asdict(e) for e in events], ensure_ascii=False, indent=2),
        encoding='utf-8',
    )


if __name__ == '__main__':
    main()
