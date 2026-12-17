# SRC-051 — Елагин остров

Источник — <https://t.me/s/elaginpark>

Публичная лента Telegram @elaginpark. HTTPX загружает веб-версию канала.
Парсер отбирает текстовые анонсы по дате и типу события, разделяет сеансы и
исключает отчёты.

## Запуск

Python 3.12. Команды выполняются из каталога `experiments/elaginpark_51`
в активном виртуальном окружении.

```bash
python -m pip install -r requirements.txt
python parser.py
```

## Результат

`data/sample_output.json` — список мероприятий. Время московское.
Если дата или время неизвестны, поле `starts_at` содержит `null`.
