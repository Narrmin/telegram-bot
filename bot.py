"""
Telegram Bot — Main Entry Point.
Modular architecture with aiogram 3.x, Gemini AI, APScheduler.
Includes automatic network reconnect, UTF-8 logging & robust session management.
"""

import asyncio
import io
import logging
import sys

# Configure UTF-8 encoding for Windows terminal
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8")

import aiohttp
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramNetworkError

from config import BOT_TOKEN, SUMMARY_HOUR, SUMMARY_MINUTE

# Configure logging with UTF-8 support
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
logger = logging.getLogger(__name__)


def create_bot() -> Bot:
    """Create a new Bot instance with custom session parameters."""
    session = AiohttpSession(timeout=60.0)
    return Bot(
        token=BOT_TOKEN,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


async def main() -> None:
    if not BOT_TOKEN:
        logger.error("BOT_TOKEN is not set in .env file!")
        return

    # Create dispatcher
    dp = Dispatcher()

    # --- Register routers (order matters!) ---

    # 1. Start & help
    from handlers.start import router as start_router
    dp.include_router(start_router)

    # 2. AI chat (/ai command)
    from handlers.ai_chat import router as ai_router
    dp.include_router(ai_router)

    # 3. Fortune (/fal)
    try:
        from handlers.fortune import router as fortune_router
        dp.include_router(fortune_router)
        logger.info("Fortune router loaded.")
    except ImportError as e:
        logger.warning("Fortune handler not available: %s", e)

    # 4. Game (/oyun)
    try:
        from handlers.game import router as game_router
        dp.include_router(game_router)
        logger.info("Game router loaded.")
    except ImportError as e:
        logger.warning("Game handler not available: %s", e)

    # 5. Link downloader (video links → download & re-upload)
    try:
        from handlers.link_downloader import router as link_router
        dp.include_router(link_router)
        logger.info("Link downloader router loaded.")
    except ImportError as e:
        logger.warning("Link downloader not available: %s", e)

    # 6. Document/identity protection (photo AI analysis)
    try:
        from handlers.doc_protection import router as doc_router
        dp.include_router(doc_router)
        logger.info("Document protection router loaded.")
    except ImportError as e:
        logger.warning("Document protection not available: %s", e)

    # 7. Group join requests (approval by admin & notify other admins via DM)
    try:
        from handlers.join_requests import router as join_requests_router
        dp.include_router(join_requests_router)
        logger.info("Join requests router loaded.")
    except ImportError as e:
        logger.warning("Join requests handler not available: %s", e)

    # 8. Owner-only hidden commands (/log)
    try:
        from handlers.owner import router as owner_router
        dp.include_router(owner_router)
        logger.info("Owner commands router loaded.")
    except ImportError as e:
        logger.warning("Owner commands not available: %s", e)

    # 9. Moderation LAST — catches all remaining text messages
    from handlers.moderation import router as moderation_router
    dp.include_router(moderation_router)

    # --- Initialize database ---
    try:
        from database.db import init_db
        await init_db()
        logger.info("Database initialized.")
    except ImportError:
        logger.warning("Database module not available.")
    except Exception as e:
        logger.warning("Database init error: %s", e)

    # --- Setup daily summary scheduler ---
    try:
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from services.daily_summary import setup_daily_summary

        scheduler_bot = create_bot()
        scheduler = AsyncIOScheduler()
        setup_daily_summary(scheduler_bot, scheduler)
        scheduler.start()
        logger.info("Daily summary scheduled at %02d:%02d.", SUMMARY_HOUR, SUMMARY_MINUTE)
    except ImportError:
        logger.warning("APScheduler or daily_summary not available.")
    except Exception as e:
        logger.warning("Scheduler setup error: %s", e)

    # --- Start polling loop with auto-reconnect ---
    logger.info("Bot başlatılıyor...")
    while True:
        bot = create_bot()
        try:
            await bot.delete_webhook(drop_pending_updates=True)
            logger.info("Telegram sunucusuna bağlanıldı. Polling aktif...")
            used_updates = list(dp.resolve_used_update_types())
            if "chat_join_request" not in used_updates:
                used_updates.append("chat_join_request")
            await dp.start_polling(
                bot,
                polling_timeout=20,
                allowed_updates=used_updates,
            )
            break
        except (TelegramNetworkError, aiohttp.ClientError, asyncio.TimeoutError) as net_err:
            logger.warning(
                "Ağ bağlantısı koptu (%s). 3 saniye sonra otomatik yeniden bağlanılıyor...",
                net_err,
            )
            await asyncio.sleep(3)
        except (KeyboardInterrupt, SystemExit):
            logger.info("Bot kullanıcı tarafından durduruldu.")
            break
        except Exception as exc:
            logger.error("Beklenmeyen hata: %s. 5 saniye sonra yeniden bağlanılıyor...", exc)
            await asyncio.sleep(5)
        finally:
            try:
                await bot.session.close()
            except Exception:
                pass

    logger.info("Bot tamamen durduruldu.")


if __name__ == "__main__":
    asyncio.run(main())

