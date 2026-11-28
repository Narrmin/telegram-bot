"""
Group Gatekeeper & Join Requests Handler.
1. When a user requests to join (ChatJoinRequest) or joins via link (new_chat_members):
   - NO message is posted in the group chat (keeps group 100% clean).
   - User is kept in pending state / restricted.
   - An approval card with [ ✅ Onayla ] and [ ❌ Reddet ] is sent ONLY to group admins via private DM.
   - A private DM is sent to the joining user in Turkish informing them that admin approval is pending.
2. When an admin presses [ ✅ Onayla ]:
   - The user is approved and write permissions are unlocked.
   - The message in the approving admin's DM is updated with confirmation details.
   - A notification DM is sent to all OTHER admins with exact admin name and time.
   - A welcome DM is sent to the user in Turkish.
3. When an admin presses [ ❌ Reddet ]:
   - The user is rejected / removed.
   - The DM card is updated.
   - A notification DM is sent to all OTHER admins.
   - A rejection DM is sent to the user in Turkish.
"""

import html
import logging
import time
from datetime import datetime
from typing import Dict, Tuple

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import (
    CallbackQuery,
    ChatJoinRequest,
    ChatPermissions,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

logger = logging.getLogger(__name__)
router = Router(name="join_requests")

# Permissions presets
UNMUTE_PERMISSIONS = ChatPermissions(
    can_send_messages=True,
    can_send_audios=True,
    can_send_documents=True,
    can_send_photos=True,
    can_send_videos=True,
    can_send_video_notes=True,
    can_send_voice_notes=True,
    can_send_polls=True,
    can_send_other_messages=True,
    can_add_web_page_previews=True,
)

MUTE_PERMISSIONS = ChatPermissions(
    can_send_messages=False,
    can_send_audios=False,
    can_send_documents=False,
    can_send_photos=False,
    can_send_videos=False,
    can_send_video_notes=False,
    can_send_voice_notes=False,
    can_send_polls=False,
    can_send_other_messages=False,
    can_add_web_page_previews=False,
)

# Admin cache: {(chat_id, user_id): (is_admin, timestamp)}
_admin_cache: Dict[Tuple[int, int], Tuple[bool, float]] = {}
_CACHE_TTL = 300  # 5 minutes

# Pending users info: {(chat_id, user_id): {"name": str, "username": str, "chat_title": str}}
_pending_users: Dict[Tuple[int, int], dict] = {}


async def _is_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    """Check if user is administrator or creator with cache."""
    key = (chat_id, user_id)
    now = time.time()
    cached = _admin_cache.get(key)
    if cached and (now - cached[1]) < _CACHE_TTL:
        return cached[0]

    try:
        member = await bot.get_chat_member(chat_id, user_id)
        is_adm = member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except TelegramAPIError:
        is_adm = False

    _admin_cache[key] = (is_adm, now)
    return is_adm


async def _notify_other_admins(bot: Bot, chat_id: int, actor_admin_id: int, text: str) -> None:
    """Send private DM to all other admins of the group except the one who acted."""
    try:
        admins = await bot.get_chat_administrators(chat_id)
    except Exception as e:
        logger.warning("Failed to fetch admins for chat %s: %s", chat_id, e)
        return

    for adm in admins:
        if adm.user.is_bot:
            continue
        if adm.user.id == actor_admin_id:
            continue  # Don't send DM to the admin who took the action
        try:
            await bot.send_message(adm.user.id, text, parse_mode="HTML")
        except Exception:
            pass


async def _notify_user(bot: Bot, user_id: int, text: str) -> None:
    """Send private DM to the joining user."""
    try:
        await bot.send_message(user_id, text, parse_mode="HTML")
    except Exception:
        # User might not have started the bot in DM yet
        pass


def _create_action_keyboard(chat_id: int, user_id: int) -> InlineKeyboardMarkup:
    """Create Approve / Decline buttons for group admins in Turkish."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ Onayla",
                    callback_data=f"gatekeeper:approve:{chat_id}:{user_id}",
                ),
                InlineKeyboardButton(
                    text="❌ Reddet",
                    callback_data=f"gatekeeper:decline:{chat_id}:{user_id}",
                ),
            ]
        ]
    )


# ============================================================================
# 1. Native Telegram ChatJoinRequest (When link has 'Request Admin Approval')
# ============================================================================
@router.chat_join_request()
async def on_chat_join_request(event: ChatJoinRequest, bot: Bot) -> None:
    """Triggered when a user requests to join the group via invite link."""
    chat = event.chat
    user = event.from_user
    chat_id = chat.id
    user_id = user.id

    user_name = user.full_name or "Kullanıcı"
    username = f"@{user.username}" if user.username else "Yok"
    chat_title = chat.title or str(chat_id)
    now_time = datetime.now().strftime("%H:%M:%S (%d.%m.%Y)")

    _pending_users[(chat_id, user_id)] = {
        "name": user_name,
        "username": username,
        "chat_title": chat_title,
    }

    try:
        from database.models import record_user
        await record_user(user_id, user.username, user_name)
    except Exception:
        pass

    # Approval text sent ONLY to admins via private DM
    admin_dm_text = (
        "🔔 <b>Yeni Gruba Katılma İsteği!</b>\n\n"
        f"💬 <b>Grup:</b> {html.escape(chat_title)}\n"
        f"👤 <b>Kullanıcı:</b> {html.escape(user_name)} ({username})\n"
        f"🆔 <b>Kullanıcı ID:</b> <code>{user_id}</code>\n"
        f"⏰ <b>İstek Saati:</b> {now_time}\n\n"
        "<i>Katılımı onaylamak veya reddetmek için aşağıdaki butonları kullanın:</i>"
    )
    keyboard = _create_action_keyboard(chat_id, user_id)

    # 1. Send private DM to all group admins (NOT to the group chat)
    try:
        admins = await bot.get_chat_administrators(chat_id)
        for adm in admins:
            if adm.user.is_bot:
                continue
            try:
                await bot.send_message(adm.user.id, admin_dm_text, reply_markup=keyboard, parse_mode="HTML")
            except Exception:
                pass
    except Exception as e:
        logger.warning("Could not send join request to admins of %s: %s", chat_id, e)

    # 2. Send private DM to the joining user in Turkish informing them that approval is pending
    user_wait_text = (
        f"👋 <b>Merhaba {html.escape(user_name)}!</b>\n\n"
        f"⏳ <b>{html.escape(chat_title)}</b> grubuna katılım isteğiniz alındı.\n"
        "Şu anda yöneticilerin onayı bekleniyor. Yöneticilerden biri onayladığında gruba girişiniz sağlanacaktır. Lütfen bekleyin! ✨"
    )
    await _notify_user(bot, user_id, user_wait_text)


# ============================================================================
# 2. Direct entry via standard invite link (Gatekeeper protection)
# ============================================================================
@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    F.new_chat_members,
)
async def on_new_chat_members(message: Message, bot: Bot) -> None:
    """
    Triggered when a user joins the group directly via a link.
    Immediately mutes them, deletes join service message (keeps group clean),
    and sends approval request ONLY to admins via private DM.
    """
    if not message.new_chat_members:
        return

    chat_id = message.chat.id
    chat_title = message.chat.title or str(chat_id)
    me = await bot.get_me()

    for user in message.new_chat_members:
        # Ignore if bot itself was added or another bot
        if user.id == me.id or user.is_bot:
            continue

        user_id = user.id
        user_name = user.full_name or "Kullanıcı"
        username = f"@{user.username}" if user.username else "Yok"
        now_time = datetime.now().strftime("%H:%M:%S (%d.%m.%Y)")

        _pending_users[(chat_id, user_id)] = {
            "name": user_name,
            "username": username,
            "chat_title": chat_title,
        }

        # 1. Immediately restrict write permissions until admin approves
        try:
            await bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=user_id,
                permissions=MUTE_PERMISSIONS,
            )
        except TelegramAPIError as e:
            logger.warning("Gatekeeper restrict failed for user %s: %s", user_id, e)

        # 2. Silently delete the default Telegram 'joined group' service message (no group spam)
        try:
            await message.delete()
        except Exception:
            pass

        # 3. Notify admins ONLY in private DM (NO message in group chat)
        admin_dm_text = (
            "🔔 <b>Yeni Gruba Katılma İsteği!</b>\n\n"
            f"💬 <b>Grup:</b> {html.escape(chat_title)}\n"
            f"👤 <b>Kullanıcı:</b> {html.escape(user_name)} ({username})\n"
            f"🆔 <b>Kullanıcı ID:</b> <code>{user_id}</code>\n"
            f"⏰ <b>Giriş Saati:</b> {now_time}\n\n"
            "<i>Kullanıcı henüz grupta mesaj yazamaz. Onaylamak veya gruptan çıkarmak için butonları kullanın:</i>"
        )
        keyboard = _create_action_keyboard(chat_id, user_id)

        try:
            admins = await bot.get_chat_administrators(chat_id)
            for adm in admins:
                if adm.user.is_bot:
                    continue
                try:
                    await bot.send_message(adm.user.id, admin_dm_text, reply_markup=keyboard, parse_mode="HTML")
                except Exception:
                    pass
        except Exception:
            pass

        # 4. Notify user in private DM that approval is pending
        user_wait_text = (
            f"👋 <b>Merhaba {html.escape(user_name)}!</b>\n\n"
            f"⏳ <b>{html.escape(chat_title)}</b> grubuna katılım isteğiniz alındı.\n"
            "Şu anda yöneticilerin onayı bekleniyor. Yöneticilerden biri onayladığında mesaj yazma yetkiniz açılacaktır. Lütfen bekleyin! ✨"
        )
        await _notify_user(bot, user_id, user_wait_text)


# ============================================================================
# 3. Callback Handler: Only group admins can Approve or Decline via DM
# ============================================================================
@router.callback_query(F.data.startswith(("gatekeeper:", "joinreq:")))
async def on_gatekeeper_action(callback: CallbackQuery, bot: Bot) -> None:
    """Handle admin pressing Approve or Decline button in their private DM."""
    parts = callback.data.split(":")
    if len(parts) != 4:
        await callback.answer("Geçersiz istek.")
        return

    _, action, chat_id_str, user_id_str = parts
    try:
        chat_id = int(chat_id_str)
        target_id = int(user_id_str)
    except ValueError:
        await callback.answer("Hatalı parametre.")
        return

    admin = callback.from_user
    if not admin:
        return

    # Check that the person clicking is an admin of the group
    if not await _is_admin(bot, chat_id, admin.id):
        await callback.answer(
            "❌ Bu işlemi yalnızca grup yöneticileri yapabilir! Yetkiniz bulunmuyor.",
            show_alert=True,
        )
        return

    req_info = _pending_users.get((chat_id, target_id), {})
    target_name = req_info.get("name", "Kullanıcı")
    target_username = req_info.get("username", "Yok")
    chat_title = req_info.get("chat_title")

    if not chat_title:
        try:
            chat = await bot.get_chat(chat_id)
            chat_title = chat.title or str(chat_id)
        except Exception:
            chat_title = str(chat_id)

    admin_name = admin.full_name or "Yönetici"
    admin_username = f"@{admin.username}" if admin.username else str(admin.id)
    now_time = datetime.now().strftime("%H:%M:%S (%d.%m.%Y)")

    if action == "approve":
        # 1. Try approving Telegram native join request (if applicable)
        try:
            await bot.approve_chat_join_request(chat_id=chat_id, user_id=target_id)
        except Exception:
            pass

        # 2. Lift restriction in group (grant full write permissions)
        try:
            await bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=target_id,
                permissions=UNMUTE_PERMISSIONS,
            )
        except TelegramAPIError as e:
            logger.debug("Unmute in gatekeeper: %s", e)

        await callback.answer("✅ Katılım isteği onaylandı!")

        # 3. Update the message in this admin's DM
        status_text = (
            "✅ <b>Katılım İsteği Onaylandı!</b>\n\n"
            f"💬 <b>Grup:</b> {html.escape(chat_title)}\n"
            f"👤 <b>Kullanıcı:</b> {html.escape(target_name)} ({target_username}) [<code>{target_id}</code>]\n"
            f"👮 <b>Onaylayan Yönetici:</b> {admin_username} ({html.escape(admin_name)})\n"
            f"⏰ <b>Onay Saati:</b> {now_time}\n\n"
            f"🎉 <i>Kullanıcı gruba kabul edildi ve mesaj yazma yetkisi açıldı.</i>"
        )
        try:
            await callback.message.edit_text(status_text, parse_mode="HTML", reply_markup=None)
        except Exception:
            pass

        # 4. Send private DM to all OTHER group admins
        dm_text = (
            "📢 <b>Grup Katılım Onayı Bildirimi</b>\n\n"
            f"💬 <b>Grup:</b> {html.escape(chat_title)}\n"
            f"👤 <b>Gruba Alınan Kullanıcı:</b> {html.escape(target_name)} ({target_username}) [<code>{target_id}</code>]\n"
            f"👮 <b>İzni Veren Yönetici:</b> {admin_username} ({html.escape(admin_name)})\n"
            f"⏰ <b>İşlem Saati:</b> {now_time}\n\n"
            f"ℹ️ <i>Kullanıcı {admin_username} tarafından onaylanarak gruba kabul edildi.</i>"
        )
        await _notify_other_admins(bot, chat_id, admin.id, dm_text)

        # 5. Send welcome DM to the user in Turkish
        user_welcome_text = (
            f"🎉 <b>Tebrikler {html.escape(target_name)}!</b>\n\n"
            f"✅ <b>{html.escape(chat_title)}</b> grubuna katılım isteğiniz yöneticiler tarafından onaylandı.\n"
            "Artık grupta mesaj yazabilir ve sohbete katılabilirsiniz. Hoş geldiniz! 🚀"
        )
        await _notify_user(bot, target_id, user_welcome_text)

    elif action == "decline":
        # 1. Try declining Telegram native join request (if applicable)
        try:
            await bot.decline_chat_join_request(chat_id=chat_id, user_id=target_id)
        except Exception:
            pass

        # 2. Remove user from group if they entered directly
        try:
            await bot.ban_chat_member(chat_id=chat_id, user_id=target_id)
            await bot.unban_chat_member(chat_id=chat_id, user_id=target_id, only_if_banned=True)
        except TelegramAPIError as e:
            logger.debug("Kick in gatekeeper: %s", e)

        await callback.answer("❌ Katılım isteği reddedildi.")

        # 3. Update the message in this admin's DM
        status_text = (
            "❌ <b>Katılım İsteği Reddedildi!</b>\n\n"
            f"💬 <b>Grup:</b> {html.escape(chat_title)}\n"
            f"👤 <b>Kullanıcı:</b> {html.escape(target_name)} ({target_username}) [<code>{target_id}</code>]\n"
            f"👮 <b>Reddeden Yönetici:</b> {admin_username} ({html.escape(admin_name)})\n"
            f"⏰ <b>Saat:</b> {now_time}\n\n"
            f"🚫 <i>Kullanıcı gruba kabul edilmedi.</i>"
        )
        try:
            await callback.message.edit_text(status_text, parse_mode="HTML", reply_markup=None)
        except Exception:
            pass

        # 4. Send private DM to all OTHER group admins
        dm_text = (
            "🚫 <b>Grup Katılım Reddi Bildirimi</b>\n\n"
            f"💬 <b>Grup:</b> {html.escape(chat_title)}\n"
            f"👤 <b>Reddedilen Kullanıcı:</b> {html.escape(target_name)} ({target_username}) [<code>{target_id}</code>]\n"
            f"👮 <b>Reddeden Yönetici:</b> {admin_username} ({html.escape(admin_name)})\n"
            f"⏰ <b>İşlem Saati:</b> {now_time}\n\n"
            f"ℹ️ <i>Kullanıcının katılımı {admin_username} tarafından reddedildi.</i>"
        )
        await _notify_other_admins(bot, chat_id, admin.id, dm_text)

        # 5. Send rejection DM to the user in Turkish
        user_reject_text = (
            f"❌ <b>Bilgilendirme:</b>\n\n"
            f"<b>{html.escape(chat_title)}</b> grubuna katılım isteğiniz yöneticiler tarafından reddedildi."
        )
        await _notify_user(bot, target_id, user_reject_text)
