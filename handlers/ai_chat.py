"""
/ai command handler — lets users ask AI questions in group chat.
AI responds in whatever language the question was asked in.
"""

import logging

from aiogram import Bot, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command
from aiogram.types import Message

from services.ai_service import ai_service

logger = logging.getLogger(__name__)
router = Router(name="ai_chat")


@router.message(Command("ai"))
async def cmd_ai(message: Message, bot: Bot) -> None:
    """Handle /ai <question> — ask AI anything."""
    if not message.from_user:
        return

    # Extract question text after /ai
    if message.text:
        # Handle both "/ai question" and "/ai@botname question"
        parts = message.text.split(maxsplit=1)
        question = parts[1].strip() if len(parts) > 1 else ""
    else:
        question = ""

    if not question:
        await message.reply(
            "💡 <b>Kullanım:</b> <code>/ai sorunuz</code>\n\n"
            "Örnek: <code>/ai İstanbul'da hava nasıl?</code>",
            parse_mode="HTML",
        )
        return

    user_name = message.from_user.full_name or message.from_user.first_name or "Kullanıcı"

    # Show typing indicator
    try:
        await bot.send_chat_action(message.chat.id, ChatAction.TYPING)
    except Exception:
        pass

    # Generate response
    response = await ai_service.chat(question, user_name)

    # Telegram limit is 4096 characters per message
    full_text = f"🤖 {response}"
    if len(full_text) <= 4000:
        chunks = [full_text]
    else:
        chunks = [full_text[i:i + 3900] for i in range(0, len(full_text), 3900)]

    for chunk in chunks:
        try:
            # Try sending plain text to prevent HTML entity parsing errors
            await message.reply(chunk, parse_mode=None)
        except Exception as e:
            logger.error("Failed to send AI chat reply: %s", e)
            try:
                await message.answer(chunk, parse_mode=None)
            except Exception:
                pass
