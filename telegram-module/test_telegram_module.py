import asyncio
from copy import deepcopy

from telegram_module.database.connection import (
    init_database,
    close_database,
)
from telegram_module.services.event_service import process_events
from telegram_module.services.notification_service import (
    dispatch_notifications
)
from telegram_module.bot.bot import close_bot


TEST_EVENT = {
    "source": "mariinsky",
    "event_id": "test_boris_godunov_013",

    "title": "Борис Годунов",
    "date": "2026-12-20",
    "time": "19:00",
    "venue": "Мариинский-2",
    "event_type": "Опера",
    "description": [
        "Опера Модеста Мусоргского.",
        "История царя Бориса Годунова.",
        "Постановка Мариинского театра.",
    ],
    "cast": [
        "Борис Годунов — Ильдар Абдразаков",
        "Шуйский — Евгений Акимов",
        "Пимен — будет объявлено позднее",
        "Гришка Отрепьев — Гамид Абдулов",
        "Юродивый — Андрей Зорин",
        "Андрей Щелкалов — Владислав Куприянов",
        "Варлаам — Мирослав Молчанов",
    ],
    "conductor": "Валерий Гергиев",

    "source_url": (
        "https://www.mariinsky.ru/playbill/"
        "playbill/2026/12/20/2_1900/"
    ),
    "ticket_url": (
        "https://tickets.mariinsky.ru/ru/performance/V0RRWUFia2w5andoOVl1Z2NBUjhrQT09/"
    ),
}


async def main():
    try:
        await init_database()

        print("\n--- ТЕСТ 1: Новое событие ---")
        result = await process_events([deepcopy(TEST_EVENT)])
        print(result)

        print("\n--- ТЕСТ 2: Повторное событие ---")
        result = await process_events([deepcopy(TEST_EVENT)])
        print(result)

        print("\n--- ТЕСТ 3: Изменение времени ---")
        changed_event = deepcopy(TEST_EVENT)
        changed_event["time"] = "20:00"
        result = await process_events([changed_event])
        print(result)

        print("\n--- ТЕСТ 4: Изменение состава ---")
        changed_cast_event = deepcopy(TEST_EVENT)
        changed_cast_event["cast"][0] = (
            "Борис Годунов — Александр Петров"
        )
        result = await process_events([changed_cast_event])
        print(result)

        print("\n--- ТЕСТ 5: Добавление предложения в описание ---")
        changed_description_event = deepcopy(TEST_EVENT)
        changed_description_event["description"] = [
            "Опера Модеста Мусоргского.",
            "История царя Бориса Годунова.",
            "Постановка Мариинского театра.",
            "Спектакль сопровождается живым оркестром.",
        ]
        result = await process_events([changed_description_event])
        print(result)

        print("\n--- ТЕСТ 6: Удаление предложения из описания ---")
        deleted_description_event = deepcopy(changed_description_event)
        deleted_description_event["description"].remove(
            "История царя Бориса Годунова."
        )
        result = await process_events([deleted_description_event])
        print(result)

        print("\n--- ТЕСТ 7: Изменение предложения в описании ---")
        updated_description_event = deepcopy(deleted_description_event)
        updated_description_event["description"][0] = (
            "Опера написана Модестом Мусоргским."
        )
        result = await process_events([updated_description_event])
        print(result)

        print("\n--- ТЕСТ 8: Отправка уведомлений ---")
        result = await dispatch_notifications()
        print(result)

    finally:
        await close_bot()
        await close_database()


if __name__ == "__main__":
    asyncio.run(main())
