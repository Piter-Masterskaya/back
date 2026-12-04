import asyncio
import json
import re
from urllib.parse import urlparse

import aiohttp
from bs4 import BeautifulSoup, Tag

BASE_URL = (
    'https://xn----gtbe0ahc1bsp6b.xn--p1ai/%D1%81%D0%BE%D0%B1%D1%8B%D1'
    '%82%D0%B8%D1%8F/%D0%BA%D0%BE%D0%BD%D1%86%D0%B5%D1%80%D1%82%D1%8B/'
)
SHOW_URL = 'https://spb.ticketland.ru/api/show/'
SLEEP_TIME = 1
OUT_FILE = 'afisha_13.json'


class IncorrectLinkFormatException(Exception):
    """Raised when incorrect link format"""


class Source13Client:
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()

    async def __aenter__(self) -> 'Source13Client':
        self.session = aiohttp.ClientSession()
        return self

    async def fetch_ticketland_dates(self, event_url: str) -> dict:
        cleaned = re.sub(r"/t_\d{8}_\d{4}_p_\d+/?$", "/", event_url)
        if not cleaned.endswith("/"):
            cleaned += "/"
        parsed = urlparse(cleaned)
        path = parsed.path
        async with self.session.get(
            SHOW_URL, params={'url': path}, timeout=20
        ) as response:
            response.raise_for_status()
            show = await response.json()
            return {
                'date': show.get('closestDate'),
                'soldOut': show.get('isSoldOut', False),
                'description': show.get('description'),
                'ticketsLeft': show.get('ticketsLeft'),
                'minPrice': show.get('minPrice'),
                'maxPrice': show.get('maxPrice'),
            }

    async def parse_event(self, event_link: Tag):
        if not isinstance(event_link, Tag):
            raise IncorrectLinkFormatException('Некорректный формат ссылки на событие')
        url = str(event_link['href'])
        async with self.session.get(url, timeout=20) as response:
            response.raise_for_status()
            text = await response.text()

            soupified = BeautifulSoup(text, 'lxml')
            title = soupified.find('meta', property='og:title')
            description = soupified.find('meta', property='og:description')
            if 'Купить билет ' in description['content']:
                description = description['content'].rsplit('Купить билет ')
                description = description[-1].strip()
            else:
                description = soupified.find(
                    'div', class_='elementor-widget-text-editor'
                )
                if description:
                    description = description.get_text()
                else:
                    description = ''

            if not title:
                raise Exception
            head, place = title['content'].split('—', 1)
            name, time = head.rsplit(' (', 1)
            name, time, place = name.strip(), time.strip(), place.strip()
            ticketland_data = None

            for a in soupified.find_all("a", href=True):
                href = a["href"]
                if "ticketland.ru" in href:
                    ticketland_data = await self.fetch_ticketland_dates(href)
                    break

            result_dict = {
                'name': name,
                'date': time,
                'building': place,
                'description': description,
                'url': url,
                'tickets_data': ticketland_data,
            }
            return result_dict

    async def get_events(self):
        async with self.session.get(BASE_URL, timeout=20) as response:
            response.raise_for_status()
            text = await response.text()
            soupified = BeautifulSoup(text, 'lxml')
            events_data = []
            events = []

            for possible_element in soupified.find_all(
                'div', attrs={'data-widget_type': 'events-grid.default'}
            ):
                after_header_block = possible_element.find_previous(['h1', 'h2', 'h5'])
                el = (
                    after_header_block.get_text(strip=True)
                    if after_header_block
                    else ''
                )
                if el not in ['Архив концертов', 'Ближайшие концерты']:
                    urls = possible_element.select('div.work-details h4 a[href]')
                    events_data.extend(urls)

            for event in events_data:
                events.append(await self.parse_event(event))
                await asyncio.sleep(SLEEP_TIME)
        return events


async def main():
    async with Source13Client() as client:
        events = await client.get_events()

    with open(OUT_FILE, 'w') as f:
        json.dump(events, f, indent=4, ensure_ascii=False)


asyncio.run(main())
