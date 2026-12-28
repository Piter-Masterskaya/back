# SRC-061: Telegram-канал «Союз печатников» (`@soyz_pechatnikov`)

Парсер анонсов концертов, лекций, спектаклей и кинопоказов из публичного Telegram-канала [«Союз печатников»](https://t.me/soyz_pechatnikov).

## Запуск

```bash
cd experiments/soyz_pechatnikov_61
pip install -r requirements.txt
python parser.py
```

Результат сохраняется в data/sample_output.json, состояние дедупликации — в .state.db.

Особенности источника

• Используется публичное веб-превью https://t.me/s/soyz_pechatnikov (httpx + BeautifulSoup + lxml).
• Публикации о книжных новинках и работе издательства отфильтровываются; в итоговую выборку попадают только посты с маркерами мероприятий и явной датой проведения.
• Ссылки на билеты (qtickets.events) и пометки о свободном входе / донейшн автоматически определяют статус tickets: "available".
