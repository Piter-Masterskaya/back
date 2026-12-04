import asyncio
import json

import aiohttp

BASE_URL = 'https://spb.ticketland.ru/schedule/'
SHOW_URL = 'https://spb.ticketland.ru/api/show/'
PLACE_ID = 2714535
SLEEP_TIME = 0.3
OUT_FILE = 'afisha_14.json'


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

    async def fetch_ticketland_dates(self, event_url: str) -> list:
        async with self.session.get(
            SHOW_URL, params={'url': event_url}, timeout=20
        ) as response:
            response.raise_for_status()
            show = await response.json()
            return sorted(
                (
                    {
                        'date': perf['startDate'],
                        'soldOut': perf.get('isSoldOut', False),
                        # Mb we can save only not sold out events???
                        'description': show.get('description'),
                        'ticketsLeft': perf.get('ticketsLeft'),
                        'minPrice': perf.get('minPrice'),
                        'maxPrice': perf.get('maxPrice'),
                    }
                    for perf in show.get('performances') or []
                ),
                key=lambda p: p['date'],
            )

    async def serialize(self, event: dict) -> dict:
        select_keys = ['name', 'url', 'ticketsLeft', 'viewersNow', 'minPrice', 'minAge']
        result = {key: event[key] for key in select_keys}
        result['building'] = event['building']['name']
        result['tickets_data'] = await self.fetch_ticketland_dates(event['url'])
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
        events = sorted(place_events.items())
    with open(OUT_FILE, 'w') as f:
        json.dump(events, f, indent=4, ensure_ascii=False)


asyncio.run(main())
