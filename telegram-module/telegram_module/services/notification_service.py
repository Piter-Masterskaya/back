from telegram_module.bot.sender import send_pending_notifications


async def dispatch_notifications():
    return await send_pending_notifications(batch_size=20)
