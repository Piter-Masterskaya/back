# SRC-050 — К7

Источник — <https://k7.su/events>

Афиша и залы загружаются из JSON на странице К7. Описания берутся
из отдельных карточек. Время сеанса задаёт поле `time`.

## Запуск

Python 3.12, из каталога `experiments/k7_50`.

```bash
python -m pip install -r requirements.txt
python parser.py
```

Результат — `data/sample_output.json`. Время московское.
Перед интеграцией согласовать модель события (#5) и запуск воркера (#4).
