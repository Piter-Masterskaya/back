"""
Эксперимент: парсер афиши Музея-фотосалона Карла Буллы на Jazzmap (источник SRC-036).

Скачивает страницу площадки https://jazzmap.ru,
извлекает анонсы концертов, проверяет дубликаты и сохраняет результат в data/sample_output.json.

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
SOURCE_ID = 'jazzmap_bulla_36'
AFISHA_URL = 'https://www.jazzmap.ru/place/muzei-fotosalon-karla-bully.php'
VENUE = 'Музей-фотосалон Карла Буллы (СПб, Невский просп., 54, этаж 4)'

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

    soup = BeautifulSoup(resp.content, 'lxml')
    collected_at = datetime.now(MSK).isoformat(timespec='seconds')
    events: list[Event] = []
    seen_keys: set[str] = set()

    current_day: int | None = None
    current_month: int | None = None

    for el in soup.find_all(['h2', 'h3', 'h4']):
        txt = el.get_text(' ', strip=True)
        if 'Новое на сайте' in txt:
            break

        # Проверяем, является ли заголовок датой (например: "26 декабря, суббота")
        m = re.match(r'^(\d{1,2})\s+([а-яё]+)(?:,|$|\s)', txt.lower())
        if m and m.group(2) in MONTHS_RU:
            current_day = int(m.group(1))
            current_month = MONTHS_RU[m.group(2)]
            continue

        # Если дата уже встретилась, берем карточки событий (h4)
        if el.name == 'h4' and current_day and current_month:
            title = txt
            if not title or title in ('События', 'Исполнители', 'Площадки'):
                continue

            card = el.find_parent(['div', 'li', 'article', 'tr']) or el.parent
            card_text = card.get_text(' ', strip=True) if card else ''

            time_m = re.search(r'\b(\d{2}:\d{2})\b', card_text)
            time_str = time_m.group(1) if time_m else '19:00'
            year = 2027 if current_month in (1, 2, 3) else 2026
            starts_at = f'{year:04d}-{current_month:02d}-{current_day:02d} {time_str}:00'

            buy_el = card.find('a', string=re.compile(r'купить', re.I)) if card else None
            if buy_el:
                tickets = 'available'
                ticket_url = urljoin(AFISHA_URL, buy_el.get('href', ''))
            elif re.search(r'проданы|нет билетов', card_text, re.I):
                tickets = 'sold_out'
                ticket_url = None
            elif re.search(r'купить билеты', card_text, re.I):
                tickets = 'available'
                ticket_url = None
            else:
                tickets = 'unknown'
                ticket_url = None

            link_el = card.find('a', href=True) if card else None
            full_url = urljoin(AFISHA_URL, link_el['href']) if link_el else AFISHA_URL

            dedup_key = f'{title}|{starts_at}|{VENUE}'
            if dedup_key not in seen_keys:
                seen_keys.add(dedup_key)
                events.append(
                    Event(
                        title=title,
                        starts_at=starts_at,
                        venue=VENUE,
                        description=None,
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
