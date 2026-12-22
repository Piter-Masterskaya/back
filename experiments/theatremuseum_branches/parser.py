import hashlib
import json
import logging
import random
import re
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel, Field

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

BASE_URL = "https://theatremuseum.ru"
AFISHA_URL = f"{BASE_URL}/event"

DATA_DIR = Path(__file__).parent / "data"
SEEN_FILE = DATA_DIR / "seen_ids.json"
OUTPUT_FILE = DATA_DIR / "sample_output.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ru-RU,ru;q=0.9",
}


@dataclass(frozen=True)
class BranchConfig:
    """Конфигурация филиала Театрального музея."""

    source_id: str
    filter_id: int
    default_venue: str

BRANCHES: tuple[BranchConfig, ...] = (
    BranchConfig(
        source_id="SRC-028",
        filter_id=2,
        default_venue="Шереметевский дворец — Музей музыки",
    ),
    BranchConfig(
        source_id="SRC-029",
        filter_id=4,
        default_venue="Музей-квартира Н. А. Римского-Корсакова",
    ),
    BranchConfig(
        source_id="SRC-030",
        filter_id=5,
        default_venue="Музей-квартира актеров Самойловых",
    ),
    BranchConfig(
        source_id="SRC-031",
        filter_id=3,
        default_venue="Дом-музей Ф. И. Шаляпина",
    ),
    BranchConfig(
        source_id="SRC-032",
        filter_id=6,
        default_venue="Театр в Театральном музее",
    ),
)

KNOWN_VENUES = (
    "Театральный музей",
    "Шереметевский дворец — Музей музыки",
    "Музей-квартира Н. А. Римского-Корсакова",
    "Музей-квартира актеров Самойловых",
    "Дом-музей Ф. И. Шаляпина",
    "Театр в Театральном музее",
)


class EventItem(BaseModel):
    """Структурированная модель мероприятия."""

    external_id: str
    source_id: str
    filter_id: int
    title: str
    date_time: str
    venue: str
    description: str | None = None
    url: str
    tickets_info: str
    tags: list[str] = Field(default_factory=list)


def make_external_id(source_id: str, url: str, date_time: str) -> str:
    """Формирует стабильный SHA-256 идентификатор события."""
    raw = f"{source_id}|{url.strip()}|{date_time.strip()}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def load_seen_ids() -> set[str]:
    """Загружает ранее сохранённые идентификаторы мероприятий из JSON."""
    if SEEN_FILE.exists():
        return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
    return set()


