# SRC-046 — Особняк Мясникова

Источник — <https://osobnyak-myasnikova.ru/afisha/>

Афиша концертов и других мероприятий Особняка Мясникова. HTTPX загружает
афишу и страницы мероприятий, lxml извлекает расписание и описания.

## Запуск

Python 3.12. Команды выполняются из каталога `experiments/myasnikov_46`
в активном виртуальном окружении.

```bash
python -m pip install -r requirements.txt
python parser.py --details
```

## Результат

`data/sample_output.json` — список мероприятий. Время московское.
Если дата или время неизвестны, поле `starts_at` содержит `null`.
