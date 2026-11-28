"""
Admin notification module.
Sends private DM to all group admins when a moderation action occurs.
"""

import html
import logging
from typing import Dict

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError

logger = logging.getLogger(__name__)


async def notify_admins(bot: Bot, chat_id: int, action_data: Dict) -> int:
    """
    Send moderation notification DM to all admins of a chat.
    Returns the number of admins successfully notified.
    """
    try:
        admins = await bot.get_chat_administrators(chat_id)
    except TelegramAPIError as e:
        logger.warning("Cannot get admins for chat %s: %s", chat_id, e)
        return 0

    u_name = html.escape(str(action_data.get('username', 'N/A')))
    act = html.escape(str(action_data.get('action', 'N/A')))
    exec_name = html.escape(str(action_data.get('executor', 'N/A')))
    rsn = html.escape(str(action_data.get('reason', 'N/A')))
    c_title = html.escape(str(action_data.get('chat_title', 'N/A')))
    dur = html.escape(str(action_data.get('duration', 'N/A')))

    text = (
        "⚠️ <b>Moderasyon Bildirimi</b>\n\n"
        f"📅 Tarih: {action_data.get('timestamp', 'N/A')}\n"
        f"👤 Kullanıcı: @{u_name} ({action_data.get('user_id', 'N/A')})\n"
        f"🔇 İşlem: {act}\n"
        f"👮 Uygulayan: {exec_name}\n"
        f"📝 Sebep: {rsn}\n"
        f"💬 Grup: {c_title}\n"
        f"⏱ Süre: {dur} dakika"
    )

    sent = 0
    for admin in admins:
        if admin.user.is_bot:
            continue
        try:
            await bot.send_message(admin.user.id, text, parse_mode="HTML")
            sent += 1
        except TelegramAPIError:
            try:
                await bot.send_message(admin.user.id, text, parse_mode=None)
                sent += 1
            except Exception:
                # Admin hasn't started the bot or blocked it
                pass

    logger.info("Notified %d/%d admins for chat %s", sent, len(admins), chat_id)
    return sent