def save_seen_ids(seen_ids: set[str]) -> None:
    """Сохраняет обновлённый список идентификаторов мероприятий в JSON."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SEEN_FILE.write_text(
        json.dumps(sorted(seen_ids), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def build_dynamic_date_range(days_ahead: int = 90) -> str:
    """Формирует актуальный диапазон дат от текущей даты без хардкода."""
    start = date.today()
    end = start + timedelta(days=days_ahead)
    return f"{start.strftime('%d.%m.%Y')} - {end.strftime('%d.%m.%Y')}"


def fetch_page(
    client: httpx.Client,
    url: str,
    params: dict[str, str | int],
) -> str:
    """Загружает HTML-страницу по указанному URL с GET-параметрами."""
    response = client.get(url, params=params, timeout=15.0)
    response.raise_for_status()
    return response.text


def parse_event_cards(html: str, branch: BranchConfig) -> tuple[list[EventItem], int]:
    """Парсит карточки мероприятий со страницы афиши и возвращает список и макс. страницу."""
    soup = BeautifulSoup(html, "lxml")
    items: list[EventItem] = []

    event_links = soup.select("a[href*='/event/']")
    visited_urls: set[str] = set()

    for link in event_links:
        raw_href = link.get("href")
        if not isinstance(raw_href, str) or raw_href.rstrip("/") == "/event":
            continue

        full_url = urljoin(BASE_URL, raw_href)
        if full_url in visited_urls:
            continue

        card = link.find_parent(["div", "article", "li"])
        if not isinstance(card, Tag):
            continue

        text_lines = [
            line.strip() for line in card.get_text("\n").splitlines() if line.strip()
        ]
        if len(text_lines) < 3:
            continue

        visited_urls.add(full_url)

        date_match = "Дата не указана"
        for line in text_lines:
            if re.search(r"\d{2}\.\d{2}\.\d{4}", line):
                date_match = line
                break

        tags: list[str] = []
        for line in text_lines:
            if "#" not in line:
                continue
            for raw_tag in line.split("#")[1:]:
                cleaned_tag = raw_tag.strip()
                if cleaned_tag:
                    tags.append(f"#{cleaned_tag}")

        title_el = card.find(["h2", "h3", "h4"])
        title_source = title_el if isinstance(title_el, Tag) else link
        title = " ".join(title_source.get_text(strip=True).split())
        if not title or title.lower() == "подробнее":
            title = text_lines[0]

        venue = branch.default_venue
        for line in text_lines:
            if len(line) >= 70:
                continue
            if any(known.lower() in line.lower() for known in KNOWN_VENUES):
                venue = line
                break

        desc_candidates = [
            line
            for line in text_lines
            if line not in {title, date_match, venue, "подробнее"} and "#" not in line
        ]
        description = max(desc_candidates, key=len) if desc_candidates else None

        has_pushkin = any("пушкинская карта" in t.lower() for t in tags)
        has_buy_btn = bool(card.find(string=re.compile(r"купить\s+билет", re.I)))
        if has_pushkin and has_buy_btn:
            tickets_info = "Онлайн-покупка доступна, действует Пушкинская карта"
        elif has_pushkin:
            tickets_info = "Доступно по Пушкинской карте (детали на странице события)"
        elif has_buy_btn:
            tickets_info = "Онлайн-покупка билетов доступна"
        else:
            tickets_info = "Уточняется на детальной странице события"

        items.append(
            EventItem(
                external_id=make_external_id(branch.source_id, full_url, date_match),
                source_id=branch.source_id,
                filter_id=branch.filter_id,
                title=title,
                date_time=date_match,
                venue=venue,
                description=description,
                url=full_url,
                tickets_info=tickets_info,
                tags=tags,
            )
        )

    page_numbers = [
        int(a.get_text(strip=True))
        for a in soup.select("a[href*='page='], a[href*='list='], .pagination a")
        if a.get_text(strip=True).isdigit()
    ]
    max_page = max(page_numbers) if page_numbers else 1

    return items, max_page


def enrich_event_details(client: httpx.Client, item: EventItem) -> EventItem:
    """Добирает стоимость и ссылку на билетный виджет со страницы события."""
    try:
        html = fetch_page(client, item.url, {})
        soup = BeautifulSoup(html, "lxml")
        page_text = " ".join(soup.get_text(" ").split())

        ticket_href: str | None = None
        for anchor in soup.find_all("a", href=True):
            if not isinstance(anchor, Tag):
                continue
            if re.search(r"купить\s+билет", anchor.get_text(" ", strip=True), re.I):
                raw_href = anchor.get("href")
                if isinstance(raw_href, str):
                    ticket_href = raw_href
                    break

        price_match = re.search(r"(\d{2,5}\s*(?:₽|руб\.?))", page_text, re.I)

        details: list[str] = []
        if price_match:
            details.append(f"Стоимость: {price_match.group(1)}")
        if ticket_href is not None:
            details.append(f"Билеты: {urljoin(BASE_URL, ticket_href)}")
        if "билетов нет" in page_text.lower() or "продажа закрыта" in page_text.lower():
            details.append("Билетов нет")

        if details:
            item.tickets_info = "; ".join(details)
    except httpx.HTTPError as exc:
        logger.warning("Не удалось загрузить детальную страницу %s: %s", item.url, exc)
    return item


def collect_branch_events(
    client: httpx.Client,
    branch: BranchConfig,
    date_range: str,
    seen_ids: set[str],
    max_pages_limit: int = 2,
    fetch_details: bool = True,
) -> list[EventItem]:
    """Собирает новые мероприятия для одного филиала с учётом пагинации и дедупликации."""
    collected: list[EventItem] = []
    page = 1

    while page <= max_pages_limit:
        params: dict[str, str | int] = {
            f"museum_find[{branch.filter_id}]": "on",
            "data_find": date_range,
            "page": page,
        }
        logger.info(
            "[%s] Запрос страницы %d (museum_find[%d]=on, data_find=%s)",
            branch.source_id,
            page,
            branch.filter_id,
            date_range,
        )

        try:
            html = fetch_page(client, AFISHA_URL, params)
        except httpx.HTTPError as exc:
            logger.error("[%s] Ошибка загрузки страницы %d: %s", branch.source_id, page, exc)
            break

        parsed_items, max_page = parse_event_cards(html, branch)
        if not parsed_items:
            logger.warning(
                "[%s] На странице %d не найдено мероприятий.",
                branch.source_id,
                page,
            )
            break

        new_on_page = 0
        for item in parsed_items:
            if item.external_id in seen_ids:
                logger.info(
                    "[%s] Пропуск дубля/известного события: %s",
                    branch.source_id,
                    item.title,
                )
                continue

            if fetch_details:
                time.sleep(random.uniform(0.8, 1.5))
                item = enrich_event_details(client, item)

            seen_ids.add(item.external_id)
            collected.append(item)
            new_on_page += 1

        # Если страница вернула только уже виденные карточки (особенность пагинации сайта), останавливаемся
        if new_on_page == 0 or page >= max_page:
            break

        page += 1
        time.sleep(random.uniform(1.0, 2.0))

    return collected


def run(days_ahead: int = 90, max_pages_limit: int = 2, fetch_details: bool = True) -> None:
    """Запускает сбор мероприятий по всем настроенным филиалам и сохраняет результат."""
    date_range = build_dynamic_date_range(days_ahead=days_ahead)
    seen_ids = load_seen_ids()
    all_new_events: list[EventItem] = []

    with httpx.Client(headers=HEADERS, follow_redirects=True) as client:
        for branch in BRANCHES:
            branch_events = collect_branch_events(
                client=client,
                branch=branch,
                date_range=date_range,
                seen_ids=seen_ids,
                max_pages_limit=max_pages_limit,
                fetch_details=fetch_details,
            )
            logger.info(
                "[%s] Собрано новых мероприятий: %d",
                branch.source_id,
                len(branch_events),
            )
            all_new_events.extend(branch_events)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    OUTPUT_FILE.write_text(
        json.dumps([e.model_dump() for e in all_new_events], ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    save_seen_ids(seen_ids)
    logger.info(
        "Готово. Всего новых мероприятий по SRC-028..030: %d. Сохранено в %s",
        len(all_new_events),
        OUTPUT_FILE,
    )


if __name__ == "__main__":
    run()
