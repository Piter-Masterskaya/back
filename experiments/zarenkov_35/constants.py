"""Константы парсера Zarenkov Gallery."""

# Страница актуальных событий Zarenkov Gallery.
URL = 'https://zarenkov-gallery.com/events/'

# Базовый адрес галереи для относительных ссылок.
BASE_URL = 'https://zarenkov-gallery.com'

# Идентификатор источника в общем контракте.
SOURCE = 'zarenkov_35'

# Название площадки для всех событий галереи.
VENUE = 'Zarenkov Gallery'

# Максимальное время ожидания HTTP-запроса в секундах.
REQUEST_TIMEOUT = 20.0

# Количество примеров в JSON-выводе.
MAX_SAMPLE_EVENTS = 5

# Заголовок для идентификации HTTP-клиента.
USER_AGENT = 'Mozilla/5.0 (compatible; CulturalEventsParser/1.0)'

MONTHS = {
    'января': 1,
    'февраля': 2,
    'марта': 3,
    'апреля': 4,
    'мая': 5,
    'июня': 6,
    'июля': 7,
    'августа': 8,
    'сентября': 9,
    'октября': 10,
    'ноября': 11,
    'декабря': 12,
}
