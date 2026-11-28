"""
Moderation handler — AI-powered profanity detection in ALL languages.
Mutes offenders for MUTE_DURATION_MINUTES and notifies admins via DM.
"""

import html
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional, Tuple

from aiogram import Bot, F, Router
from aiogram.enums import ChatMemberStatus, ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.filters import Command
from aiogram.types import ChatMemberUpdated, ChatPermissions, Message

from config import MUTE_DURATION_MINUTES
from handlers.admin_notify import notify_admins
from services.ai_service import ai_service

logger = logging.getLogger(__name__)
router = Router(name="moderation")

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

BAN_PERMISSIONS = ChatPermissions(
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
    can_change_info=False,
    can_invite_users=False,
    can_pin_messages=False,
    can_manage_topics=False,
)

# Admin cache: {(chat_id, user_id): (is_admin, timestamp)}
_admin_cache: Dict[Tuple[int, int], Tuple[bool, float]] = {}
_CACHE_TTL = 300  # 5 minutes

# Warning counts: {(chat_id, user_id): count}
_warn_counts: Dict[Tuple[int, int], int] = {}


# Username to ID cache: {username_lowercase: user_id}
_username_cache: Dict[str, int] = {}


async def _parse_target_and_args(
    message: Message,
    bot: Optional[Bot] = None,
) -> tuple[Optional[int], Optional[str], list[str], Optional[str]]:
    """
    Extract target user_id, display name, argument list, and unresolved username if any.
    Supports:
    1. Reply to message
    2. Text mention entity
    3. Numeric User ID: /ban 123456789 sebep
    4. @username mention: /ban @vespera sebep

    Returns:
        (target_id, display_name, args, unresolved_raw_username)
    """
    parts = message.text.split()[1:] if message.text else []

    # 1. Reply to message
    if message.reply_to_message and message.reply_to_message.from_user:
        target = message.reply_to_message.from_user
        name = f"@{target.username}" if target.username else (target.full_name or str(target.id))
        if target.username:
            _username_cache[target.username.lower()] = target.id
            try:
                await record_user(target.id, target.username, target.full_name)
            except Exception:
                pass
        return target.id, name, parts, None

    # 2. Text mention entity (user selected or link without @)
    if message.entities:
        for ent in message.entities:
            if ent.type == "text_mention" and ent.user:
                target = ent.user
                name = f"@{target.username}" if target.username else (target.full_name or str(target.id))
                if target.username:
                    _username_cache[target.username.lower()] = target.id
                    try:
                        await record_user(target.id, target.username, target.full_name)
                    except Exception:
                        pass
                args = parts[1:] if len(parts) > 1 else []
                return target.id, name, args, None

    if parts:
        first = parts[0].strip()

        # 3. Numeric User ID
        if first.isdigit() or (first.startswith("-") and first[1:].isdigit()):
            uid = int(first)
            return uid, f"ID:{uid}", parts[1:], None

        # 4. @username mention (e.g. /ban @vespera sebep or /ban vespera)
        has_mention = first.startswith("@") or (
            message.entities and any(e.type == "mention" for e in message.entities)
        )
        if has_mention:
            raw_username = first
            clean_name = first.lstrip("@").strip().lower()

            # 4a. Check memory cache
            target_id = _username_cache.get(clean_name)

            # 4b. Check database
            if target_id is None:
                try:
                    target_id = await find_user_id_by_username(clean_name)
                except Exception:
                    target_id = None

            # 4c. Check group administrators
            if target_id is None and bot and message.chat.id:
                try:
                    admins = await bot.get_chat_administrators(message.chat.id)
                    for adm in admins:
                        if adm.user.username and adm.user.username.lower() == clean_name:
                            target_id = adm.user.id
                            try:
                                await record_user(target_id, adm.user.username, adm.user.full_name)
                            except Exception:
                                pass
                            break
                except Exception:
                    pass

            if target_id is not None:
                _username_cache[clean_name] = target_id
                display_name = f"@{first.lstrip('@')}"
                return target_id, display_name, parts[1:], None
            else:
                return None, f"@{first.lstrip('@')}", parts[1:], raw_username

    return None, None, parts, None


async def _is_admin(bot: Bot, chat_id: int, user_id: int) -> bool:
    """Check if user is admin/creator, with 5-min cache."""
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


