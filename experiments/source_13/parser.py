import asyncio
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse, urljoin

import aiohttp
from bs4 import BeautifulSoup, Tag

log = logging.getLogger(__name__)

BASE_URL = (
    'https://xn----gtbe0ahc1bsp6b.xn--p1ai/%D1%81%D0%BE%D0%B1%D1%8B%D1'
    '%82%D0%B8%D1%8F/%D0%BA%D0%BE%D0%BD%D1%86%D0%B5%D1%80%D1%82%D1%8B/'
)
SHOW_URL = 'https://spb.ticketland.ru/api/show/'
SLEEP_TIME = 1
OUT_FILE = Path(__file__).parent / 'data' / 'example_output.json'


class IncorrectLinkFormatException(Exception):
    """Raised when incorrect link format"""


class NoOpenGraphInformation(Exception):
    """Raised when event page does not contain neccessary headers with event information """


class IncorrectEventDate(Exception):
    """Raised when event page conains some placeholders instead of date """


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
        path = urlparse(cleaned).path
        async with self.session.get(
                SHOW_URL, params={'url': path}, timeout=20
        ) as response:
            response.raise_for_status()
            show = await response.json()
            min_price = p if (p := show.get('minPrice')) else 0
            max_price = p if (p := show.get('maxPrice')) else None
            closest_date_data = show.get('closestDate')
            if not closest_date_data or not isinstance(closest_date_data, str):
                raise IncorrectEventDate('incorrect date format')
            try:
                closest_date = datetime.fromisoformat(closest_date_data.replace(' ', 'T'))
            except ValueError:
                raise IncorrectEventDate(f'default date {closest_date}')

            if closest_date < datetime.now():
                raise IncorrectEventDate(f'not valid date {closest_date}')
            if max_price is not None and max_price < min_price:
                raise IncorrectEventDate(f'not valid price {max_price, min_price}')

            return {
                'date': show.get('closestDate'),
                'soldOut': show.get('isSoldOut', False),
                'description': show.get('description', 'No description available'),
                'ticketsLeft': show.get('ticketsLeft'),
                'minPrice': min_price,
                'maxPrice': max_price,
            }

    async def parse_event(self, event_link: Tag):
        if not isinstance(event_link, Tag):
            raise IncorrectLinkFormatException('Некорректный формат ссылки на событие')
        url = urljoin(BASE_URL, str(event_link['href']))
        async with self.session.get(url, timeout=20) as response:
            response.raise_for_status()
            text = await response.text()

            soupified = BeautifulSoup(text, 'lxml')
            title = soupified.find('meta', property='og:title')
            description = soupified.find('meta', property='og:description')

            if not title:
                raise NoOpenGraphInformation('no title og')
            if not description:
                raise NoOpenGraphInformation('no description og')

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
            head, place = title['content'].split('—', 1)
            name, date = head.rsplit(' (', 1)
            name, date, place = name.strip(), date.strip(), place.strip()
            date_dt = datetime.fromisoformat(date.rstrip(')').strip())
            if date_dt < datetime.now():
                error_msg = f'Не удалось распарсить событие: {
                f'not valid date {date_dt}'
                }'
                raise IncorrectEventDate(error_msg)

            
            ticketland_data = None

            for a in soupified.find_all("a", href=True):
                href = a["href"]
                if "ticketland.ru" in href:
                    ticketland_data = await self.fetch_ticketland_dates(href)
                    break
            closest_date_str = date_dt.isoformat().replace("T", " ")

            result_dict = {
                'name': name,
                'date': closest_date_str,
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
                try:
                    events.append(await self.parse_event(event))
                except (IncorrectEventDate, NoOpenGraphInformation,
                        IncorrectLinkFormatException, ValueError) as exc:
                    log.warning(str(exc))

                await asyncio.sleep(SLEEP_TIME)

        return events


async def async_session():
    async with Source13Client() as client:
        events = await client.get_events()
    return events


async def main():
    events = await async_session()
    with open(OUT_FILE, 'w', encoding='utf-8') as f:
        json.dump(events, f, indent=4, ensure_ascii=False)


if __name__ == '__main__':
    asyncio.run(main())
