"""Handlers package — exports all routers."""

from handlers.start import router as start_router
from handlers.moderation import router as moderation_router
from handlers.ai_chat import router as ai_router
from handlers.admin_notify import notify_admins

# These are imported lazily in bot.py to avoid circular imports
# from handlers.fortune import router as fortune_router
# from handlers.game import router as game_router

__all__ = [
    "start_router",
    "moderation_router",
    "ai_router",
    "notify_admins",
]
