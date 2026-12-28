import hashlib
import json
import logging
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup
from pydantic import BaseModel, Field

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

SOURCE_ID = "SRC-033"
API_AFISHA_URL = "https://" + "tickets.fsv.ru" + "/api/afisha"
PUBLIC_URL = "https://" + "tickets.fsv.ru" + "/?id=1&sid=1"
DEFAULT_VENUE = "Музей Фаберже (наб. реки Фонтанки, 21)"

DATA_DIR = Path(__file__).parent / "data"
SEEN_FILE = DATA_DIR / "seen_ids.json"
OUTPUT_FILE = DATA_DIR / "sample_output.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "ru-RU,ru;q=0.9",
    "Referer": PUBLIC_URL,
}

class FabergeEventItem(BaseModel):
    """Структурированная модель мероприятия из билетной системы ИнфоТех (Музей Фаберже)."""

    external_id: str
    source_id: str = SOURCE_ID
    event_id: str
    title: str
    category: str | None = None
    date_time: str
    venue: str = DEFAULT_VENUE
    description: str | None = None
    url: str = PUBLIC_URL
    tickets_info: str
    tags: list[str] = Field(default_factory=list)

def make_external_id(event_id: str, title: str) -> str:
    """Формирует детерминированный SHA-256 идентификатор события."""
    raw = f"{SOURCE_ID}|{event_id}|{title.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

def load_seen_ids() -> set[str]:
    """Загружает множество уже обработанных идентификаторов из JSON."""
    if SEEN_FILE.exists():
        return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
    return set()