try:
    from database.models import (
        log_moderation_action,
        log_message,
        find_user_id_by_username,
        record_user,
    )
except ImportError:
    async def log_moderation_action(**kwargs):
        pass

    async def log_message(**kwargs):
        pass

    async def find_user_id_by_username(username: str):
        return None

    async def record_user(user_id: int, username=None, full_name=""):
        pass


# ============================================================================
# COMMANDS: /moderation, /unmute, /mute, /ban, /unban, /kick, /warn
# ============================================================================

@router.message(Command("moderation", "admin"))
async def cmd_moderation(message: Message) -> None:
    """Show detailed moderation manual."""
    text = (
        "🛡️ <b>GRUP YÖNETİM & MODERASYON KILAVUZU</b> 🛡️\n\n"
        "Tüm ceza komutları <b>3 farklı şekilde</b> kullanılabilir:\n"
        "1️⃣ <b>Mesaja yanıt vererek (reply):</b> <code>/ban Sebep</code>\n"
        "2️⃣ <b>Kullanıcı adıyla:</b> <code>/ban @kullanici_adi Sebep</code>\n"
        "3️⃣ <b>Kullanıcı ID'si ile:</b> <code>/ban 123456789 Sebep</code>\n\n"
        "🚫 <b>/ban [@kullanıcı / ID] [sebep]</b>\n"
        "└ <i>Kullanıcıyı gruptan atmadan kalıcı olarak yasaklar (yazma engeli).</i>\n"
        "└ Örnek: <code>/ban @vespera Dolandırıcılık</code> veya yanıta <code>/ban Dolandırıcılık</code>\n\n"
        "✅ <b>/unban [@kullanıcı / ID]</b>\n"
        "└ <i>Kullanıcının banını kaldırır, tekrar mesaj yazabilir.</i>\n"
        "└ Örnek: <code>/unban @vespera</code> veya <code>/unban 123456789</code>\n\n"
        "🔇 <b>/mute [@kullanıcı / ID] [dakika] [sebep]</b>\n"
        "└ <i>Kullanıcıyı susturur. Varsayılan süre: 15 dakikadır.</i>\n"
        "└ Örnek: <code>/mute @vespera 30 Reklam</code> veya yanıta <code>/mute 30 Reklam</code>\n\n"
        "🔊 <b>/unmute [@kullanıcı / ID]</b>\n"
        "└ <i>Kullanıcının susturmasını kaldırır.</i>\n"
        "└ Örnek: <code>/unmute @vespera</code> veya yanıta <code>/unmute</code>\n\n"
        "👢 <b>/kick [@kullanıcı / ID] [sebep]</b>\n"
        "└ <i>Kullanıcıyı gruptan atar (tekrar katılabilir).</i>\n"
        "└ Örnek: <code>/kick @vespera Tartışma</code> veya yanıta <code>/kick</code>\n\n"
        "⚠️ <b>/warn [@kullanıcı / ID] [sebep]</b>\n"
        "└ <i>Kullanıcıyı uyarır (3 uyarıda otomatik 1 saat susturulur).</i>\n"
        "└ Örnek: <code>/warn @vespera Saygısızlık</code> veya yanıta <code>/warn</code>\n\n"
        "────────────────────\n"
        "🤖 <b>Otomatik Güvenlik Sistemleri:</b>\n"
        "• <b>Katılım İsteği Onayı:</b> Linkle katılanlar admin onayı bekler, onaylayan yönetici ve saat diğer adminlere DM atılır.\n"
        "• <b>Küfür ve Hakaret Filtresi:</b> Ağır söyüş ve küfürler tespit edilip 15 dk mute atılır.\n"
        "• <b>Video İndirici:</b> 3 dakikadan kısa video linkleri indirilip orijinal mesaj silinir.\n"
        "• <b>Belge Koruması:</b> Kimlik, pasaport, kart fotoğrafları AI ile anında silinir.\n"
        "• <b>Admin Bildirimi:</b> Tüm cezalar yöneticilere özel DM olarak raporlanır."
    )
    await message.reply(text, parse_mode="HTML")


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    Command("unmute"),
)
async def cmd_unmute(message: Message, bot: Bot) -> None:
    """Unmute user."""
    if not message.from_user:
        return
    chat_id = message.chat.id
    admin_id = message.from_user.id

    if not await _is_admin(bot, chat_id, admin_id):
        await message.reply("❌ Bu komutu yalnızca grup yöneticileri kullanabilir.")
        return

    target_id, target_name, args, unresolved = await _parse_target_and_args(message, bot)
    if unresolved:
        await message.reply(
            f"❌ <b>{html.escape(unresolved)}</b> kullanıcısının ID'si bulunamadı.\n\n"
            f"💡 Kullanıcı henüz grupta mesaj yazmamış olabilir.\n"
            f"👉 Kullanıcının bir mesajına <b>yanıt vererek (reply)</b> veya "
            f"sayısal <b>ID'si</b> ile tekrar deneyin.",
            parse_mode="HTML",
        )
        return

    if not target_id:
        await message.reply(
            "💡 <b>Kullanım:</b>\n"
            "• Mesaja <b>yanıtlayarak:</b> <code>/unmute</code>\n"
            "• Kullanıcı adıyla: <code>/unmute @kullanici_adi</code>\n"
            "• Kullanıcı ID ile: <code>/unmute 123456789</code>",
            parse_mode="HTML",
        )
        return

    reason = " ".join(args).strip() or "Yönetici tarafından susturma kaldırıldı"
    now_str = datetime.now(timezone.utc).isoformat()
    admin_name = message.from_user.username or message.from_user.full_name or str(admin_id)

    try:
        await bot.restrict_chat_member(
            chat_id=chat_id,
            user_id=target_id,
            permissions=UNMUTE_PERMISSIONS,
        )
    except TelegramAPIError as e:
        logger.warning("Unmute failed for user %s: %s", target_id, e)
        await message.reply(f"❌ İşlem başarısız oldu: {html.escape(str(e))}")
        return

    safe_target = html.escape(target_name)
    await message.reply(
        f"🔊 <b>{safe_target}</b> kullanıcısının susturulması kaldırıldı! Artık grupta mesaj yazabilir. ✅",
        parse_mode="HTML",
    )

    await log_moderation_action(
        user_id=target_id,
        username=target_name,
        chat_id=chat_id,
        chat_title=message.chat.title or "",
        action="unmute",
        reason=reason,
        executor_id=admin_id,
        executor_username=admin_name,
        executor_type="admin",
        timestamp=now_str,
    )

    await notify_admins(bot, chat_id, {
        "timestamp": now_str,
        "user_id": target_id,
        "username": target_name,
        "action": "Susturma Kaldırıldı (Unmute)",
        "executor": f"@{admin_name}" if not admin_name.startswith("@") else admin_name,
        "reason": reason,
        "chat_title": message.chat.title or str(chat_id),
        "duration": "0",
    })


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    Command("mute"),
)
async def cmd_mute(message: Message, bot: Bot) -> None:
    """Mute user."""
    if not message.from_user:
        return
    chat_id = message.chat.id
    admin_id = message.from_user.id

    if not await _is_admin(bot, chat_id, admin_id):
        await message.reply("❌ Bu komutu yalnızca grup yöneticileri kullanabilir.")
        return

    target_id, target_name, args, unresolved = await _parse_target_and_args(message, bot)
    if unresolved:
        await message.reply(
            f"❌ <b>{html.escape(unresolved)}</b> kullanıcısının ID'si bulunamadı.\n\n"
            f"💡 Kullanıcı henüz grupta mesaj yazmamış olabilir.\n"
            f"👉 Kullanıcının bir mesajına <b>yanıt vererek (reply)</b> veya "
            f"sayısal <b>ID'si</b> ile tekrar deneyin.",
            parse_mode="HTML",
        )
        return

    if not target_id:
        await message.reply(
            "💡 <b>Kullanım:</b>\n"
            "• Mesaja <b>yanıtlayarak:</b> <code>/mute [dakika] [sebep]</code>\n"
            "• Kullanıcı adıyla: <code>/mute @kullanici_adi [dakika] [sebep]</code>\n"
            "• Kullanıcı ID ile: <code>/mute 123456789 [dakika] [sebep]</code>\n\n"
            "Örnek: <code>/mute @vespera 30 Reklam yapma</code>",
            parse_mode="HTML",
        )
        return

    if await _is_admin(bot, chat_id, target_id):
        await message.reply("⚠️ Yöneticiler üzerinde susturma uygulanamaz.")
        return

    duration = MUTE_DURATION_MINUTES
    reason_words = []
    if args:
        if args[0].isdigit():
            duration = max(1, int(args[0]))
            reason_words = args[1:]
        else:
            reason_words = args

    reason = " ".join(reason_words).strip() or "Yönetici tarafından manuel susturma"
    now_str = datetime.now(timezone.utc).isoformat()
    admin_name = message.from_user.username or message.from_user.full_name or str(admin_id)
    until = datetime.now(timezone.utc) + timedelta(minutes=duration)

    try:
        await bot.restrict_chat_member(
            chat_id=chat_id,
            user_id=target_id,
            permissions=MUTE_PERMISSIONS,
            until_date=until,
        )
    except TelegramAPIError as e:
        logger.warning("Mute failed for user %s: %s", target_id, e)
        await message.reply(f"❌ İşlem başarısız oldu: {html.escape(str(e))}")
        return

    if message.reply_to_message:
        try:
            await message.reply_to_message.delete()
        except Exception:
            pass

    safe_target = html.escape(target_name)
    safe_reason = html.escape(reason)
    await message.reply(
        f"🔇 <b>{safe_target}</b> kullanıcısı <b>{duration} dakika</b> susturuldu!\n"
        f"📝 <b>Sebep:</b> {safe_reason}",
        parse_mode="HTML",
    )

    await log_moderation_action(
        user_id=target_id,
        username=target_name,
        chat_id=chat_id,
        chat_title=message.chat.title or "",
        action="mute",
        reason=reason,
        executor_id=admin_id,
        executor_username=admin_name,
        executor_type="admin",
        duration_minutes=duration,
        timestamp=now_str,
    )

    await notify_admins(bot, chat_id, {
        "timestamp": now_str,
        "user_id": target_id,
        "username": target_name,
        "action": f"Susturuldu ({duration} dk)",
        "executor": f"@{admin_name}" if not admin_name.startswith("@") else admin_name,
        "reason": reason,
        "chat_title": message.chat.title or str(chat_id),
        "duration": duration,
    })


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    Command("ban"),
)
async def cmd_ban(message: Message, bot: Bot) -> None:
    """Ban user from group."""
    if not message.from_user:
        return
    chat_id = message.chat.id
    admin_id = message.from_user.id

    if not await _is_admin(bot, chat_id, admin_id):
        await message.reply("❌ Bu komutu yalnızca grup yöneticileri kullanabilir.")
        return

    target_id, target_name, args, unresolved = await _parse_target_and_args(message, bot)
    if unresolved:
        await message.reply(
            f"❌ <b>{html.escape(unresolved)}</b> kullanıcısının ID'si bulunamadı.\n\n"
            f"💡 Kullanıcı henüz grupta mesaj yazmamış olabilir.\n"
            f"👉 Kullanıcının bir mesajına <b>yanıt vererek (reply)</b> veya "
            f"sayısal <b>ID'si</b> ile tekrar deneyin.",
            parse_mode="HTML",
        )
        return

    if not target_id:
        await message.reply(
            "💡 <b>Kullanım:</b>\n"
            "• Mesaja <b>yanıtlayarak:</b> <code>/ban [sebep]</code>\n"
            "• Kullanıcı adıyla: <code>/ban @kullanici_adi [sebep]</code>\n"
            "• Kullanıcı ID ile: <code>/ban 123456789 [sebep]</code>\n\n"
            "Örnek: <code>/ban @vespera Dolandırıcılık / Spam</code>",
            parse_mode="HTML",
        )
        return

    if await _is_admin(bot, chat_id, target_id):
        await message.reply("⚠️ Yöneticiler gruptan yasaklanamaz.")
        return

    reason = " ".join(args).strip() or "Yönetici tarafından yasaklandı (Ban)"
    now_str = datetime.now(timezone.utc).isoformat()
    admin_name = message.from_user.username or message.from_user.full_name or str(admin_id)

    try:
        await bot.restrict_chat_member(
            chat_id=chat_id,
            user_id=target_id,
            permissions=BAN_PERMISSIONS,
        )
    except TelegramAPIError as e:
        logger.warning("Ban (restrict) failed for user %s: %s", target_id, e)
        await message.reply(f"❌ İşlem başarısız oldu: {html.escape(str(e))}")
        return

    if message.reply_to_message:
        try:
            await message.reply_to_message.delete()
        except Exception:
            pass

    safe_target = html.escape(target_name)
    safe_reason = html.escape(reason)
    await message.reply(
        f"🚫 <b>{safe_target}</b> gruptan atılmadan süresiz olarak yasaklandı (BAN)!\n"
        f"📝 <b>Sebep:</b> {safe_reason}",
        parse_mode="HTML",
    )

    await log_moderation_action(
        user_id=target_id,
        username=target_name,
        chat_id=chat_id,
        chat_title=message.chat.title or "",
        action="ban",
        reason=reason,
        executor_id=admin_id,
        executor_username=admin_name,
        executor_type="admin",
        timestamp=now_str,
    )

    await notify_admins(bot, chat_id, {
        "timestamp": now_str,
        "user_id": target_id,
        "username": target_name,
        "action": "Kalıcı Yasaklama (Gruptan Atılmadan)",
        "executor": f"@{admin_name}" if not admin_name.startswith("@") else admin_name,
        "reason": reason,
        "chat_title": message.chat.title or str(chat_id),
        "duration": "Süresiz",
    })


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    Command("unban"),
)
async def cmd_unban(message: Message, bot: Bot) -> None:
    """Unban user."""
    if not message.from_user:
        return
    chat_id = message.chat.id
    admin_id = message.from_user.id

    if not await _is_admin(bot, chat_id, admin_id):
        await message.reply("❌ Bu komutu yalnızca grup yöneticileri kullanabilir.")
        return

    target_id, target_name, args, unresolved = await _parse_target_and_args(message, bot)
    if unresolved:
        await message.reply(
            f"❌ <b>{html.escape(unresolved)}</b> kullanıcısının ID'si bulunamadı.\n\n"
            f"👉 Sayısal <b>kullanıcı ID'sini</b> belirterek tekrar deneyin: <code>/unban 123456789</code>",
            parse_mode="HTML",
        )
        return

    if not target_id:
        await message.reply(
            "💡 <b>Kullanım:</b>\n"
            "• Mesaja <b>yanıtlayarak:</b> <code>/unban</code>\n"
            "• Kullanıcı adıyla: <code>/unban @kullanici_adi</code>\n"
            "• Kullanıcı ID ile: <code>/unban 123456789</code>\n\n"
            "Örnek: <code>/unban @vespera</code>",
            parse_mode="HTML",
        )
        return

    now_str = datetime.now(timezone.utc).isoformat()
    admin_name = message.from_user.username or message.from_user.full_name or str(admin_id)

    unrestricted = False
    try:
        await bot.restrict_chat_member(
            chat_id=chat_id,
            user_id=target_id,
            permissions=UNMUTE_PERMISSIONS,
        )
        unrestricted = True
    except TelegramAPIError as e:
        logger.debug("Unrestrict in unban: %s", e)

    try:
        await bot.unban_chat_member(chat_id=chat_id, user_id=target_id, only_if_banned=True)
        unrestricted = True
    except TelegramAPIError as e:
        logger.debug("Unban in unban: %s", e)

    if not unrestricted:
        await message.reply("❌ İşlem başarısız oldu veya kullanıcı bulunamadı.")
        return

    safe_target = html.escape(target_name)
    await message.reply(
        f"✅ <b>{safe_target}</b> kullanıcısının yasağı kaldırıldı! Artık grupta mesaj yazabilir.",
        parse_mode="HTML",
    )

    await log_moderation_action(
        user_id=target_id,
        username=target_name,
        chat_id=chat_id,
        chat_title=message.chat.title or "",
        action="unban",
        reason="Yönetici tarafından ban kaldırıldı",
        executor_id=admin_id,
        executor_username=admin_name,
        executor_type="admin",
        timestamp=now_str,
    )


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    Command("kick"),
)
async def cmd_kick(message: Message, bot: Bot) -> None:
    """Kick user from group."""
    if not message.from_user:
        return
    chat_id = message.chat.id
    admin_id = message.from_user.id

    if not await _is_admin(bot, chat_id, admin_id):
        await message.reply("❌ Bu komutu yalnızca grup yöneticileri kullanabilir.")
        return

    target_id, target_name, args, unresolved = await _parse_target_and_args(message, bot)
    if unresolved:
        await message.reply(
            f"❌ <b>{html.escape(unresolved)}</b> kullanıcısının ID'si bulunamadı.\n\n"
            f"👉 Kullanıcının bir mesajına <b>yanıt vererek (reply)</b> veya "
            f"sayısal <b>ID'si</b> ile tekrar deneyin.",
            parse_mode="HTML",
        )
        return

    if not target_id:
        await message.reply(
            "💡 <b>Kullanım:</b>\n"
            "• Mesaja <b>yanıtlayarak:</b> <code>/kick [sebep]</code>\n"
            "• Kullanıcı adıyla: <code>/kick @kullanici_adi [sebep]</code>\n"
            "• Kullanıcı ID ile: <code>/kick 123456789 [sebep]</code>\n\n"
            "Örnek: <code>/kick @vespera Reklam</code>",
            parse_mode="HTML",
        )
        return

    if await _is_admin(bot, chat_id, target_id):
        await message.reply("⚠️ Yöneticiler gruptan atılamaz.")
        return

    reason = " ".join(args).strip() or "Yönetici tarafından gruptan atıldı (Kick)"
    now_str = datetime.now(timezone.utc).isoformat()
    admin_name = message.from_user.username or message.from_user.full_name or str(admin_id)

    try:
        await bot.ban_chat_member(chat_id=chat_id, user_id=target_id)
        await bot.unban_chat_member(chat_id=chat_id, user_id=target_id, only_if_banned=True)
    except TelegramAPIError as e:
        logger.warning("Kick failed for user %s: %s", target_id, e)
        await message.reply(f"❌ İşlem başarısız oldu: {html.escape(str(e))}")
        return

    if message.reply_to_message:
        try:
            await message.reply_to_message.delete()
        except Exception:
            pass

    safe_target = html.escape(target_name)
    safe_reason = html.escape(reason)
    await message.reply(
        f"👢 <b>{safe_target}</b> gruptan atıldı (Kick)!\n"
        f"📝 <b>Sebep:</b> {safe_reason}",
        parse_mode="HTML",
    )

    await log_moderation_action(
        user_id=target_id,
        username=target_name,
        chat_id=chat_id,
        chat_title=message.chat.title or "",
        action="kick",
        reason=reason,
        executor_id=admin_id,
        executor_username=admin_name,
        executor_type="admin",
        timestamp=now_str,
    )

    await notify_admins(bot, chat_id, {
        "timestamp": now_str,
        "user_id": target_id,
        "username": target_name,
        "action": "Gruptan Atıldı (Kick)",
        "executor": f"@{admin_name}" if not admin_name.startswith("@") else admin_name,
        "reason": reason,
        "chat_title": message.chat.title or str(chat_id),
        "duration": "Kick",
    })


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    Command("warn"),
)
async def cmd_warn(message: Message, bot: Bot) -> None:
    """Warn a user (auto-mute for 1 hour on 3 warnings)."""
    if not message.from_user:
        return
    chat_id = message.chat.id
    admin_id = message.from_user.id

    if not await _is_admin(bot, chat_id, admin_id):
        await message.reply("❌ Bu komutu yalnızca grup yöneticileri kullanabilir.")
        return

    target_id, target_name, args, unresolved = await _parse_target_and_args(message, bot)
    if unresolved:
        await message.reply(
            f"❌ <b>{html.escape(unresolved)}</b> kullanıcısının ID'si bulunamadı.\n\n"
            f"💡 Kullanıcı henüz grupta mesaj yazmamış olabilir.\n"
            f"👉 Kullanıcının bir mesajına <b>yanıt vererek (reply)</b> veya "
            f"sayısal <b>ID'si</b> ile tekrar deneyin.",
            parse_mode="HTML",
        )
        return

    if not target_id:
        await message.reply(
            "💡 <b>Kullanım:</b>\n"
            "• Mesaja <b>yanıtlayarak:</b> <code>/warn [sebep]</code>\n"
            "• Kullanıcı adıyla: <code>/warn @kullanici_adi [sebep]</code>\n"
            "• Kullanıcı ID ile: <code>/warn 123456789 [sebep]</code>\n\n"
            "Örnek: <code>/warn @vespera Uygunsuz üslup</code>",
            parse_mode="HTML",
        )
        return

    if await _is_admin(bot, chat_id, target_id):
        await message.reply("⚠️ Yöneticilere uyarı verilemez.")
        return

    reason = " ".join(args).strip() or "Kural ihlali"
    key = (chat_id, target_id)
    count = _warn_counts.get(key, 0) + 1
    _warn_counts[key] = count
    now_str = datetime.now(timezone.utc).isoformat()
    admin_name = message.from_user.username or message.from_user.full_name or str(admin_id)

    safe_target = html.escape(target_name)
    safe_reason = html.escape(reason)

    if count >= 3:
        _warn_counts[key] = 0
        until = datetime.now(timezone.utc) + timedelta(minutes=60)
        try:
            await bot.restrict_chat_member(
                chat_id=chat_id,
                user_id=target_id,
                permissions=MUTE_PERMISSIONS,
                until_date=until,
            )
        except Exception:
            pass

        await message.reply(
            f"🚨 <b>{safe_target}</b> 3 kez uyarıldığı için <b>1 saat susturuldu!</b>\n"
            f"📝 <b>Son Sebep:</b> {safe_reason}",
            parse_mode="HTML",
        )
        action_name = "3 Uyarı Sonrası Mute (1 saat)"
    else:
        await message.reply(
            f"⚠️ <b>{safe_target}</b> resmi uyarı aldı! [<b>{count}/3</b>]\n"
            f"📝 <b>Sebep:</b> {safe_reason}",
            parse_mode="HTML",
        )
        action_name = f"Uyarı ({count}/3)"

    await log_moderation_action(
        user_id=target_id,
        username=target_name,
        chat_id=chat_id,
        chat_title=message.chat.title or "",
        action="warn",
        reason=f"[{count}/3] {reason}",
        executor_id=admin_id,
        executor_username=admin_name,
        executor_type="admin",
        timestamp=now_str,
    )

    await notify_admins(bot, chat_id, {
        "timestamp": now_str,
        "user_id": target_id,
        "username": target_name,
        "action": action_name,
        "executor": f"@{admin_name}" if not admin_name.startswith("@") else admin_name,
        "reason": reason,
        "chat_title": message.chat.title or str(chat_id),
        "duration": "1 saat" if count >= 3 else "Uyarı",
    })


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    F.text,
)
async def handle_group_message(message: Message, bot: Bot) -> None:
    """Check every group text message for profanity using AI."""
    if not message.from_user:
        return
    if message.from_user.is_bot:
        return
    if not message.text:
        return
    # Skip commands
    if message.text.startswith("/"):
        return

    user_id = message.from_user.id
    chat_id = message.chat.id

    # AI & heuristic profanity check
    is_profane = await ai_service.check_profanity(message.text)

    if is_profane:
        # Check if user is admin
        if await _is_admin(bot, chat_id, user_id):
            await message.reply(
                "⚠️ <b>Uygunsuz ifade tespit edildi!</b>\n"
                "Telegram kuralları gereği grup yöneticileri ve kurucu bot tarafından susturulamaz (mute atılamaz). "
                "Filtreyi test etmek için lütfen yönetici olmayan bir kullanıcı hesabıyla deneyin.",
                parse_mode="HTML",
            )
            await _log_msg(message)
            return

        await _punish_user(message, bot)
    else:
        await _log_msg(message)


