"""
Link video downloader handler.
Downloads videos from links (YouTube, TikTok, Instagram, Twitter, etc.)
if duration < 3 minutes, sends to group, deletes original message.
All actions are logged.
"""

import asyncio
import html
import logging
import os
import re
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction, ChatType
from aiogram.exceptions import TelegramAPIError
from aiogram.types import FSInputFile, Message

logger = logging.getLogger(__name__)
router = Router(name="link_downloader")

# URL pattern to detect video links
URL_PATTERN = re.compile(
    r'https?://(?:www\.)?'
    r'(?:'
    r'(?:youtube\.com/(?:watch\?v=|shorts/)|youtu\.be/)'  # YouTube
    r'|(?:tiktok\.com/|vm\.tiktok\.com/)'                  # TikTok
    r'|(?:instagram\.com/(?:reel|p)/)'                      # Instagram
    r'|(?:twitter\.com|x\.com)/.+/status/'                  # Twitter/X
    r'|(?:facebook\.com/.+/videos/|fb\.watch/)'             # Facebook
    r'|(?:vimeo\.com/)'                                     # Vimeo
    r'|(?:reddit\.com/.+/comments/)'                        # Reddit
    r'|(?:dailymotion\.com/video/)'                         # Dailymotion
    r')'
    r'[^\s<>\"\']+'
)

MAX_DURATION = 180  # 3 minutes in seconds
MAX_FILE_SIZE = 49 * 1024 * 1024  # 49 MB (Telegram limit is 50MB)

# Database logging
try:
    from database.models import log_moderation_action
except ImportError:
    async def log_moderation_action(**kwargs):
        pass

try:
    from config import OWNER_ID
except ImportError:
    OWNER_ID = 0


async def _get_video_info(url: str) -> Optional[dict]:
    """Get video metadata using yt-dlp without downloading."""
    try:
        import yt_dlp
    except ImportError:
        logger.error("yt-dlp is not installed!")
        return None

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "no_color": True,
    }

    def _extract():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(url, download=False)

    try:
        info = await asyncio.to_thread(_extract)
        return info
    except Exception as e:
        logger.warning("yt-dlp info extraction failed for %s: %s", url, e)
        return None


async def _download_video(url: str, output_dir: str) -> Optional[str]:
    """Download video using yt-dlp. Returns path to downloaded file."""
    try:
        import yt_dlp
    except ImportError:
        return None

    output_template = os.path.join(output_dir, "%(id)s.%(ext)s")
    has_ffmpeg = shutil.which("ffmpeg") is not None

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "no_color": True,
        "outtmpl": output_template,
        "format": "best[ext=mp4][filesize<50M]/best[filesize<50M]/best",
    }

    if has_ffmpeg:
        ydl_opts["merge_output_format"] = "mp4"
        ydl_opts["postprocessors"] = [
            {
                "key": "FFmpegVideoConvertor",
                "preferedformat": "mp4",
            }
        ]

    def _download():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(url, download=True)
            # Find the downloaded file
            if info:
                filename = ydl.prepare_filename(info)
                # yt-dlp may change extension after postprocessing
                base = os.path.splitext(filename)[0]
                for ext in [".mp4", ".webm", ".mkv", ".avi", ".mov"]:
                    candidate = base + ext
                    if os.path.exists(candidate):
                        return candidate
                if os.path.exists(filename):
                    return filename
            return None

    try:
        filepath = await asyncio.to_thread(_download)
        return filepath
    except Exception as e:
        logger.error("yt-dlp download failed for %s: %s", url, e)
        return None


@router.message(
    F.chat.type.in_({ChatType.GROUP, ChatType.SUPERGROUP}),
    F.text.regexp(URL_PATTERN),
)
async def handle_video_link(message: Message, bot: Bot) -> None:
    """Detect video links, download if < 3 min, send and delete original."""
    if not message.text or not message.from_user:
        return

    # Find all video URLs in the message
    urls = URL_PATTERN.findall(message.text)
    if not urls:
        return

    user = message.from_user
    chat_id = message.chat.id
    username = user.username or user.full_name or str(user.id)
    now_str = datetime.now(timezone.utc).isoformat()

    for url in urls:
        try:
            # 1. Get video info
            info = await _get_video_info(url)
            if not info:
                logger.info("Could not get info for URL: %s", url)
                continue

            duration = info.get("duration") or 0
            title = info.get("title", "Video")

            # 2. Check duration
            if duration > MAX_DURATION:
                logger.info(
                    "Video too long (%ds > %ds), skipping: %s",
                    duration, MAX_DURATION, url,
                )
                continue

            # 3. Show typing indicator
            try:
                await bot.send_chat_action(chat_id, ChatAction.UPLOAD_VIDEO)
            except Exception:
                pass

            # 4. Download video
            with tempfile.TemporaryDirectory() as tmp_dir:
                filepath = await _download_video(url, tmp_dir)
                if not filepath or not os.path.exists(filepath):
                    logger.warning("Download failed or file not found: %s", url)
                    continue

                file_size = os.path.getsize(filepath)
                if file_size > MAX_FILE_SIZE:
                    logger.info("File too large (%d bytes), skipping: %s", file_size, url)
                    continue

                # 5. Send video to group
                duration_min = int(duration // 60)
                duration_sec = int(duration % 60)
                safe_title = html.escape(str(title)[:250])
                caption = (
                    f"📹 <b>{safe_title}</b>\n"
                    f"⏱ {duration_min}:{duration_sec:02d}\n"
                    f"👤 Paylaşan: {user.mention_html()}"
                )

                video_file = FSInputFile(filepath, filename=os.path.basename(filepath))
                try:
                    await bot.send_video(
                        chat_id=chat_id,
                        video=video_file,
                        caption=caption,
                        duration=int(duration),
                        parse_mode="HTML",
                    )
                except Exception as send_err:
                    logger.warning("Failed to send video with HTML caption (%s), trying plain text", send_err)
                    plain_caption = f"📹 {title[:250]}\n⏱ {duration_min}:{duration_sec:02d}\n👤 Paylaşan: @{username}"
                    await bot.send_video(
                        chat_id=chat_id,
                        video=video_file,
                        caption=plain_caption,
                        duration=int(duration),
                        parse_mode=None,
                    )

            # 6. Delete original message
            try:
                await message.delete()
            except TelegramAPIError as e:
                logger.warning("Cannot delete original message: %s", e)

            # 7. Log the action
            try:
                await log_moderation_action(
                    user_id=user.id,
                    username=username,
                    chat_id=chat_id,
                    chat_title=message.chat.title or "",
                    action="video_download",
                    reason=f"Link video indirildi: {title} ({duration_min}:{duration_sec:02d})",
                    executor_id=0,
                    executor_username="Bot",
                    executor_type="bot",
                    timestamp=now_str,
                )
            except Exception:
                pass

            logger.info(
                "Video downloaded and sent — user=%s chat=%s title=%s duration=%ds url=%s",
                username, chat_id, title, duration, url,
            )

            # Only process first valid video per message
            break

        except Exception as e:
            logger.error("Error processing video link %s: %s", url, e, exc_info=True)
