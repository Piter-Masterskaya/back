import asyncio
import json
import re
from pathlib import Path
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup
from bs4.element import Tag

BASE_URL = 'https://mikhailovsky.ru'
AFISHA_URL = f'{BASE_URL}/afisha/performances/2026/12/'
MAX_CONCURRENT_REQUESTS = 5


def get_listing_date_info(url: str) -> tuple[int | None, int | None]:
    match = re.search(r'/performances/(\d{4})/(\d{1,2})/', url)

    if not match:
        return None, None

    year = int(match.group(1))
    month = int(match.group(2))
    return year, month


def parse_card(
    card: Tag,
    year: int | None = None,
    month_number: int | None = None,
) -> dict:

    like_button = card.select_one('button.card__like')
    event_id = like_button.get('data-id') if like_button else None
    title_link = card.select_one('.card__title-wrap h2 a')
    title = title_link.get_text(' ', strip=True) if title_link else None
    source_url = None
    if title_link:
        href = title_link.get('href')
        if href:
            source_url = urljoin(BASE_URL, str(href))

    day_element = card.select_one('.card__day')
    day = day_element.get_text(strip=True) if day_element else None
    time_spans = card.select('.card__time span')
    month = time_spans[0].get_text(' ', strip=True) if time_spans else None
    time_text = (
        time_spans[1].get_text(' ', strip=True)
        if len(time_spans) > 1
        else None
    )

    time_match = (
        re.match(r'(\d{1,2}:\d{2})(?:\s+(.+))?', time_text)
        if time_text
        else None
    )

    show_time = time_match.group(1) if time_match else None
    weekday = time_match.group(2) if time_match else None
    ticket_link = card.select_one('a.button.fill')
    ticket_url = None
    if ticket_link:
        href = ticket_link.get('href')
        if href:
            ticket_url = urljoin(BASE_URL, str(href))

    description_list = card.select_one('.card__column ul.card__list')
    description_items = (
        description_list.select('.card__item')
        if description_list
        else []
    )

    cast_lists = card.select('.card__column ul.card__list')
    cast = []

    if len(cast_lists) > 1:
        cast = [
            re.sub(
                r'\s+',
                ' ',
                item.get_text(' ', strip=True),
            ).strip()
            for item in cast_lists[1].select('.card__item')
            if item.get_text(' ', strip=True)
        ]

    description = [
        re.sub(
            r'\s+',
            ' ',
            item.get_text(' ', strip=True),
        ).strip()
        for item in description_items
        if item.get_text(' ', strip=True)
    ]

    full_date = None

    if year and month_number and day:
        full_date = f'{year:04d}-{month_number:02d}-{int(day):02d}'

    return {
        'id': event_id,
        'title': title,
        'date': {
            'day': day,
            'month': month,
            'year': year,
            'full_date': full_date,
        },
        'time': show_time,
        'weekday': weekday,
        'venue': None,
        'description': description,
        'cast': cast,
        'source_url': source_url,
        'ticket_url': ticket_url,
    }


def parse_ticket_data(html: str) -> dict:
    pattern = r"window\.arPlace\s*=\s*JSON\.parse\('(.+?)'\);"
    match = re.search(pattern, html, re.DOTALL)

    if not match:
        return {
            'status': 'unknown',
            'total_seats': None,
            'available_seats': None,
            'occupied_seats': None,
            'prices': [],
        }

    try:
        places = json.loads(match.group(1))
    except json.JSONDecodeError:
        return {
            'status': 'unknown',
            'total_seats': None,
            'available_seats': None,
            'occupied_seats': None,
            'prices': [],
        }

    available = 0
    occupied = 0
    unknown = 0
    prices = set()

    for place in places.values():
        is_busy = place.get('IS_BUSY')

        if is_busy is False:
            available += 1
        elif is_busy is True:
            occupied += 1
        else:
            unknown += 1

        price = place.get('PRICE')

        if price is not None:
            prices.add(price)

    if unknown:
        status = 'partial'
    elif available:
        status = 'available'
    else:
        status = 'sold_out'

    return {
        'status': status,
        'total_seats': len(places),
        'available_seats': available,
        'occupied_seats': occupied,
        'prices': sorted(prices),
    }


async def get_ticket_data(
    client: httpx.AsyncClient,
    url: str,
) -> dict:
    try:
        response = await client.get(url)
        response.raise_for_status()

    except httpx.HTTPError as error:
        return {
            'status': 'unknown',
            'total_seats': None,
            'available_seats': None,
            'occupied_seats': None,
            'prices': [],
            'error': str(error),
        }

    return parse_ticket_data(response.text)


def parse_detail(html: str) -> dict:
    soup = BeautifulSoup(html, 'lxml')
    venue_element = soup.select_one('.footer__item--wide a.footer__text--link')
    venue = None
    if venue_element:
        venue = re.sub(r'\s+', ' ', venue_element.get_text(' ', strip=True))

    return {'venue': venue}


async def get_detail_data(
    client: httpx.AsyncClient,
    url: str,
) -> dict:
    try:
        response = await client.get(url)
        response.raise_for_status()

    except httpx.HTTPError as error:
        print(f'Не удалось загрузить {url}: {error}')
        return {'venue': None}

    return parse_detail(response.text)


async def load_event_details(
    client: httpx.AsyncClient,
    event: dict,
    semaphore: asyncio.Semaphore,
) -> dict:
    if event['source_url']:
        async with semaphore:
            detail_data = await get_detail_data(
                client,
                event['source_url'],
            )
        event.update(detail_data)

    return event


async def parse_listing(
    html: str,
    client: httpx.AsyncClient,
    listing_url: str = AFISHA_URL,
) -> list[dict]:
    soup = BeautifulSoup(html, 'lxml')
    year, month_number = get_listing_date_info(listing_url)
    cards = soup.select('div.card.js-card')

    events = []
    seen_ids = set()

    for card in cards:
        event = parse_card(card, year, month_number)
        event_id = event['id']

        if event_id and event_id in seen_ids:
            continue

        if event_id:
            seen_ids.add(event_id)

        events.append(event)
    semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
    tasks = [
        load_event_details(client, event, semaphore)
        for event in events
    ]

    return await asyncio.gather(*tasks)


async def main() -> None:
    headers = {'User-Agent': 'Mozilla/5.0'}

    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=True,
        headers=headers,
    ) as client:

        listing_path = (
            Path(__file__).parent
            / 'data'
            / 'fixtures'
            / 'afisha.html'
        )

        if listing_path.exists():
            html = listing_path.read_text(encoding='utf-8')
        else:
            response = await client.get(AFISHA_URL)
            response.raise_for_status()
            html = response.text

        events = await parse_listing(html, client)

        print(f'Найдено событий: {len(events)}')

        for event in events[:3]:
            print(event)

        if events and events[0]['ticket_url']:
            first_event = events[0]

            print('\nПроверка загрузки билетов:')
            print(first_event['title'])

            ticket_data = await get_ticket_data(
                client,
                first_event['ticket_url'],
            )

            print(ticket_data)


if __name__ == '__main__':
    asyncio.run(main())
