"""
Эксперимент: парсер концертной афиши БКЗ «Октябрьский» (источник SRC-017).

Парсит HTML-афишу https://bkz.ru (и раздел /afisha/), извлекает концерты,
дату/время, диапазон цен и статус билетов, проверяет дубликаты и сохраняет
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
SOURCE_ID = 'bkz_17'
BASE_URL = 'https://bkz.ru'
AFISHA_URL = 'https://bkz.ru'
VENUE_NAME = 'БКЗ «Октябрьский»'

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
    headers = {
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
            'AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        )
    }
    # На главной странице bkz.ru в слайдере section1 сразу отрендерена полная афиша на несколько месяцев
    try:
        resp = httpx.get(BASE_URL, headers=headers, timeout=20.0, follow_redirects=True)
        resp.raise_for_status()
    except httpx.HTTPError as exc:
        print(f'[ERROR] Не удалось загрузить {BASE_URL}: {exc}', file=sys.stderr)
        return []

    soup = BeautifulSoup(resp.text, 'lxml')
    collected_at = datetime.now(MSK).isoformat(timespec='seconds')
    events: list[Event] = []
    seen_keys: set[str] = set()

    for card in soup.select('.section1__slider-container-el'):
        title_el = card.select_one('h2')
        if not title_el:
            continue
        title = title_el.get_text(' ', strip=True)
        if not title:
            continue

        link_el = card.select_one("a[href*='/afisha/']")
        href = str(link_el.get('href') or '').strip() if link_el else '/afisha/'
        full_url = urljoin(BASE_URL, href)

        card_text = card.get_text(' ', strip=True)

        # Дата из атрибута data-date="16-12-2026" + время из текста "в 19:00"
        raw_date = str(card.get('data-date') or '').strip()
        time_match = re.search(r'в\s+(\d{2}:\d{2})', card_text)
        time_str = time_match.group(1) if time_match else '19:00'

        date_parts = raw_date.split('-')
        if len(date_parts) == 3:
            day, month, year = int(date_parts[0]), int(date_parts[1]), int(date_parts[2])
            starts_at = f'{year:04d}-{month:02d}-{day:02d} {time_str}:00'
        else:
            dt_match = re.search(r'(\d{1,2})\s+([а-яё]+)\s+в\s+(\d{2}:\d{2})', card_text.lower())
            if not dt_match:
                continue
            day = int(dt_match.group(1))
            month = MONTHS_RU.get(dt_match.group(2), 1)
            year = 2027 if month < 11 else 2026
            starts_at = f'{year:04d}-{month:02d}-{day:02d} {dt_match.group(3)}:00'

        # Собираем метаданные (цена, длительность, возраст) в description
        meta_parts: list[str] = []
        price_match = re.search(r'\d+\s*-\s*\d+\s*руб\.', card_text)
        if price_match:
            meta_parts.append(f'Билеты: {price_match.group(0)}')
        age_el = card.select_one('.age')
        if age_el and age_el.get_text(strip=True):
            meta_parts.append(age_el.get_text(strip=True))
        description = ' | '.join(meta_parts) if meta_parts else None

        buy_btn = card.select_one('.button-bye, [data-performance_id]')
        if buy_btn and 'купить' in buy_btn.get_text(strip=True).lower():
            tickets = 'available'
            ticket_url = full_url
        elif re.search(r'пригласительн|проданы|нет билетов', card_text, re.I):
            tickets = 'sold_out'
            ticket_url = None
        else:
            tickets = 'unknown'
            ticket_url = None

        dedup_key = f'{title}|{starts_at}|{VENUE_NAME}'
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        events.append(
            Event(
                title=title,
                starts_at=starts_at,
                venue=VENUE_NAME,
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
