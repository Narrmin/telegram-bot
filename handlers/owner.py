"""
Owner-only handlers — Private tools for the bot owner.
Hidden from /help, /start, and /moderation.
"""

import html
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List

from aiogram import Bot, Router
from aiogram.filters import Command
from aiogram.types import Message

from config import OWNER_ID
from database.db import get_db
from services.ai_service import ai_service

logger = logging.getLogger(__name__)
router = Router(name="owner")

ACTION_EMOJIS = {
    "mute": "🔇 MUTE",
    "unmute": "🔊 UNMUTE",
    "ban": "🚫 BAN",
    "unban": "✅ UNBAN",
    "kick": "👢 KICK",
    "warn": "⚠️ WARN",
    "sensitive_doc_deleted": "🛡️ BELGE SİLİNDİ",
    "video_download": "📹 VİDEO İNDİRİLDİ",
}


def _format_time(iso_str: str) -> str:
    """Convert ISO timestamp to short HH:MM:SS format."""
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%H:%M:%S")
    except Exception:
        return str(iso_str)[:19]


@router.message(Command("log", "logs"))
async def cmd_owner_log(message: Message, bot: Bot) -> None:
    """Secret owner-only command to get a short executive summary and system logs."""
    user = message.from_user
    if not user:
        return

    # Check that caller is the bot owner
    if user.id != OWNER_ID:
        await message.reply("❌ Bu komut yalnızca bot sahibine özeldir.")
        return

    status_msg = await message.reply("⏳ <i>Log kayıtları ve sistem özeti hazırlanıyor...</i>", parse_mode="HTML")

    try:
        db = await get_db()
        today_start = datetime.now().date().isoformat()
        now_str = datetime.now().strftime("%H:%M:%S (%d.%m.%Y)")

        # 1. Moderation counts grouped by action
        mod_counts: Dict[str, int] = {}
        async with db.execute("SELECT action, COUNT(*) as cnt FROM moderation_logs GROUP BY action") as cursor:
            for row in await cursor.fetchall():
                mod_counts[row["action"]] = row["cnt"]

        # 2. Recent moderation entries
        recent_logs: List[dict] = []
        async with db.execute(
            """
            SELECT timestamp, username, user_id, action, reason, executor_username, chat_title
            FROM moderation_logs
            ORDER BY id DESC LIMIT 8
            """
        ) as cursor:
            for row in await cursor.fetchall():
                recent_logs.append(dict(row))

        # 3. Message stats
        async with db.execute("SELECT COUNT(*) as total_msgs, COUNT(DISTINCT user_id) as total_users FROM messages") as cursor:
            row = await cursor.fetchone()
            total_msgs = row["total_msgs"] if row else 0
            total_users = row["total_users"] if row else 0

        async with db.execute(
            "SELECT COUNT(*) as today_msgs, COUNT(DISTINCT user_id) as today_users FROM messages WHERE timestamp >= ?",
            (today_start,)
        ) as cursor:
            row = await cursor.fetchone()
            today_msgs = row["today_msgs"] if row else 0
            today_users = row["today_users"] if row else 0

        # 4. Top active users today
        top_users: List[tuple] = []
        async with db.execute(
            """
            SELECT COALESCE(username, 'Anonim') as uname, COUNT(*) as cnt
            FROM messages
            WHERE timestamp >= ?
            GROUP BY user_id
            ORDER BY cnt DESC LIMIT 5
            """,
            (today_start,)
        ) as cursor:
            for row in await cursor.fetchall():
                top_users.append((row["uname"], row["cnt"]))

        # 5. Recent messages for AI summary
        recent_texts: List[str] = []
        async with db.execute(
            """
            SELECT username, text FROM messages
            WHERE timestamp >= ? AND text IS NOT NULL AND text != ''
            ORDER BY id DESC LIMIT 30
            """,
            (today_start,)
        ) as cursor:
            for row in await cursor.fetchall():
                uname = row["username"] or "Kullanıcı"
                recent_texts.append(f"{uname}: {row['text']}")

        # 6. Generate AI Brief Summary if messages exist
        ai_summary = ""
        if recent_texts and ai_service.configured:
            recent_texts.reverse()
            chat_snippet = "\n".join(recent_texts[-25:])
            prompt = (
                "Aşağıdaki grup mesajlarını incele ve bugüne kadar grupta neler konuşulduğunu, "
                "öne çıkan konuları 2-3 cümlelik çok net, profesyonel bir yönetici özeti olarak yaz.\n\n"
                f"Mesajlar:\n{chat_snippet}"
            )
            try:
                ai_summary = await ai_service.generate(prompt)
            except Exception:
                ai_summary = ""

        if not ai_summary:
            ai_summary = "Grupta henüz özetlenecek yoğunlukta sohbet kaydedilmedi."

        # Format recent logs
        if recent_logs:
            log_lines = []
            for log in recent_logs:
                act = log.get("action", "action")
                tag = ACTION_EMOJIS.get(act, f"⚙️ {act.upper()}")
                time_s = _format_time(log.get("timestamp", ""))
                target = html.escape(str(log.get("username") or f"ID:{log.get('user_id', '')}"))
                reason = html.escape(str(log.get("reason") or "Belirtilmedi"))
                executor = html.escape(str(log.get("executor_username") or "Sistem"))
                if not executor.startswith("@") and executor != "Bot" and executor != "Sistem":
                    executor = f"@{executor}"
                log_lines.append(f"• <code>{time_s}</code> | {tag}: <b>{target}</b>\n  └ <i>Sebep:</i> {reason} (Yetkili: {executor})")
            recent_logs_text = "\n".join(log_lines)
        else:
            recent_logs_text = "<i>Henüz ceza veya moderasyon kaydı bulunmuyor.</i>"

        # Format top users
        if top_users:
            top_lines = [f"• <b>{html.escape(str(u))}</b>: {c} mesaj" for u, c in top_users]
            top_users_text = "\n".join(top_lines)
        else:
            top_users_text = "<i>Bugün henüz mesaj kaydedilmedi.</i>"

        mutes_cnt = mod_counts.get("mute", 0)
        bans_cnt = mod_counts.get("ban", 0)
        kicks_cnt = mod_counts.get("kick", 0)
        warns_cnt = mod_counts.get("warn", 0)
        unmutes_cnt = mod_counts.get("unmute", 0) + mod_counts.get("unban", 0)
        videos_cnt = mod_counts.get("video_download", 0)
        docs_cnt = mod_counts.get("sensitive_doc_deleted", 0)

        report = (
            "👑 <b>BOT SAHİBİ ÖZEL YÖNETİM VE LOG RAPORU</b>\n"
            f"⏰ <b>Rapor Zamanı:</b> {now_str}\n"
            f"👤 <b>Yetkili:</b> Bot Sahibi [<code>{OWNER_ID}</code>]\n\n"
            "📈 <b>MESAJ VE AKTİVİTE VERİLERİ:</b>\n"
            f"• Bugün Atılan Mesaj: <b>{today_msgs}</b> ({today_users} aktif üye)\n"
            f"• Veritabanı Toplam Mesaj: <b>{total_msgs}</b> ({total_users} benzersiz üye)\n\n"
            "🛡️ <b>MODERASYON VE CEZA İSTATİSTİKLERİ:</b>\n"
            f"• 🔇 Susturma (Mute): <b>{mutes_cnt}</b>\n"
            f"• 🚫 Kalıcı Yasak (Ban): <b>{bans_cnt}</b>\n"
            f"• 👢 Gruptan Atma (Kick): <b>{kicks_cnt}</b>\n"
            f"• ⚠️ Resmi Uyarı (Warn): <b>{warns_cnt}</b>\n"
            f"• 🔊 Ceza Kaldırma: <b>{unmutes_cnt}</b>\n"
            f"• 📹 İndirilen Videolar: <b>{videos_cnt}</b>\n"
            f"• 🪪 Silinen Kimlik/Belgeler: <b>{docs_cnt}</b>\n\n"
            "📋 <b>SON GERÇEKLEŞEN MODERASYON İŞLEMLERİ:</b>\n"
            f"{recent_logs_text}\n\n"
            "👥 <b>BUGÜNÜN EN AKTİF ÜYELERİ:</b>\n"
            f"{top_users_text}\n\n"
            "🤖 <b>BUGÜNKÜ SOHBETİN KISA ÖZETİ (AI):</b>\n"
            f"<i>{html.escape(ai_summary)}</i>"
        )

        await status_msg.edit_text(report, parse_mode="HTML")

    except Exception as e:
        logger.error("Error generating owner log report: %s", e, exc_info=True)
        await status_msg.edit_text(f"❌ Rapor oluşturulurken hata meydana geldi: {html.escape(str(e))}")
