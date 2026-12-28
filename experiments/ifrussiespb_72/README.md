# SRC-072 — Французский институт в Санкт-Петербурге

Источник — <https://t.me/s/ifrussiespb>

Публичная лента Telegram @ifrussiespb. HTTPX загружает веб-версию канала.
Парсер извлекает из текстовых анонсов даты на русском и французском языках,
время и площадку.

## Запуск

Python 3.12. Команды выполняются из каталога `experiments/ifrussiespb_72`
в активном виртуальном окружении.

```bash
python -m pip install -r requirements.txt
python parser.py
```

## Результат

`data/sample_output.json` — список мероприятий. Время московское.
Если дата или время неизвестны, поле `starts_at` содержит `null`.
