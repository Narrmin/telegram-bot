"""
Document / identity protection handler.
Uses Gemini AI vision to detect personal identity documents in photos
and automatically deletes them from chat. All actions are logged.
"""

import io
import logging
from datetime import datetime, timezone

from aiogram import Bot, F, Router
from aiogram.enums import ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import Message

from services.ai_service import ai_service

logger = logging.getLogger(__name__)
router = Router(name="doc_protection")

try:
    from database.models import log_moderation_action
except ImportError:
    async def log_moderation_action(**kwargs):
        pass

try:
    from config import OWNER_ID
except ImportError:
    OWNER_ID = 0


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    F.photo,
)
async def handle_photo(message: Message, bot: Bot) -> None:
    """Check photos for identity documents using AI vision."""
    if not message.from_user or not message.photo:
        return

    # Get the largest photo (last in array)
    photo = message.photo[-1]

    try:
        file = await bot.get_file(photo.file_id)
        if not file.file_path:
            return

        bio = io.BytesIO()
        await bot.download_file(file.file_path, bio)
        image_bytes = bio.getvalue()

        if not image_bytes:
            return

        # Analyze with AI
        is_sensitive = await ai_service.check_sensitive_image(image_bytes)

        if is_sensitive:
            await _handle_sensitive(message, bot)

    except Exception as e:
        logger.error("Photo analysis error: %s", e, exc_info=True)


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    F.document,
)
async def handle_document(message: Message, bot: Bot) -> None:
    """Check document files (images) for identity documents."""
    if not message.from_user or not message.document:
        return

    doc = message.document
    mime = doc.mime_type or ""

    # Only check images
    if not mime.startswith("image/"):
        return

    # Skip large files (> 10MB)
    if doc.file_size and doc.file_size > 10 * 1024 * 1024:
        return

    try:
        file = await bot.get_file(doc.file_id)
        if not file.file_path:
            return

        bio = io.BytesIO()
        await bot.download_file(file.file_path, bio)
        image_bytes = bio.getvalue()

        if not image_bytes:
            return

        is_sensitive = await ai_service.check_sensitive_image(image_bytes)

        if is_sensitive:
            await _handle_sensitive(message, bot)

    except Exception as e:
        logger.error("Document analysis error: %s", e, exc_info=True)


async def _handle_sensitive(message: Message, bot: Bot) -> None:
    """Delete sensitive image and notify user + admins + owner."""
    user = message.from_user
    chat_id = message.chat.id
    username = user.username or user.full_name or str(user.id)
    user_mention = user.mention_html()
    now_str = datetime.now(timezone.utc).isoformat()

    # 1. Delete the message
    try:
        await message.delete()
    except TelegramAPIError as e:
        logger.warning("Cannot delete sensitive photo: %s", e)
        return

    # 2. Warn in group
    try:
        await bot.send_message(
            chat_id,
            f"🛡️ {user_mention} tarafından gönderilen görsel <b>kişisel kimlik bilgisi</b> "
            f"içerdiği tespit edildiği için otomatik olarak silindi.\n\n"
            f"⚠️ <b>Uyarı:</b> Kimlik, pasaport, kredi kartı gibi kişisel belgelerinizi "
            f"grupta paylaşmayın!",
            parse_mode="HTML",
        )
    except TelegramAPIError:
        pass

    # 3. Log
    try:
        await log_moderation_action(
            user_id=user.id,
            username=username,
            chat_id=chat_id,
            chat_title=message.chat.title or "",
            action="sensitive_doc_deleted",
            reason="Kişisel kimlik belgesi tespit edildi (AI)",
            executor_id=0,
            executor_username="Bot",
            executor_type="bot",
            timestamp=now_str,
        )
    except Exception:
        pass

    # 4. Notify admins
    try:
        from handlers.admin_notify import notify_admins
        await notify_admins(bot, chat_id, {
            "timestamp": now_str,
            "user_id": user.id,
            "username": username,
            "action": "Kişisel belge silindi",
            "executor": "Bot (AI Görüntü Analizi)",
            "reason": "Kimlik belgesi / kişisel bilgi içeren görsel",
            "chat_title": message.chat.title or str(chat_id),
            "duration": "N/A",
        })
    except Exception:
        pass

    # 5. Notify bot owner
    if OWNER_ID:
        import html
        safe_user = html.escape(str(username))
        safe_grp = html.escape(str(message.chat.title or chat_id))
        alert_text = (
            f"🚨 <b>Güvenlik Uyarısı</b>\n\n"
            f"👤 Kullanıcı: @{safe_user} ({user.id})\n"
            f"💬 Grup: {safe_grp}\n"
            f"📅 Tarih: {now_str}\n"
            f"🛡️ Kişisel kimlik belgesi içeren görsel silindi."
        )
        try:
            await bot.send_message(
                OWNER_ID,
                alert_text,
                parse_mode="HTML",
            )
        except Exception:
            try:
                await bot.send_message(
                    OWNER_ID,
                    alert_text,
                    parse_mode=None,
                )
            except Exception:
                pass

    logger.info("Sensitive document deleted — user=%s chat=%s", username, chat_id)