async def _punish_user(message: Message, bot: Bot) -> None:
    """Delete message, mute user, warn group, log, notify admins."""
    user = message.from_user
    chat_id = message.chat.id
    user_id = user.id
    username = user.username or user.full_name or str(user_id)
    user_mention = user.mention_html()

    # 1. Delete the offending message
    try:
        await message.delete()
    except TelegramAPIError as e:
        logger.warning("Cannot delete message: %s", e)

    # 2. Mute user
    until = datetime.now(timezone.utc) + timedelta(minutes=MUTE_DURATION_MINUTES)
    try:
        await bot.restrict_chat_member(
            chat_id=chat_id,
            user_id=user_id,
            permissions=MUTE_PERMISSIONS,
            until_date=until,
        )
    except TelegramAPIError as e:
        logger.warning("Cannot mute user %s: %s", user_id, e)
        try:
            await bot.send_message(
                chat_id,
                f"⚠️ {user_mention} uygunsuz ifade kullandı ancak botun kullanıcıyı susturma (mute) yetkisi yok.\n"
                f"Lütfen botun grupta <b>Kullanıcıları Kısıtla (Restrict Users)</b> yönetici yetkisine sahip olduğundan emin olun.",
                parse_mode="HTML",
            )
        except Exception:
            pass
        return

    # 3. Warn in group
    try:
        await bot.send_message(
            chat_id,
            f"🔇 {user_mention} <b>{MUTE_DURATION_MINUTES} dakika susturuldu.</b>\n"
            f"📝 Sebep: Uygunsuz / küfürlü içerik",
            parse_mode="HTML",
        )
    except TelegramAPIError:
        pass

    # 4. Log to database
    now_str = datetime.now(timezone.utc).isoformat()
    try:
        await log_moderation_action(
            user_id=user_id,
            username=username,
            chat_id=chat_id,
            chat_title=message.chat.title or "",
            action="mute",
            reason="AI tarafından tespit edilen küfür/hakaret",
            executor_id=0,
            executor_username="Bot",
            executor_type="bot",
            duration_minutes=MUTE_DURATION_MINUTES,
            timestamp=now_str,
        )
    except Exception as e:
        logger.warning("DB log error: %s", e)

    # 5. Notify admins via DM
    try:
        await notify_admins(bot, chat_id, {
            "timestamp": now_str,
            "user_id": user_id,
            "username": username,
            "action": "Mute",
            "executor": "Bot (AI Filtresi)",
            "reason": "Küfür / hakaret (AI tespiti)",
            "chat_title": message.chat.title or str(chat_id),
            "duration": MUTE_DURATION_MINUTES,
        })
    except Exception as e:
        logger.warning("Admin notify error: %s", e)


