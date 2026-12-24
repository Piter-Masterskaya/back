from bs4 import BeautifulSoup
from urllib.parse import urljoin
import httpx
import json
from datetime import datetime
from pathlib import Path
from datetime import date
import re

today_str = datetime.now().strftime("%d.%m.%Y")

BASE_URL = 'https://www.newhollandsp.ru'
LINKS_URL = 'https://www.newhollandsp.ru/include/ajax/events_show_more.php'
comp_params = {
    "NEWS_COUNT": 100,
    "FILTER_NAME": "eventFilter",
    "FILTER": {
        "PROPERTY_HIDE_ALL_EVENTS": False,
        "0": {
            "LOGIC": "OR",
            "0": {
                "<=DATE_ACTIVE_FROM": today_str + '23:59:59',
                ">=DATE_ACTIVE_TO": today_str + '00:00:00'
            },
            "1": {
                ">=DATE_ACTIVE_FROM": today_str + '23:59:59'
            }
        }
    },
    "PARENT_SECTION_CODE": ""}

DATE_PATTERN = re.compile(r'\b\d{1,2}\.\d{1,2}\.\d{2,4}\b')


def date_from_text(date_str):
    day, month, year = date_str.split('.')
    if len(year) < 4:
        year = int(year)+2000
    else:
        year = int(year)
    return date(year, int(month), int(day))


def dates_range_from_text(date_str):

    dates = DATE_PATTERN.findall(date_str)
    return [date_from_text(date) for date in dates]


def get_tickets_info(soup):
    for a in soup.find_all('a', href=True):
        if '.timepad.' in a['href']:
            return 'Нужна регистрация на мероприятие.'
    link = soup.find('a', class_='over-button')
    if link:
        image = link.find('img', src=True)
        if image and 'tickets' in image['src']:
            return 'Страница содержит сылку на билеты'


def parse_event_page(to_join):
    link = urljoin(BASE_URL, to_join)
    try:
        response = httpx.get(link, timeout=5)
        response.raise_for_status()
    except httpx.HTTPError as e:
        print(f'Ошибка:{e}')
        return

    soup = BeautifulSoup(response.text, "lxml")
    tickets_info = get_tickets_info(soup) or 'no info'
    title = soup.find('title')
    event_name = title.text if title else None
    event = soup.find("div", id="content")
    if not event:
        return None
    date_block = event.find('div', class_='date')
    event_date = date_block.text if date_block else None
    if event_date:
        dates = dates_range_from_text(event_date)
        event_date = dates[0] if dates else None
        end_date = dates[1] if len(dates) > 1 else None

    extra_info = event.find('h3').text.strip() if event.find('h3') else None

    event_description = ''
    description_blocks = event.find_all('p')

    for block in description_blocks:
        event_description += block.get_text().replace('\xa0', ' ').strip()+'\n'
    result = {'name': event_name,
              'date': event_date,
              'end_date': end_date,
              'extra_info': extra_info,
              'link': link,
              'description': event_description[:100],
              'tickets_info': tickets_info
              }
    return result


def to_json(obj):
    if isinstance(obj, (date, datetime)):
        return obj.isoformat()


def main():
    try:
        response = httpx.post(
            LINKS_URL,
            data={"COMP_PARAMS": json.dumps(comp_params)}, timeout=5
        )
        response.raise_for_status()
    except httpx.HTTPError as e:
        print(f'Ошибка при получении списка ссылок:{e}')
        return
    soup = BeautifulSoup(response.text, "lxml")
    links = [a['href'] for a in soup.find_all('a', href=True)]
    print(f'Получено ссылок {len(links)}')
    counter = 0
    data = []

    for link in links:
        try:
            result = parse_event_page(urljoin(BASE_URL, link))
        except Exception as e:
            print(f'ошибка: {e}')
            continue
        if result:
            counter += 1
            data.append(result)

    print(f'Собрано {counter}')
    dir = Path(__file__).resolve().parent
    data_dir = dir/'data'
    data_dir.mkdir(exist_ok=True)
    file_path = data_dir/'new_holland_data'

    with open(file_path, 'w', encoding='utf-8') as file:
        json.dump(data, file, ensure_ascii=False, indent=2, default=to_json)


if __name__ == '__main__':
    main()
