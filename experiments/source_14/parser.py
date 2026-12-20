import asyncio
import json
import logging
import re
from datetime import datetime
from pathlib import Path

import aiohttp
from bs4 import BeautifulSoup

log = logging.getLogger(__name__)

BASE_URL = 'https://spb.ticketland.ru/schedule/'
SHOW_URL = 'https://spb.ticketland.ru/api/show/'
PLACE_ID = 2714535
SLEEP_TIME = 0.3
OUT_FILE = Path(__file__).parent / 'data' / 'example_output.json'

class IncorrectNumberOfPerformances(Exception):
    """Raised when there are no performance data for Event"""


def nearest_show(event: dict):
    events = event.get('performances')
    if not events:
        return datetime.max
    return datetime.fromisoformat(events[0]['date'].replace(' ', 'T'))


class Source14Client:
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()

    async def __aenter__(self) -> 'Source14Client':
        self.session = aiohttp.ClientSession()
        return self

    async def get_page_async(self, page: int) -> dict:
        params = {'page': page, 'building': PLACE_ID}
        async with self.session.get(BASE_URL, params=params, timeout=20) as response:
            response.raise_for_status()
            text = await response.text()
            start = text.index('{', text.index('window.__INITIAL_STATE__'))
            return json.JSONDecoder().raw_decode(text, start)[0]

    def html_tags_cleaned_description(self, desc):
        if desc:
            text = BeautifulSoup(desc, 'lxml').get_text(separator=' ', strip=True)
            desc = re.sub(r'\s+', ' ', text).strip() or None
        return desc

    async def fetch_ticketland_data(self, event_url: str) -> dict:
        async with self.session.get(
                SHOW_URL, params={'url': event_url}, timeout=20
        ) as response:
            response.raise_for_status()
            show = await response.json()
            performances = []

            if 'performances' not in show:
                raise IncorrectNumberOfPerformances('В информации о событии '
                                                    'отсутствуют даты показов')
            for perf in show.get('performances'):
                min_price = p if (p := perf.get('minPrice')) else 0
                max_price = p if (p := perf.get('maxPrice')) else None
                closest_date_data = perf.get('startDate')

                if not closest_date_data or not isinstance(closest_date_data, str):
                    log.warning('incorrect date format')
                    continue
                try:
                    closest_date = datetime.fromisoformat(closest_date_data.replace(' ', 'T'))
                except ValueError:
                    log.warning(f'default date {closest_date_data}')
                    continue
                if closest_date < datetime.now():
                    log.warning(f'not valid date {closest_date}')
                    continue
                if max_price is not None and max_price < min_price:
                    log.warning(f'not valid price {max_price, min_price}')
                    continue

                data = {
                    'date': closest_date.isoformat(sep=' '),
                    'soldOut': perf.get('isSoldOut', False),
                    'ticketsLeft': perf.get('ticketsLeft', 0),
                    'minPrice': min_price,
                    'maxPrice': max_price,
                }
                performances.append(data)


            return {
                'description': self.html_tags_cleaned_description(
                    show.get('description')
                ),
                'performances': sorted(performances,
                                       key=lambda p: p['date'],
                                       )
            }

    async def serialize(self, event: dict) -> dict:
        select_keys = ['id', 'name', 'url', 'ticketsLeft',
                       'viewersNow', 'minPrice', 'minAge']
        result = {key: event[key] for key in select_keys}
        result['building'] = event['building']['name']
        result['description'], result['performances'] = None, None

        try:
            ticket_land_data = await self.fetch_ticketland_data(event['url'])
            result['description'] = ticket_land_data.get('description')
            result['performances'] = ticket_land_data.get('performances')
        except IncorrectNumberOfPerformances as exc:
            log.warning(str(exc))
        return result


async def main():
    async with Source14Client() as client:
        start_page = await client.get_page_async(1)
        start_page_data = start_page['search']['pagination']
        pages_cnt = start_page_data['totalPages']
        place_events = {}
        for page in range(1, pages_cnt + 1):
            print(f'page {page} of {pages_cnt}')
            search_res = (
                start_page if page == 1 else await client.get_page_async(page)
            )['search']
            for event in search_res['cards']:
                place_events[event['id']] = await client.serialize(event)
                await asyncio.sleep(SLEEP_TIME)

        events = sorted(place_events.values(),
                        key=lambda e: (nearest_show(e), e['name']))
    with open(OUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(events, f, indent=4, ensure_ascii=False)


if __name__ == '__main__':
    asyncio.run(main())