async def _log_msg(message: Message) -> None:
    """Log a clean message for daily summary."""
    try:
        await log_message(
            user_id=message.from_user.id,
            username=message.from_user.username or message.from_user.full_name or "",
            chat_id=message.chat.id,
            chat_title=message.chat.title or "",
            text=message.text or "",
            timestamp=datetime.now(timezone.utc).isoformat(),
        )
    except Exception:
        pass


@router.chat_member()
async def on_chat_member_updated(event: ChatMemberUpdated, bot: Bot) -> None:
    """Detect when admin manually restricts a user."""
    if not event.new_chat_member or not event.old_chat_member:
        return

    old = event.old_chat_member
    new = event.new_chat_member

    # Detect restriction (was member, now restricted)
    was_member = old.status in (ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR)
    now_restricted = new.status == ChatMemberStatus.RESTRICTED

    if was_member and now_restricted and event.from_user:
        executor = event.from_user
        target = new.user

        # Ignore actions executed by bots (prevents duplicate logs/alerts when this bot mutes someone)
        if executor.is_bot:
            return

        now_str = datetime.now(timezone.utc).isoformat()
        try:
            await log_moderation_action(
                user_id=target.id,
                username=target.username or target.full_name or str(target.id),
                chat_id=event.chat.id,
                chat_title=event.chat.title or "",
                action="mute",
                reason="Admin tarafından kısıtlama",
                executor_id=executor.id,
                executor_username=executor.username or executor.full_name or "",
                executor_type="admin",
                timestamp=now_str,
            )
        except Exception:
            pass

        try:
            await notify_admins(bot, event.chat.id, {
                "timestamp": now_str,
                "user_id": target.id,
                "username": target.username or target.full_name or str(target.id),
                "action": "Kısıtlama (Mute)",
                "executor": f"@{executor.username}" if executor.username else executor.full_name,
                "reason": "Admin tarafından manuel kısıtlama",
                "chat_title": event.chat.title or str(event.chat.id),
                "duration": "Belirsiz",
            })
        except Exception:
            pass

        # Invalidate cache
        _admin_cache.pop((event.chat.id, target.id), None)
