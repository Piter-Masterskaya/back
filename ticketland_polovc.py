import asyncio
import json
import time

import aiohttp
import requests
from urllib3.contrib.emscripten import fetch

BASE_URL = "https://spb.ticketland.ru/schedule/"
PLACE_ID = 2714535
OUT_FILE = "osobnyak_polovcova_afisha.json"

async def get_page_async(page: int) -> dict:
    async with aiohttp.ClientSession() as session:
        params = {'page': page, 'building': PLACE_ID}
        async with session.get(BASE_URL, params=params, timeout=20) as response:
            text = await response.text()
            start = text.index('{', text.index('window.__INITIAL_STATE__'))
            return  json.JSONDecoder().raw_decode(text, start)[0]

def serialize(event: dict) -> dict:
    select_keys = ['name', 'url',
                   'ticketsLeft', 'viewersNow', 'minPrice', 'minAge']
    print(event.keys())
    result = {key: event[key] for key in select_keys}
    result['building'] = event['building']['name']
    if 'showDatesSummary' in event:
        result['date'] = await fetch_dates(event['url'])
    else:
        result['date'] = event['showDates']
    # result['date'] = event['showDatesSummary'] if 'showDatesSummary' in event else event['showDates']
    print(result['date'])
    print(event['showDatesSummary'] if 'showDatesSummary' in event else '')
    print(event['showDates'] if 'showDates' in event else '')
    return result

async def main():
    start_page = await get_page_async(1)
    start_page_data = start_page['search']['pagination']
    pages_cnt = start_page_data['totalPages']
    events_cnt = start_page_data['totalElements']
    print(f'Pages:{pages_cnt}, events:{events_cnt}')

    place_events = {}

    for page in range(1, pages_cnt + 1):
        search_res = (start_page if page == 1 else await get_page_async(page))['search']
        for event in search_res['cards']:
            place_events[event['id']] = serialize(event)
        time.sleep(1)
    print(place_events)
    events = sorted(place_events.items())
    with open(OUT_FILE, 'w') as f:
        json.dump(events, f,
                  indent=4, ensure_ascii=False)








asyncio.run(main())
