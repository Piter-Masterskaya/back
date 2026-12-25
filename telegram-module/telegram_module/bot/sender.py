from datetime import datetime, timezone

from aiogram import Bot
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from sqlalchemy import select

from telegram_module.config import settings
from telegram_module.database.connection import async_session
from telegram_module.database.models import Notification
from telegram_module.utils.formatter import (
    format_event,
    format_update,
)

_bot_instance : Bot | None = None

async def get_bot_instance() -> Bot:
    return Bot(
            token=settings.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML, ),
        )

async def close_bot():
    global _bot_instance
    if _bot_instance is not None:
        await _bot_instance.session.close()
        _bot_instance = None


async def send_notification(
    notification_type: str,
    payload: dict,
) -> int:

    bot_instance = Bot(
            token=settings.bot_token,
            default=DefaultBotProperties(parse_mode=ParseMode.HTML, ),
        )

    event = payload['event']
    if notification_type == 'new':
        message = format_event(event)

    elif notification_type == 'update':
        message = format_update(event, payload['changes'])

    else:
        raise ValueError(f'Неизвестный тип уведомления: {notification_type}')

    try:
        sent_message = await bot_instance.send_message(
            chat_id=settings.telegram_chat_id,
            text=message,
            disable_web_page_preview=True,
        )
        return sent_message.message_id

    finally:
        await bot_instance.session.close()


async def send_pending_notifications(
    batch_size: int = 20,
):
    sent = 0
    failed = 0

    for _ in range(batch_size):
        async with async_session() as session:
            async with session.begin():
                result = await session.execute(
                    select(Notification)
                    .where(Notification.status == 'pending')
                    .order_by(Notification.created_at)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )

                notification = result.scalar_one_or_none()
                if notification is None:
                    break

                notification.status = 'sending'
                notification.attempts += 1
                notification_id = notification.id
                notification_type = notification.notification_type
                payload = notification.payload

        try:
            message_id = await send_notification(notification_type, payload)
            async with async_session() as session:
                async with session.begin():
                    result = await session.execute(
                        select(Notification).where(
                            Notification.id == notification_id
                        )
                    )

                    notification = result.scalar_one()
                    notification.status = 'sent'
                    notification.telegram_message_id = message_id
                    notification.sent_at = datetime.now(timezone.utc)
                    notification.error = None
            sent += 1

        except Exception as error:
            print(
                f'Ошибка отправки Telegram: '
                f'{type(error).__name__}: {error}'
            )

            async with async_session() as session:
                async with session.begin():

                    result = await session.execute(
                        select(Notification).where(
                            Notification.id == notification_id
                        )
                    )

                    notification = result.scalar_one()
                    notification.status = 'pending'
                    notification.error = str(error)
            failed += 1

    return {'sent': sent, 'failed': failed}
