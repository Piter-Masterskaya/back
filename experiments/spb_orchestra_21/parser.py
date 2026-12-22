"""
Эксперимент: парсер концертной афиши СПб ГАСО (источник SRC-021).

Парсит HTML-афишу https://spb-orchestra.ru (и главную страницу),
извлекает концерты из сетки JetEngine, определяет дату, площадку и статус
билетов, проверяет дубликаты и сохраняет в data/sample_output.json.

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
SOURCE_ID = 'spb_orchestra_21'
BASE_URL = 'https://spb-orchestra.ru'
AFISHA_URL = 'https://spb-orchestra.ru'
DEFAULT_VENUE = 'Дворец Белосельских-Белозерских, Невский пр., 41'

MONTHS_SHORT_RU = {
    'янв': 1,
    'фев': 2,
    'мар': 3,
    'апр': 4,
    'май': 5,
    'мая': 5,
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


def parse_afisha() -> list[Event]:
    headers = {
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
    }
    try:
        resp = httpx.get(AFISHA_URL, headers=headers, timeout=20.0, follow_redirects=True)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        print(f'[ERROR] Не удалось загрузить {AFISHA_URL}: {exc}', file=sys.stderr)
        return []

    soup = BeautifulSoup(resp.text, 'lxml')
    items = soup.select('.jet-listing-grid__item')
    if not items:
        try:
            resp = httpx.get(BASE_URL, headers=headers, timeout=20.0, follow_redirects=True)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, 'lxml')
            items = soup.select('.jet-listing-grid__item')
        except httpx.HTTPError as exc:
            print(f'[ERROR] Не удалось загрузить {BASE_URL}: {exc}', file=sys.stderr)
            return []

    now = datetime.now(MSK)
    collected_at = now.isoformat(timespec='seconds')
    events: list[Event] = []
    seen_keys: set[str] = set()

    for item in items:
        fields = [s.strip() for s in item.stripped_strings if s.strip()]
        if len(fields) < 3 or not fields[0].isdigit():
            continue

        day = int(fields[0])
        month = MONTHS_SHORT_RU.get(fields[1].lower()[:3])
        if not month:
            continue

        year = now.year + 1 if month < now.month else now.year
        # Время начала на общей афише не выводится (по умолчанию вечерние концерты 19:00)
        starts_at = f'{year:04d}-{month:02d}-{day:02d} 19:00:00'

        rest = [f for f in fields[2:] if 'билеты проданы' not in f.lower()]
        if not rest:
            continue

        title = rest[0]
        venue = DEFAULT_VENUE
        desc_parts: list[str] = []

        for val in rest[1:]:
            if 'белосельских' in val.lower() or 'невский' in val.lower() or 'зал' in val.lower():
                venue = val
            else:
                desc_parts.append(val)

        description = ' — '.join(desc_parts) if desc_parts else None

        link_el = item.select_one("a[href*='/concerts/'], a[href*='spb-orchestra.ru']")
        href = str(link_el.get('href') or '').strip() if link_el else AFISHA_URL
        full_url = urljoin(BASE_URL, href)

        item_text = item.get_text(' ', strip=True)
        if re.search(r'все билеты проданы|нет билетов', item_text, re.I):
            tickets = 'sold_out'
        else:
            tickets = 'available'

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
                ticket_url=None,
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
