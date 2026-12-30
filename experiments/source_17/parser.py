from bs4 import BeautifulSoup
import re
import httpx
import json
from datetime import date
from urllib.parse import urljoin
from pathlib import Path

BASE_URL = 'https://www.erarta.com/ru/calendar/'

MONTHS = {
    'января': 1, 'февраля': 2, 'марта': 3, 'апреля': 4,
    'мая': 5, 'июня': 6, 'июля': 7, 'августа': 8,
    'сентября': 9, 'октября': 10, 'ноября': 11, 'декабря': 12,
    'январь': 1, 'февраль': 2, 'март': 3, 'апрель': 4,
    'май': 5, 'июнь': 6, 'июль': 7, 'август': 8,
    'сентябрь': 9, 'октябрь': 10, 'ноябрь': 11, 'декабрь': 12,
}

DATE_PATTERN = re.compile(r'\b\d{1,2}\s+[А-Яа-я]+\s+\d+\b')


def date_from_text(date_str):
    day, month, year = date_str.split()
    if len(year) < 4:
        year = int(year)+2000
    else:
        year = int(year)
    return date(year, MONTHS[month.lower()], int(day))


def dates_range_from_text(date_str):

    dates = DATE_PATTERN.findall(date_str)
    return [date_from_text(date) for date in dates]


def parse_event_page(to_join):
    link = urljoin(BASE_URL, to_join)
    try:
        response = httpx.get(link, timeout=10)
        response.raise_for_status()
    except httpx.HTTPError as e:
        print(f'Ошибка доступа к странице афиши; {e}')
        return

    soup = BeautifulSoup(response.text, "lxml")

    name_block = soup.find("h1", class_="hero__title hero__title_shrink")
    event_name = name_block.get_text(
        separator=". ", strip=True) if name_block else None

    place_block = soup.find(class_="event-info__item place")
    place = place_block.get_text(strip=True) if place_block else None

    buy_link = soup.find('a', class_='event-info__buy-btn', href=True)
    tickets_info = buy_link['href'] if buy_link else None

    date_block = soup.find("div", class_="hero__date")
    date_text = date_block.get_text(strip=True) if date_block else None
    event_date = end_date = None
    if date_text:
        dates = dates_range_from_text(date_text)
        event_date = dates[0] if dates else None
        end_date = dates[1] if len(dates) > 1 else None

    description_block = soup.find("div", class_="content")
    description = description_block.get_text(
        separator="\n", strip=True) if description_block else ''

    result = {'name': event_name,
              'date': event_date,
              'end_date': end_date,
              'place': place,
              'link': link,
              'description': description[:100],
              'tickets_info': tickets_info
              }
    return result


def to_json(obj):
    if isinstance(obj, date):
        return obj.isoformat()


def main():
    try:
        response = httpx.get(BASE_URL, timeout=10)
        response.raise_for_status()
    except httpx.HTTPError as e:
        print(f'Ошибка доступа к странице афиши; {e}')
        return

    soup = BeautifulSoup(response.text, "lxml")
    links = [link.get('href') for link in soup.find_all(
        'a', class_='page-content__item-name events__item-name')]

    data = []
    for link in links:
        result = None
        try:
            result = parse_event_page(link)
        except Exception as e:
            print(f'Ошибка парсинга страницы {link}:{e}')
            continue
        if result:
            data.append(result)

    dir = Path(__file__).resolve().parent
    data_dir = dir/'data'
    data_dir.mkdir(exist_ok=True)
    file_path = data_dir/'sample_output.json'
    with open(file_path, 'w', encoding='utf-8') as file:
        json.dump(data, file, ensure_ascii=False, indent=2, default=to_json)


main()