def save_seen_ids(seen_ids: set[str]) -> None:
    """Сохраняет обновлённый список идентификаторов в JSON."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SEEN_FILE.write_text(
        json.dumps(sorted(seen_ids), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

def clean_html_text(raw_html: str | None) -> str | None:
    """Очищает HTML-разметку описания (<br>, <a>, <b>) и нормализует пробелы."""
    if not raw_html or not raw_html.strip():
        return None
    soup = BeautifulSoup(raw_html, "html.parser")
    text = " ".join(soup.get_text(" ").split())
    return text if text else None

def fetch_afisha_json() -> dict[str, Any]:
    """Получает JSON-данные афиши напрямую из API билетной системы ИнфоТех."""
    with httpx.Client(headers=HEADERS, follow_redirects=True, timeout=15.0) as client:
        response = client.get(
            API_AFISHA_URL,
            params={"lang": "ru", "id": "1", "sid": "1"},
        )
        response.raise_for_status()
        data = response.json()
        return data.get("response", data)

def parse_afisha_payload(resp: dict[str, Any]) -> list[FabergeEventItem]:
    """Связывает справочники venues, main_menu, calendar и tags с карточками action."""
    # 1. Справочник площадок (seatroot_id -> название)
    venues_map: dict[str, str] = {}
    for venue_row in resp.get("venues", []):
        v_id = str(venue_row.get("seatroot_id", ""))
        v_name = " ".join(str(venue_row.get("seatroot_ru") or "").split())
        if v_id and v_name:
            venues_map[v_id] = v_name

    # 2. Справочник категорий меню (mainmenu_id -> название)
    menu_map: dict[str, str] = {}
    for menu_row in resp.get("main_menu", []):
        m_id = str(menu_row.get("mainmenu_id", ""))
        m_name = " ".join(str(menu_row.get("mainmenu_ru") or "").split())
        if m_id and m_name:
            menu_map[m_id] = m_name

    # 3. Справочник тегов (event_id -> список названий тегов)
    tag_names: dict[str, str] = {}
    for tag_row in resp.get("list_tags", []):
        t_id = str(tag_row.get("attr_id", ""))
        t_name = " ".join(str(tag_row.get("attrname_ru") or "").split())
        if t_id and t_name:
            tag_names[t_id] = t_name

    event_tags_map: dict[str, list[str]] = {}
    for link_row in resp.get("event_tags", []):
        ev_id = str(link_row.get("event_id", ""))
        t_id = str(link_row.get("attr_id", ""))
        if ev_id and t_id in tag_names:
            event_tags_map.setdefault(ev_id, [])
            if tag_names[t_id] not in event_tags_map[ev_id]:
                event_tags_map[ev_id].append(tag_names[t_id])

    # 4. Расписание сеансов и остатки билетов (event_id -> список слотов)
    calendar_map: dict[str, list[dict[str, Any]]] = {}
    for slot in resp.get("calendar", []):
        ev_id = str(slot.get("event_id", ""))
        if ev_id:
            calendar_map.setdefault(ev_id, []).append(slot)

    # 5. Сборка итоговых карточек из массива action
    items: list[FabergeEventItem] = []
    for action in resp.get("action", []):
        event_id = str(action.get("event_id", ""))
        raw_title = action.get("event_ru") or action.get("event_en") or ""
        title = " ".join(str(raw_title).split())
        if not event_id or not title:
            continue

        seatroot_id = str(action.get("seatroot_id", ""))
        venue = venues_map.get(seatroot_id, DEFAULT_VENUE)

        mainmenu_id = str(action.get("mainmenu_id", ""))
        category = menu_map.get(mainmenu_id)

        description = clean_html_text(action.get("descript_ru"))
        tags = event_tags_map.get(event_id, [])

        slots = calendar_map.get(event_id, [])
        if slots:
            first_slot = slots[0]
            first_day = str(first_slot.get("eventday") or "").strip()
            first_time = str(first_slot.get("eventtime") or "").strip()
            first_dt = f"{first_day} {first_time}".strip()

            if len(slots) > 1:
                last_day = str(slots[-1].get("eventday") or "").strip()
                date_time = (
                    f"{first_day} — {last_day} (ближайший сеанс: {first_dt}, всего сеансов: {len(slots)})"
                    if last_day and last_day != first_day
                    else f"{first_dt} (всего сеансов: {len(slots)})"
                )
            else:
                date_time = first_dt

            total_tickets = sum(
                int(s["ticketcount"])
                for s in slots
                if str(s.get("ticketcount", "")).isdigit()
            )
            tickets_info = (
                f"Доступно билетов на ближайший сеанс: {first_slot.get('ticketcount', 'н/д')} "
                f"(всего на открытые даты: {total_tickets}); покупка на {PUBLIC_URL}"
            )
        else:
            date_time = "Открытые даты уточняются в виджете"
            tickets_info = f"Нет активных слотов в календаре ({PUBLIC_URL})"

        items.append(
            FabergeEventItem(
                external_id=make_external_id(event_id, title),
                event_id=event_id,
                title=title,
                category=category,
                date_time=date_time,
                venue=venue,
                description=description,
                tickets_info=tickets_info,
                tags=tags,
            )
        )

    return items

def run() -> None:
    """Запускает сбор мероприятий из API Музея Фаберже и сохраняет результат."""
    seen_ids = load_seen_ids()
    try:
        logger.info("[%s] Запрос JSON API афиши: %s", SOURCE_ID, API_AFISHA_URL)
        resp = fetch_afisha_json()
    except httpx.HTTPError as exc:
        logger.error("[%s] Ошибка запроса к %s: %s", SOURCE_ID, API_AFISHA_URL, exc)
        return

    all_items = parse_afisha_payload(resp)
    if not all_items:
        logger.warning("[%s] Массив action пуст или изменилась структура ответа.", SOURCE_ID)
        return

    new_events: list[FabergeEventItem] = []
    for item in all_items:
        if item.external_id in seen_ids:
            logger.info("[%s] Пропуск известного мероприятия: %s", SOURCE_ID, item.title)
            continue
        seen_ids.add(item.external_id)
        new_events.append(item)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(
        json.dumps([e.model_dump() for e in new_events], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    save_seen_ids(seen_ids)
    logger.info(
        "[%s] Готово. Извлечено мероприятий: %d, новых сохранено: %d. Файл: %s",
        SOURCE_ID,
        len(all_items),
        len(new_events),
        OUTPUT_FILE,
    )

if __name__ == "__main__":
    run()
