from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from telegram_module.database.models import Event


async def get_event(
    session: AsyncSession,
    source: str,
    event_id: str,
) -> Event | None:
    result = await session.execute(
        select(Event).where(
            Event.source == source,
            Event.event_id == event_id,
        )
    )
    return result.scalar_one_or_none()


async def save_event(
    session: AsyncSession,
    event_data: dict,
) -> Event:
    event = Event(**event_data)
    session.add(event)
    await session.flush()
    return event


async def update_event(
    event: Event,
    event_data: dict,
):
    for key, value in event_data.items():
        setattr(event, key, value)
