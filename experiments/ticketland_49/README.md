# SRC-049 — Ticketland — Севкабель Порт

Источник — <https://spb.ticketland.ru/drugoe/sevkabel-port/repertoire/>

Репертуар площадки «Севкабель Порт» на Ticketland. Playwright открывает
афишу и карточки мероприятий в Firefox. lxml извлекает расписание и
описания.

## Запуск

Python 3.12. Команды выполняются из каталога `experiments/ticketland_49`
в активном виртуальном окружении.

```bash
python -m pip install -r requirements.txt
python -m playwright install firefox
python parser.py --browser --details
```

## Результат

`data/sample_output.json` — список мероприятий. Время московское.
Если дата или время неизвестны, поле `starts_at` содержит `null`.
