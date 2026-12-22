"""
Эксперимент: парсер Telegram-канала Michèle (источник SRC-055).

Запуск:
    python parser.py
"""

import hashlib
import json
import re
import sqlite3
import sys
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

MSK = timezone(timedelta(hours=3))
SOURCE_ID = 'michele_muse_55'
AFISHA_URL = 'https://t.me/s/michele_muse'
VENUE = 'Michèle | ресторан, пиано-бар и кинотеатр (СПб)'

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

# Ключевые слова для отделения публикаций с афишей от общих ресторанных постов
EVENT_MARKERS = (
    'показ',
    'кино',
    'cinéma',
    'cinema',
    'пиано',
    'piano',
    'концерт',
    'джаз',
    'вечер',
    'афиша',
    'выступлени',
    'лекц',
    'вход',
    'билет',
)


@dataclass
class Event:
    """Нормализованная модель культурного мероприятия."""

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
        """Формирует детерминированный 16-символьный идентификатор события для дедупликации."""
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


def extract_event_datetime(text: str, post_dt: datetime) -> str | None:
    """Извлекает дату и время мероприятия (поддерживает форматы ЧЧ:ММ и ЧЧ.ММ)."""
    lower = text.lower()
    time_m = re.search(r'\b(?:в\s+)?([01]?\d|2[0-3])[:.]([0-5]\d)\b', lower)
    hour, minute = (int(time_m.group(1)), int(time_m.group(2))) if time_m else (19, 0)

    # Поиск даты со словесным названием месяца ("17 декабря")
    m_ru = re.search(r'\b(\d{1,2})\s+([а-яё]+)\b', lower)
    if m_ru and m_ru.group(2) in MONTHS_RU:
        day = int(m_ru.group(1))
        month = MONTHS_RU[m_ru.group(2)]
        year = post_dt.year + 1 if (post_dt.month >= 11 and month <= 2) else post_dt.year
        return f'{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}:00'

    # Поиск числовой даты ("17.12")
    m_num = re.search(r'\b(\d{1,2})\.(\d{2})\b', lower)
    if m_num and 1 <= int(m_num.group(1)) <= 31 and 1 <= int(m_num.group(2)) <= 12:
        day, month = int(m_num.group(1)), int(m_num.group(2))
        year = post_dt.year + 1 if (post_dt.month >= 11 and month <= 2) else post_dt.year
        return f'{year:04d}-{month:02d}-{day:02d} {hour:02d}:{minute:02d}:00'

    return None


def parse_afisha() -> list[Event]:
    """Загружает публичную веб-ленту канала и возвращает список отфильтрованных событий."""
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

    for msg in soup.select('.tgme_widget_message'):
        text_el = msg.select_one('.tgme_widget_message_text')
        if not text_el:
            continue

        raw_text = re.sub(r'\n+', ' ', text_el.get_text('\n', strip=True)).strip()
        raw_text = re.sub(r'\s{2,}', ' ', raw_text)
        lower_text = raw_text.lower()

        # Отбрасываем посты, не относящиеся к мероприятиям (например, обзоры меню)
        if not any(marker in lower_text for marker in EVENT_MARKERS):
            continue

        # Извлекаем время публикации поста для корректного определения года события
        time_tag = msg.select_one('time[datetime]')
        post_dt = datetime.fromisoformat(time_tag['datetime']).astimezone(MSK) if time_tag else datetime.now(MSK)

        starts_at = extract_event_datetime(raw_text, post_dt)
        if not starts_at:
            continue

        # Используем первое предложение поста (не более 140 символов) в качестве заголовка
        first_sentence = re.split(r'(?<=[.!?])\s+', raw_text, maxsplit=1)[0]
        title = first_sentence[:140].strip()

        # Прямая ссылка на конкретную публикацию в Telegram
        date_link = msg.select_one('a.tgme_widget_message_date[href]')
        post_url = date_link['href'] if date_link else AFISHA_URL

        # Поиск внешней ссылки на страницу фильма или покупку билетов на сайте площадки
        ticket_url = None
        for a in text_el.find_all('a', href=True):
            if 'michele.ru' in a['href'] or 'ticket' in a['href'] or 'afisha' in a['href']:
                ticket_url = a['href']
                break

        tickets = 'available' if (ticket_url or 'билет' in lower_text or 'брон' in lower_text) else 'unknown'

        dedup_key = f'{title}|{starts_at}|{VENUE}'
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        events.append(
            Event(
                title=title,
                starts_at=starts_at,
                venue=VENUE,
                description=raw_text,
                url=post_url,
                ticket_url=ticket_url,
                tickets=tickets,
                source=SOURCE_ID,
                collected_at=collected_at,
            )
        )

    return events


def main() -> None:
    """Точка входа: собирает события, обновляет состояние SQLite и сохраняет JSON-пример."""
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
