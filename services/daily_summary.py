"""
Daily summary service for Telegram bot — Pure Turkish.

Features:
- APScheduler AsyncIOScheduler integration with CronTrigger
- Scheduled daily summary job for group chats sent to OWNER_ID via DM
- Collects messages, moderation logs, and activity stats per chat
- AIService integration for topic and event synthesis
- Robust error handling and sync/async compatibility
"""

import html
import inspect
import json
import logging
import re
from collections import Counter
from datetime import datetime
from typing import Any, Dict, List, Optional, Set

from aiogram import Bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from config import OWNER_ID, SUMMARY_HOUR, SUMMARY_MINUTE
import database.models as db_models
from database.models import (
    get_message_stats,
    get_today_chat_ids,
    get_today_messages,
    get_today_moderation_logs,
)
from services.ai_service import ai_service

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# HELPERS
# ---------------------------------------------------------------------------

async def _resolve_coro(res: Any) -> Any:
    """Awaits result if it is awaitable, otherwise returns value directly."""
    if inspect.isawaitable(res):
        return await res
    return res


def _parse_ai_summary(summary_raw: Any) -> tuple[str, str]:
    """Extracts topics and events from AIService output.

    Returns:
        tuple[str, str]: (ai_generated_topics, ai_generated_events)
    """
    if isinstance(summary_raw, dict):
        topics = (
            summary_raw.get("topics")
            or summary_raw.get("main_topics")
            or summary_raw.get("ana_konular")
            or summary_raw.get("esas_movzular")
            or "Günün öne çıkan ana konusu bulunamadı."
        )
        events = (
            summary_raw.get("events")
            or summary_raw.get("key_events")
            or summary_raw.get("onemli_olaylar")
            or summary_raw.get("hadiseler")
            or "Önemli bir olay kaydedilmedi."
        )
        return str(topics).strip(), str(events).strip()

    text = str(summary_raw).strip() if summary_raw else ""
    if not text:
        return "Bilgi bulunmuyor.", "Önemli bir olay kaydedilmedi."

    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                topics = (
                    parsed.get("topics")
                    or parsed.get("main_topics")
                    or parsed.get("ana_konular")
                    or "Günün öne çıkan ana konusu bulunamadı."
                )
                events = (
                    parsed.get("events")
                    or parsed.get("key_events")
                    or parsed.get("onemli_olaylar")
                    or "Önemli bir olay kaydedilmedi."
                )
                return str(topics).strip(), str(events).strip()
        except Exception:
            pass

    if "olaylar:" in text.lower() or "hadisələr:" in text.lower():
        parts = re.split(r"(?:⚡\s*)?(?:olaylar|hadisələr)(?:\s*:)?", text, flags=re.IGNORECASE)
        if len(parts) >= 2:
            topics_part = parts[0]
            topics_part = re.sub(
                r"^(?:🔥\s*)?(?:ana konular|əsas mövzular)(?:\s*:)?", "", topics_part, flags=re.IGNORECASE
            ).strip()
            events_part = parts[1].strip()
            return (
                topics_part or "Tartışma konuları kaydedildi.",
                events_part or "Önemli bir olay kaydedilmedi.",
            )

    return text, "Önemli bir olay kaydedilmedi."


async def _get_unique_chat_ids() -> Set[int]:
    """Retrieves all unique chat IDs that had activity today."""
    try:
        chat_ids = await get_today_chat_ids()
        if chat_ids:
            return set(chat_ids)
    except Exception as e:
        logger.error("Failed to query today's chat IDs: %s", e)
    return set()


def _build_top_users_list(stats: Any, messages: List[Any]) -> str:
    """Builds a formatted list of top users from stats or raw messages in Turkish."""
    if isinstance(stats, dict) and "top_users" in stats and stats["top_users"]:
        top = stats["top_users"]
        if isinstance(top, list):
            lines = []
            for item in top:
                if isinstance(item, dict):
                    name = item.get("name") or item.get("username") or f"Kullanıcı #{item.get('user_id')}"
                    cnt = item.get("count") or item.get("messages", 0)
                    lines.append(f"- {name}: {cnt} mesaj")
                elif isinstance(item, str):
                    lines.append(f"- {item}")
            if lines:
                return "\n".join(lines)

    user_counts: Counter = Counter()
    user_names: Dict[Any, str] = {}

    for m in messages:
        uid = None
        uname = None
        if isinstance(m, dict):
            uid = m.get("user_id") or m.get("from_user_id")
            uname = m.get("username") or m.get("full_name") or m.get("first_name")
        elif hasattr(m, "user_id"):
            uid = getattr(m, "user_id", None)
            uname = getattr(m, "username", None) or getattr(m, "full_name", None)

        if uid is not None:
            user_counts[uid] += 1
            if uname:
                user_names[uid] = f"@{uname}" if not str(uname).startswith("@") and " " not in str(uname) else str(uname)

    if not user_counts:
        return "- Bilgi bulunmuyor"

    lines = []
    for uid, count in user_counts.most_common(5):
        name = user_names.get(uid, f"Kullanıcı #{uid}")
        lines.append(f"- {name}: {count} mesaj")

    return "\n".join(lines)


