import asyncio
import re
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.async_api import async_playwright


URL = 'https://www.mariinsky.ru/playbill/playbill/'
MAX_CONCURRENT_REQUESTS = 3


def parse_event(html, event_url):
    soup = BeautifulSoup(html, 'lxml')

    title_element = soup.select_one('#spec_inf h1.theatre')
    title = (
        title_element.get_text(' ', strip=True)
        if title_element
        else None
    )

    venue = None
    venue_element = soup.select_one('div.spec_place span[itemprop="location"]')
    if venue_element:
        venue = venue_element.get_text(' ', strip=True)

    event_type = None
    type_element = soup.select_one('#spec_inf .spec_info_status i')
    if not type_element:
        type_element = soup.select_one('#spec_inf .podtip1')

    if type_element:
        event_type = type_element.get_text(' ', strip=True)

    cast = []
    conductor = None
    cast_block = soup.select_one('div.sostav.inf_block')

    if cast_block:
        conductor_element = cast_block.select_one('div.conductor')

        if conductor_element:
            conductor = conductor_element.get_text(' ', strip=True,)
            conductor = conductor.replace('Дирижер –', '',).strip()
            conductor = conductor.replace('\xa0', ' ')

        cast_columns = cast_block.find_all('div', recursive=False,)

        if len(cast_columns) > 1:
            cast_paragraph = cast_columns[1].select_one('p')

            if cast_paragraph:
                cast = cast_paragraph.get_text(
                    '\n',
                    strip=True,
                ).split('\n')

                cast = [
                    line.strip().replace('\xa0', ' ')
                    for line in cast
                    if line.strip()
                ]

    date = None
    time = None

    match = re.search(
        r'/playbill/playbill/(\d{4})/(\d{1,2})/(\d{1,2})/\d+_(\d{4})/',
        event_url,
    )

    if match:
        year, month, day, time_str = match.groups()

        date = datetime.strptime(
            f'{year}-{month}-{day}',
            '%Y-%m-%d',
        ).date()

        time = f'{time_str[:2]}:{time_str[2:]}'

    return {
        'title': title,
        'url': event_url,
        'date': str(date) if date else None,
        'time': time,
        'venue': venue,
        'type': event_type,
        'cast': cast,
        'conductor': conductor,
    }


async def get_event_links(browser):
    page = await browser.new_page()

    try:
        await page.goto(
            URL,
            wait_until='domcontentloaded',
            timeout=60000,
        )
        await page.wait_for_timeout(3000)

        soup = BeautifulSoup(
            await page.content(),
            'lxml',
        )

        events = {}

        for link in soup.select('a[href^="/playbill/playbill/2026/"]'):
            href = link.get('href')
            title = link.get_text(' ', strip=True)

            if not href or not title:
                continue

            event_url = urljoin(URL, str(href))
            events[event_url] = title

        return events

    finally:
        await page.close()


async def get_event_html(browser, event_url):
    page = await browser.new_page()

    try:
        await page.goto(
            event_url,
            wait_until='domcontentloaded',
            timeout=60000,
        )
        await page.wait_for_timeout(2000)
        return await page.content()

    finally:
        await page.close()


async def main():
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(headless=True)

        try:
            events = await get_event_links(browser)
            print('Найдено событий:', len(events))
            semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)

            async def process_event(event_url):
                async with semaphore:
                    try:
                        html = await get_event_html(browser, event_url,)
                        event = parse_event(html, event_url)
                        return event

                    except Exception as error:
                        print(
                            f'ОШИБКА при обработке {event_url}: '
                            f'{error}'
                        )
                        return None

            tasks = [
                process_event(event_url)
                for event_url in events
            ]

            results = []
            completed = 0

            for task in asyncio.as_completed(tasks):
                event = await task
                completed += 1

                if event is not None:
                    results.append(event)
                print(f'Обработано: {completed} / {len(events)}')
            print('\nПервое обработанное событие:')

            if results:
                print(results[0])

            print(
                f'\nУспешно обработано: '
                f'{len(results)} из {len(events)}'
            )

        finally:
            await browser.close()


if __name__ == '__main__':
    asyncio.run(main())
