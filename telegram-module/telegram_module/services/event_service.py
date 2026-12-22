from datetime import date, time

from sqlalchemy.ext.asyncio import AsyncSession

from telegram_module.database.connection import async_session
from telegram_module.database.models import EventChange, Notification
from telegram_module.database.repository import (
    get_event,
    save_event,
    update_event,
)
from telegram_module.services.comparison import (
    calculate_hash,
    compare_events,
)


def convert_event_for_db(event_data):
    db_data = event_data.copy()

    if db_data.get('date'):
        db_data['date'] = date.fromisoformat(db_data['date'])

    if db_data.get('time'):
        db_data['time'] = time.fromisoformat(db_data['time'])

    return db_data


async def process_event(
    session: AsyncSession,
    event_data: dict,
):
    source = event_data['source']
    event_id = str(event_data['event_id'])
    event_data = {**event_data, 'event_id': event_id}
    content_hash = calculate_hash(event_data)
    existing = await get_event(session, source, event_id)

    if existing is None:
        db_event_data = convert_event_for_db(event_data)
        db_event_data['content_hash'] = content_hash
        event = await save_event(session, db_event_data)
        notification = Notification(
            event_id=event.id,
            notification_type='new',
            content_hash=content_hash,
            payload={'event': event_data, 'changes': {}},
        )
        session.add(notification)
        return 'new'

    if existing.content_hash == content_hash:
        return 'unchanged'

    changes = compare_events(existing, event_data)

    if not changes:
        return 'unchanged'

    session.add(
        EventChange(event_id=existing.id, changes=changes))

    db_event_data = convert_event_for_db(event_data)
    await update_event(
        existing,
        {**db_event_data, 'content_hash': content_hash},
    )

    notification = Notification(
        event_id=existing.id,
        notification_type='update',
        content_hash=content_hash,
        payload={
            'event': event_data,
            'changes': changes,
        },
    )

    session.add(notification)
    return 'updated'


async def process_events(events: list[dict]):
    results = {
        'new': 0,
        'updated': 0,
        'unchanged': 0,
        'errors': 0,
    }

    for event in events:
        try:
            async with async_session() as session:
                async with session.begin():
                    result = await process_event(session, event)
            results[result] += 1

        except Exception as error:
            results['errors'] += 1
            print(
                f'Ошибка обработки события '
                f'{event.get("event_id")}: {error}'
            )

    return results
