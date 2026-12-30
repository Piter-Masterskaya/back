# Celery Parser Framework

Фреймворк для периодического запуска парсеров и отправки результатов в Telegram бота через Celery.

## Требования

Перед началом работы установите зависимости:

```bash
pip install -r requirements.txt
```

Проверь, что в настройках указаны корректные:
- `telegram_bot_token`
- `telegram_chat_id`
- 
## Запуск

### 1. Периодический запуск (каждые X минут)

В двух терминалах:

```bash
# Терминал 1 — воркер
cd celery_runner
celery -A parser_framework_celery worker --loglevel=info --pool=threads --concurrency=1

# Терминал 2 — beat - планировщик(scheduler)
cd celery_runner
celery -A parser_framework_celery beat --loglevel=info
```

### 2. Разовый тест

```bash
# запуск воркера в первом терминале
cd celery_runner
celery -A parser_framework_celery worker --loglevel=info --pool=threads --concurrency=1

# запуск самого скрипта во втором терминале
python celery_runner/parser_framework_celery.py
```

Скрипт вызовет `initial_parsers_run.delay()`, и воркер обработает все парсеры один раз.

### 3. Удаление задач
celery -A parser_framework_celery worker --loglevel=info --pool=threads --concurrency=1

## Парсеры с ошибками

| Парсер | Ошибка |
|---|---|
| hermitage_25 | httpx (соединение) |
| mariinsky_2 | `No module named 'playwright'` |
| jazz_hall_19 | timed out |
| manege_23 | httpx |
| philharmonia_spb_9 | httpx |
| rusmuseum_24 | httpx |
| yakobson_8 | timed out |
| source_16 | `cannot access local variable 'end_date'` |