def _format_moderation_details(mod_logs: List[Any]) -> str:
    """Formats moderation logs into readable Turkish lines."""
    if not mod_logs:
        return "Kural ihlali kaydedilmedi."

    lines = []
    for log in mod_logs[:8]:
        if isinstance(log, dict):
            user = log.get("user") or log.get("username") or f"ID:{log.get('user_id', '?')}"
            action = log.get("action") or log.get("type", "Ceza")
            reason = log.get("reason", "Kural ihlali")
            lines.append(f"- {user}: {action} ({reason})")
        elif isinstance(log, (list, tuple)):
            lines.append(f"- {' | '.join(str(x) for x in log)}")
        else:
            lines.append(f"- {str(log)}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CORE DAILY SUMMARY LOGIC
# ---------------------------------------------------------------------------

async def send_daily_summary(bot: Bot) -> None:
    """Executes the daily summary job for all active chats and sends reports to OWNER_ID in Turkish."""
    today_date = datetime.now().strftime("%d.%m.%Y")
    logger.info(f"Starting daily summary generation for date: {today_date}")

    try:
        unique_chat_ids = await _get_unique_chat_ids()

        if not unique_chat_ids:
            logger.info("No active chats with messages found today.")
            return

        for chat_id in unique_chat_ids:
            try:
                messages = await _resolve_coro(get_today_messages(chat_id))
                if not messages:
                    continue

                mod_logs = await _resolve_coro(get_today_moderation_logs(chat_id)) or []
                stats = await _resolve_coro(get_message_stats(chat_id)) or {}

                if isinstance(stats, dict):
                    total = stats.get("total") or stats.get("total_messages") or len(messages)
                    unique_users = stats.get("unique_users") or stats.get("active_users")
                else:
                    total = len(messages)
                    unique_users = None

                if unique_users is None:
                    uids = set()
                    for m in messages:
                        if isinstance(m, dict) and "user_id" in m:
                            uids.add(m["user_id"])
                        elif hasattr(m, "user_id"):
                            uids.add(getattr(m, "user_id"))
                    unique_users = len(uids) if uids else 1

                top_users_list = _build_top_users_list(stats, messages)
                mod_count = len(mod_logs)
                mod_details = _format_moderation_details(mod_logs)

                try:
                    chat_obj = await bot.get_chat(chat_id)
                    chat_title = chat_obj.title or f"Grup #{chat_id}"
                except Exception as ce:
                    logger.warning(f"Failed to fetch chat title for {chat_id}: {ce}")
                    chat_title = f"Grup #{chat_id}"

                try:
                    ai_raw_summary = await _resolve_coro(
                        ai_service.generate_daily_summary(messages, mod_logs)
                    )
                except Exception as ai_err:
                    logger.error(f"Error calling AIService.generate_daily_summary for {chat_id}: {ai_err}")
                    ai_raw_summary = "Yapay zekâ özeti oluşturulurken bir hata meydana geldi."

                ai_generated_topics, ai_generated_events = _parse_ai_summary(ai_raw_summary)

                safe_title = html.escape(chat_title)
                safe_topics = html.escape(ai_generated_topics)
                safe_events = html.escape(ai_generated_events)

                summary_message = (
                    f"📊 <b>Günlük Grup Özeti — {today_date}</b>\n"
                    f"📌 <b>Grup:</b> {safe_title}\n\n"
                    f"📈 <b>İstatistikler:</b>\n"
                    f"- Toplam mesaj: {total}\n"
                    f"- Aktif kullanıcı: {unique_users}\n\n"
                    f"🔥 <b>Ana Konular:</b>\n"
                    f"{safe_topics}\n\n"
                    f"⚡ <b>Önemli Olaylar:</b>\n"
                    f"{safe_events}\n\n"
                    f"👥 <b>En Aktif Üyeler:</b>\n"
                    f"{html.escape(top_users_list)}\n\n"
                    f"🔇 <b>Moderasyon:</b> {mod_count} işlem\n"
                    f"{html.escape(mod_details)}"
                )

                if not OWNER_ID:
                    logger.warning("OWNER_ID is not configured in .env! Cannot send summary.")
                    continue

                try:
                    await bot.send_message(
                        chat_id=OWNER_ID,
                        text=summary_message,
                        parse_mode="HTML",
                    )
                except Exception as send_err:
                    logger.warning("HTML send failed, retrying plain text: %s", send_err)
                    await bot.send_message(
                        chat_id=OWNER_ID,
                        text=summary_message,
                        parse_mode=None,
                    )
                logger.info(f"Daily summary successfully sent to OWNER_ID for chat: {chat_title} ({chat_id})")

            except Exception as chat_err:
                logger.error(f"Error processing daily summary for chat_id {chat_id}: {chat_err}", exc_info=True)

    except Exception as general_err:
        logger.error(f"Unexpected error in send_daily_summary: {general_err}", exc_info=True)


# ---------------------------------------------------------------------------
# SCHEDULER SETUP
# ---------------------------------------------------------------------------

def setup_daily_summary(bot: Bot, scheduler: AsyncIOScheduler) -> None:
    """Registers the daily summary job with APScheduler using CronTrigger."""
    trigger = CronTrigger(
        hour=SUMMARY_HOUR,
        minute=SUMMARY_MINUTE,
    )

    scheduler.add_job(
        send_daily_summary,
        trigger=trigger,
        args=[bot],
        id="daily_group_summary_job",
        name="Daily Group Summary Job",
        replace_existing=True,
    )
    logger.info(
        f"Daily summary job registered successfully for {SUMMARY_HOUR:02d}:{SUMMARY_MINUTE:02d} daily."
    )
