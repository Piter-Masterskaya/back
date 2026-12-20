"""
Эксперимент: парсер афиши ресторана Noisy River (источник SRC-054).

Скачивает страницу афиши https://noisyriver.ru, извлекает расписание концертов,
проверяет дубликаты и сохраняет результат в data/sample_output.json.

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
SOURCE_ID = 'noisy_river_54'
AFISHA_URL = 'https://noisyriver.ru/afisha/'
VENUE = 'Ресторан Noisy River (СПб, Набережная реки Фонтанки, 59)'

MONTHS_RU = {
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
    headers = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'}
    try:
        resp = httpx.get(AFISHA_URL, headers=headers, timeout=15.0, follow_redirects=True)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        print(f'[ERROR] Не удалось загрузить {AFISHA_URL}: {exc}', file=sys.stderr)
        return []

    soup = BeautifulSoup(resp.text, 'lxml')
    collected_at = datetime.now(MSK).isoformat(timespec='seconds')
    events: list[Event] = []
    seen_keys: set[str] = set()

    for h3 in soup.find_all('h3'):
        title = h3.get_text(' ', strip=True)
        if 'в Noisy River' not in title:
            continue

        card = None
        dt_match = None
        curr = h3.parent
        for _ in range(4):
            if not curr or curr.name in ('body', 'html', 'main'):
                break
            m = re.search(
                r'(\d{1,2})\s+([а-яё]+)\s+(\d{4}).*?(\d{2}:\d{2})',
                curr.get_text(' ', strip=True).lower(),
            )
            if m:
                card = curr
                dt_match = m
                break
            curr = curr.parent

        if not card or not dt_match:
            continue

        day = int(dt_match.group(1))
        month = MONTHS_RU.get(dt_match.group(2), 12)
        year = int(dt_match.group(3))
        starts_at = f'{year:04d}-{month:02d}-{day:02d} {dt_match.group(4)}:00'

        lines = [ln.strip() for ln in card.get_text('\n', strip=True).split('\n') if ln.strip()]
        desc_lines = [
            ln
            for ln in lines
            if ln != title and not re.search(r'\d{4}.*?\d{2}:\d{2}', ln) and not ln.startswith('Подробнее')
        ]
        description = ' '.join(desc_lines) if desc_lines else None

        link_el = card.find('a', href=True)
        full_url = urljoin(AFISHA_URL, link_el['href']) if link_el else AFISHA_URL

        dedup_key = f'{title}|{starts_at}|{VENUE}'
        if dedup_key not in seen_keys:
            seen_keys.add(dedup_key)
            events.append(
                Event(
                    title=title,
                    starts_at=starts_at,
                    venue=VENUE,
                    description=description,
                    url=full_url,
                    ticket_url=AFISHA_URL,
                    tickets='available',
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
