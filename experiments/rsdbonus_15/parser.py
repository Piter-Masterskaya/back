import hashlib
import json
import logging
import os
import re
import sys
from pathlib import Path

import httpx
from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel, Field

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger(__name__)

CHANNEL_SLUG = "rsdbonus"
WEB_PREVIEW_URL = f"https://t.me/s/{CHANNEL_SLUG}"
CHANNEL_URL = f"https://t.me/{CHANNEL_SLUG}"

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

# Стоп-слова для отсечения рекламных постов, розыгрышей и общих подборок
STOP_KEYWORDS = (
    "итоги розыгрыша",
    "победители розыгрыша",
    "подборка акций недели",
    "реклама",
    "erid:",
)


class TelegramEventItem(BaseModel):
    external_id: str
    source: str = "rsdbonus_15"
    post_id: str
    title: str
    date_time: str
    venue: str | None = None
    description: str
    url: str
    tickets_info: str
    external_links: list[str] = Field(default_factory=list)


def load_seen_ids() -> set[str]:
    if SEEN_FILE.exists():
        return set(json.loads(SEEN_FILE.read_text(encoding="utf-8")))
    return set()


def save_seen_ids(seen_ids: set[str]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    SEEN_FILE.write_text(
        json.dumps(sorted(seen_ids), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def build_external_id(post_id: str, text: str) -> str:
    """Формирует уникальный ID по номеру поста и хешу текста."""
    text_hash = hashlib.sha256(text.strip().encode("utf-8")).hexdigest()[:8]
    return f"{CHANNEL_SLUG}_{post_id}_{text_hash}"


def extract_date_time(text: str, fallback_date: str) -> str:
    """Извлекает дату и время мероприятия из текста поста (включая формат с '|')."""
    patterns = [
        # Например: 24 декабря | 20:00 или 15 декабря в 19:00
        r"(\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|"
        r"сентября|октября|ноября|декабря)(?:\s*(?:в|\|))?\s*\d{1,2}[:.]\d{2})",
        # Например: 08.12 || 19:00 или 15.12.2026 19:00
        r"(\d{1,2}\.\d{2}(?:\.\d{4})?(?:\s*(?:в|\|+))?\s*\d{1,2}[:.]\d{2})",
        # Только дата: 24 декабря
        r"(\d{1,2}\s+(?:января|февраля|марта|апреля|мая|июня|июля|августа|"
        r"сентября|октября|ноября|декабря))",
    ]
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            cleaned = re.sub(r"\s*\|+\s*", " ", match.group(1))
            return " ".join(cleaned.split())
    return f"Дата публикации: {fallback_date}" if fallback_date else "Дата не распознана"


def extract_venue(lines: list[str], title: str, full_text: str) -> str | None:
    """Ищет площадку после маркера 📍 или по ключевым словам в строках поста."""
    # 1. Приоритет: строка после эмодзи 📍 (или в той же строке)
    for idx, line in enumerate(lines):
        if "📍" in line:
            after_pin = line.split("📍", 1)[1].strip(" •-")
            if after_pin:
                return after_pin
            if idx + 1 < len(lines):
                return lines[idx + 1].strip(" •-")

    # 2. Запасной поиск по ключевым словам (исключая строку заголовка)
    venue_markers = (
        "театр",
        "музей",
        "дворец",
        "филармония",
        "дом культуры",
        "дом учёных",
        "дом ученых",
        "особняк",
        "эрмитаж",
        "планетарий",
        "собор",
        "ул.",
        "пр.",
        "наб.",
        "пл.",
    )
    for line in lines:
        if line == title or line.startswith("#"):
            continue
        lowered = line.lower()
        if any(marker in lowered for marker in venue_markers) and len(line) <= 100:
            return line.lstrip("📍🏛🎭•- ").strip()

    place_match = re.search(r"(?:место|площадка|адрес)\s*:\s*([^\n]+)", full_text, re.I)
    return place_match.group(1).strip() if place_match else None


def extract_tickets_info(text: str, links: list[str]) -> str:
    """Определяет условия получения билетов или размер скидки из поста."""
    lowered = text.lower()
    details: list[str] = []

    if "бесплатн" in lowered or "вход свободный" in lowered:
        details.append("Бесплатно / по регистрации")

    discount_match = re.search(r"(скидк[аиу]\s*(?:до\s*)?\d{1,2}\s*%)", text, re.I)
    if discount_match:
        details.append(discount_match.group(1).capitalize())

    price_match = re.search(r"(?:от\s*)?(\d{2,5}\s*(?:₽|руб\.?))", text, re.I)
    if price_match:
        details.append(f"Цена: {price_match.group(1)}")

    promo_match = re.search(r"промокод[а-я]*\s*[:«\"']?\s*([A-ZА-Я0-9_-]{3,20})", text, re.I)
    if promo_match:
        details.append(f"Промокод: {promo_match.group(1)}")

    if links:
        details.append(f"Ссылка: {links[0]}")

    return "; ".join(details) if details else "Условия уточняются в посте канала"


def parse_message_block(msg_tag: Tag) -> TelegramEventItem | None:
    data_post = msg_tag.get("data-post")
    if not isinstance(data_post, str) or "/" not in data_post:
        return None

    post_id = data_post.split("/")[-1]
    post_url = f"{CHANNEL_URL}/{post_id}"

    text_el = msg_tag.select_one(".tgme_widget_message_text")
    if not isinstance(text_el, Tag):
        return None

    raw_text = text_el.get_text("\n", strip=True)
    if not raw_text:
        return None

    lowered_text = raw_text.lower()
    if any(stop in lowered_text for stop in STOP_KEYWORDS):
        logger.info("Пропуск нерелевантного/рекламного поста %s", post_id)
        return None

    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]

    # Пропускаем строки, состоящие только из хештегов (#ПОПРОМОКОДУ) или одиночных эмодзи
    title_candidates = [
        line.lstrip("🔥🎭🎟✨⚡🌟💫🏰🎷🎼❤🩰🏛📍•- ").rstrip("🔥🎭🎟✨⚡🌟💫🏰🎷🎼❤🩰 ").strip()
        for line in lines
        if not line.startswith("#")
    ]
    title_candidates = [c for c in title_candidates if len(c) > 3]
    title = title_candidates[0] if title_candidates else lines[0]
    if len(title) > 120:
        title = title[:117] + "..."

    external_links: list[str] = []
    for a_tag in text_el.find_all("a", href=True):
        if not isinstance(a_tag, Tag):
            continue
        href = a_tag.get("href")
        if isinstance(href, str) and href.startswith("http") and "t.me/rsdbonus" not in href:
            if href not in external_links:
                external_links.append(href)

    time_tag = msg_tag.select_one("time[datetime]")
    published_at = ""
    if isinstance(time_tag, Tag):
        dt_attr = time_tag.get("datetime")
        if isinstance(dt_attr, str):
            published_at = dt_attr[:10]

    date_time = extract_date_time(raw_text, published_at)
    venue = extract_venue(lines, title, raw_text)
    tickets_info = extract_tickets_info(raw_text, external_links)

    return TelegramEventItem(
        external_id=build_external_id(post_id, raw_text),
        post_id=post_id,
        title=title,
        date_time=date_time,
        venue=venue,
        description=raw_text,
        url=post_url,
        tickets_info=tickets_info,
        external_links=external_links,
    )


def parse_channel_html(html: str) -> tuple[list[TelegramEventItem], bool]:
    """Парсит HTML страницы t.me/s/rsdbonus.

    Возвращает список событий и флаг, доступна ли лента постов в веб-превью.
    """
    soup = BeautifulSoup(html, "lxml")
    message_nodes = [
        node for node in soup.select(".tgme_widget_message") if isinstance(node, Tag)
    ]

    if not message_nodes:
        return [], False

    items: list[TelegramEventItem] = []
    for node in message_nodes:
        parsed = parse_message_block(node)
        if parsed is not None:
            items.append(parsed)

    return items, True


def fetch_web_preview(proxy_url: str | None = None) -> str:
    with httpx.Client(
        headers=HEADERS,
        proxy=proxy_url,
        follow_redirects=True,
        timeout=15.0,
    ) as client:
        response = client.get(WEB_PREVIEW_URL)
        response.raise_for_status()
        return response.text


def get_demo_html() -> str:
    """Резервный HTML-фрагмент для проверки парсера, если веб-превью канала закрыто."""
    return """
    <div class="tgme_widget_message" data-post="rsdbonus/15420">
      <div class="tgme_widget_message_text">
        🎭 Скидка 50% на спектакль «Мастер и Маргарита»
        📍 Театр «Мастерская», Народная ул., 1
        🗓 18 декабря в 19:00
        Специальная акция для подписчиков канала: билеты от 800 ₽ по промокоду CULT50.
        Оформить билеты: <a href="https://rsd-bonus.ru">rsd-bonus.ru</a>
      </div>
      <div class="tgme_widget_message_footer">
        <time datetime="2026-12-06T14:30:00+00:00">14:30</time>
      </div>
    </div>
    """


def run(use_demo_fallback: bool = False) -> None:
    proxy_url = os.getenv("TG_PROXY_URL")
    seen_ids = load_seen_ids()

    try:
        logger.info("Запрос веб-превью канала: %s", WEB_PREVIEW_URL)
        html = fetch_web_preview(proxy_url=proxy_url)
    except httpx.HTTPError as exc:
        logger.error(
            "Сетевая ошибка при обращении к %s (проверьте доступность t.me или задайте TG_PROXY_URL): %s",
            WEB_PREVIEW_URL,
            exc,
        )
        if not use_demo_fallback:
            return
        html = get_demo_html()

    parsed_items, is_feed_accessible = parse_channel_html(html)

    if not is_feed_accessible:
        logger.warning(
            "Веб-лента постов %s недоступна (канал отображает только карточку 'Preview channel'). "
            "Для сбора данных в продакшне требуется MTProto-клиент (Telethon).",
            WEB_PREVIEW_URL,
        )
        if use_demo_fallback:
            logger.info("Запуск разбора на демонстрационном HTML-фрагменте поста (--demo).")
            parsed_items, _ = parse_channel_html(get_demo_html())
        else:
            return

    new_events: list[TelegramEventItem] = []
    for item in parsed_items:
        if item.external_id in seen_ids:
            logger.info("Пропуск уже известного поста: %s (%s)", item.title, item.external_id)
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
        "Готово. Извлечено постов: %d, новых сохранено: %d. Файл: %s",
        len(parsed_items),
        len(new_events),
        OUTPUT_FILE,
    )


if __name__ == "__main__":
    demo_mode = "--demo" in sys.argv
    run(use_demo_fallback=demo_mode)
