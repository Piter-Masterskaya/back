"""
Эксперимент: парсер мероприятий Союза архитекторов СПб (источник SRC-057).

Скачивает главную страницу https://arcunionspb.ru, фильтрует публичные анонсы
(выставки, конкурсы, презентации, праздники), проверяет дубликаты и сохраняет
результат в data/sample_output.json.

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
SOURCE_ID = 'arcunion_spb_57'
AFISHA_URL = 'https://arcunionspb.ru'
VENUE = 'Дом архитектора / Союз архитекторов СПб (СПб, Большая Морская ул., 52)'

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
    headers = {'User-Agent': 'Mozilla/5.0 (compatible; PiterMasterskayaBot/0.1)'}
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

    event_markers = ('конкурс', 'презентация', 'ёлки', 'выставка', 'лекция', 'фестиваль')

    for link in soup.find_all('a', href=True):
        raw_text = link.get_text(' ', strip=True)
        if len(raw_text) < 20 or not any(m in raw_text.lower() for m in event_markers):
            continue

        pub_m = re.search(r'(\d{2})/(\d{2})/(\d{4})', raw_text)
        # Очищаем текст от ведущих хэштегов (#Конкурсы) и даты публикации (25/11/2026)
        clean_text = re.sub(r'^(?:#[А-Яа-яЁёA-Za-z0-9_-]*\s*)+', '', raw_text).strip()
        clean_text = re.sub(r'^\d{2}/\d{2}/\d{4}\s*', '', clean_text).strip()
        # Отсекаем блок "Смотрите также", если он попал в текст
        clean_text = re.split(r'смотрите также', clean_text, flags=re.I)[0].strip()

        if not clean_text:
            continue

        heading = link.find(['h1', 'h2', 'h3', 'h4'])
        title = heading.get_text(' ', strip=True) if heading else clean_text
        title = re.sub(r'^(?:#[А-Яа-яЁёA-Za-z0-9_-]*\s*)+', '', title).strip()
        title = re.sub(r'^\d{2}/\d{2}/\d{4}\s*', '', title).strip()

        lower_text = clean_text.lower()
        ev_date_m = re.search(r'(\d{1,2})\s+([а-яё]+)', lower_text)
        time_m = re.search(r'в\s+(\d{2}:\d{2})', lower_text)
        time_str = time_m.group(1) if time_m else '00:00'

        if ev_date_m and ev_date_m.group(2) in MONTHS_RU:
            day = int(ev_date_m.group(1))
            month = MONTHS_RU[ev_date_m.group(2)]
            year = int(pub_m.group(3)) if pub_m else 2026
            starts_at = f'{year:04d}-{month:02d}-{day:02d} {time_str}:00'
        elif pub_m:
            starts_at = f'{int(pub_m.group(3)):04d}-{int(pub_m.group(2)):02d}-' f'{int(pub_m.group(1)):02d} 00:00:00'
        else:
            continue

        # Если кроме заголовка в карточке на главной нет отдельного анонса — ставим None
        rest = clean_text.replace(title, '', 1).strip(' :-—')
        description = rest if rest else None

        full_url = urljoin(AFISHA_URL, link['href'])
        dedup_key = f'{title}|{starts_at}|{VENUE}'
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        events.append(
            Event(
                title=title,
                starts_at=starts_at,
                venue=VENUE,
                description=description,
                url=full_url,
                ticket_url=None,
                tickets='unknown',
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
