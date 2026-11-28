"""
Vampir-Köylü (Werewolf/Mafia) game handlers — Turkish.
Built with aiogram 3.x Router-based architecture.
"""

import logging
from typing import Optional

from aiogram import Bot, F, Router
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from services.game_engine import GameEngine, GamePhase, GameRole, ROLE_DESCRIPTIONS, game_engine

logger = logging.getLogger(__name__)
router = Router(name="game")


# ------------------------------------------------------------------
# Keyboard builders
# ------------------------------------------------------------------

def join_kb(game_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🎮 Oyuna Katıl", callback_data=f"gj:{game_id}")]
    ])


def target_kb(game_id: str, prefix: str, players: list, exclude: Optional[int] = None) -> InlineKeyboardMarkup:
    buttons = []
    for p in players:
        if exclude and p["user_id"] == exclude:
            continue
        buttons.append([InlineKeyboardButton(
            text=f"👤 {p['username']}",
            callback_data=f"{prefix}:{game_id}:{p['user_id']}",
        )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def vote_kb(game_id: str, players: list) -> InlineKeyboardMarkup:
    buttons = []
    for p in players:
        buttons.append([InlineKeyboardButton(
            text=f"🗳 {p['username']}",
            callback_data=f"gv:{game_id}:{p['user_id']}",
        )])
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ------------------------------------------------------------------
# Helper: transition to day phase
# ------------------------------------------------------------------

async def _trigger_day(bot: Bot, game_id: str) -> None:
    """Resolve night and announce day in group chat."""
    game = game_engine.games.get(game_id)
    if not game:
        return

    chat_id = game["chat_id"]

    try:
        result = await game_engine.resolve_night(game_id)
    except Exception as e:
        logger.error("resolve_night error: %s", e)
        return

    # Announce night result
    narrative = result.get("narrative", "")
    victim = result.get("victim_name")
    saved = result.get("saved", False)

    status = ""
    if saved:
        status = f"\n\n🩺 <b>Doktor {victim} kişisini kurtardı!</b> Kimse ölmedi."
    elif victim:
        status = f"\n\n💀 <b>{victim}</b> vampirler tarafından öldürüldü!"
    else:
        status = "\n\n✅ Gece sakin geçti, kimse ölmedi."

    await bot.send_message(chat_id, f"☀️ <b>SABAH OLDU (Raund {game.get('round', '?')})</b>\n\n{narrative}{status}", parse_mode="HTML")

    # Check win
    win = result.get("win_result")
    if win:
        await _announce_winner(bot, game_id, win)
        return

    # Open voting
    alive = game_engine.get_alive_players(game_id)
    game["phase"] = GamePhase.VOTING

    await bot.send_message(
        chat_id,
        "⚖️ <b>OYLAMA BAŞLADI!</b>\n\n"
        "Kim vampir olabilir? Oyunuzu verin!\n"
        "Tüm oylar toplandığında sonuç açıklanacak.",
        reply_markup=vote_kb(game_id, alive),
        parse_mode="HTML",
    )


async def _announce_winner(bot: Bot, game_id: str, win: dict) -> None:
    """Announce game winner."""
    game = game_engine.games.get(game_id)
    if not game:
        return

    chat_id = game["chat_id"]
    winner = win.get("winner", "")

    try:
        narrative = await game_engine.ai.generate_game_narrative({
            "phase": "GAME_OVER",
            "winner": winner,
            "round": game.get("round", 0),
        })
    except Exception:
        narrative = ""

    if winner == GameRole.VAMPIR:
        emoji = "🧛"
        title = "VAMPİRLER KAZANDI!"
    else:
        emoji = "👨‍🌾"
        title = "KÖYLÜLER KAZANDI!"

    # Show all roles
    roles_text = ""
    for p in game["players"].values():
        alive_mark = "✅" if p.get("is_alive") else "💀"
        roles_text += f"\n{alive_mark} {p['username']} — {p.get('role', '?')}"

    await bot.send_message(
        chat_id,
        f"🏆 <b>OYUN BİTTİ! {emoji} {title}</b>\n\n"
        f"{narrative}\n\n"
        f"📋 <b>Roller:</b>{roles_text}",
        parse_mode="HTML",
    )

    game["phase"] = GamePhase.FINISHED
    try:
        await game_engine._safe_db_call("end_game", game_id)
    except Exception:
        pass


# ------------------------------------------------------------------
# Commands
# ------------------------------------------------------------------

@router.message(Command("oyun"))
async def cmd_oyun(message: Message) -> None:
    """Create a new game."""
    user = message.from_user
    if not user:
        return

    chat_id = message.chat.id
    existing = game_engine.get_game_by_chat(chat_id)
    if existing and existing.get("phase") != GamePhase.FINISHED:
        await message.answer("⚠️ Bu grupta zaten aktif bir oyun var!")
        return

    game = await game_engine.create_game(chat_id, user.id, user.full_name or user.username)

    await message.answer(
        "🧛 <b>VAMPİR - KÖYLÜ OYUNU</b> 👨‍🌾\n\n"
        f"👑 <b>Kurucu:</b> {user.full_name}\n"
        "📜 Köyde gizlenen vampirleri bulun!\n"
        "👥 <b>Minimum:</b> 4 oyuncu\n\n"
        "Katılmak için aşağıdaki butona tıklayın.\n"
        "Oyunu kurucu /baslat komutuyla başlatır.\n\n"
        "⚠️ Bot ile özel mesajı başlatmayı unutmayın!",
        reply_markup=join_kb(game["game_id"]),
        parse_mode="HTML",
    )


@router.message(Command("katil", "qosul"))
async def cmd_katil(message: Message) -> None:
    """Join existing game via command."""
    user = message.from_user
    if not user:
        return

    game = game_engine.get_game_by_chat(message.chat.id)
    if not game:
        await message.answer("❌ Aktif oyun yok. /oyun ile oluşturun.")
        return
    if game["phase"] != GamePhase.LOBBY:
        await message.answer("⚠️ Oyun zaten başladı!")
        return

    ok = await game_engine.add_player(game["game_id"], user.id, user.full_name or user.username)
    if not ok:
        await message.answer(f"ℹ️ {user.full_name}, zaten oyundasınız.")
        return

    count = len(game["players"])
    plist = "\n".join(f"{i+1}. {p['username']}" for i, p in enumerate(game["players"].values()))
    await message.answer(f"✅ {user.full_name} katıldı!\n\n👥 <b>Oyuncular ({count}):</b>\n{plist}", parse_mode="HTML")


@router.message(Command("baslat"))
async def cmd_baslat(message: Message, bot: Bot) -> None:
    """Start the game (creator only, min 4 players)."""
    user = message.from_user
    if not user:
        return

    game = game_engine.get_game_by_chat(message.chat.id)
    if not game:
        await message.answer("❌ Başlatılacak oyun yok. /oyun ile oluşturun.")
        return
    if game["phase"] != GamePhase.LOBBY:
        await message.answer("⚠️ Oyun zaten başladı!")
        return
    if user.id != game.get("creator_id"):
        await message.answer("❌ Yalnızca oyunu kuran kişi başlatabilir!")
        return

    count = len(game["players"])
    if count < 4:
        await message.answer(f"⚠️ En az 4 oyuncu gerekli! (Şu an: {count})")
        return

    try:
        roles = await game_engine.start_game(game["game_id"])
    except Exception as e:
        await message.answer(f"❌ Hata: {e}")
        return

    game_id = game["game_id"]
    alive = game_engine.get_alive_players(game_id)

    await message.answer(
        "🎮 <b>OYUN BAŞLADI!</b>\n\n"
        "Roller herkese özel mesajla gönderiliyor...\n"
        "🌙 Gecenin karanlığı köyü sardı...",
        parse_mode="HTML",
    )

    # Send roles via DM
    fails = []
    for uid, role in roles.items():
        desc = ROLE_DESCRIPTIONS.get(role, "")
        text = f"🎭 <b>Rolünüz: {role}</b>\n\n{desc}\n\n"

        markup = None
        if role == GameRole.VAMPIR:
            text += "🩸 Bu gece kurban seçin:"
            markup = target_kb(game_id, "nk", alive, exclude=uid)
        elif role == GameRole.DOKTOR:
            text += "🩺 Korumak istediğiniz kişiyi seçin:"
            markup = target_kb(game_id, "ns", alive)
        elif role == GameRole.KAHIN:
            text += "🔮 Kimliğini öğrenmek istediğiniz kişiyi seçin:"
            markup = target_kb(game_id, "nr", alive, exclude=uid)
        else:
            text += "😴 Köylüsünüz. Sabahı bekleyin."

        try:
            await bot.send_message(uid, text, reply_markup=markup, parse_mode="HTML")
        except Exception:
            fails.append(game["players"][uid]["username"])

    if fails:
        await message.answer(
            f"⚠️ Şu oyunculara DM gönderilemedi:\n👉 {', '.join(fails)}\n"
            "Lütfen bota /start yazın!",
        )

    await message.answer(
        f"🌙 <b>GECE DÜŞTÜ (1. Raund)</b>\n\n"
        f"{game.get('narrative', '')}\n\n"
        "🤫 Herkes uyuyor. Roller DM'den hareket ediyor...",
        parse_mode="HTML",
    )


@router.message(Command("oyun_bitir"))
async def cmd_oyun_bitir(message: Message) -> None:
    """Cancel the game (creator or group admin)."""
    user = message.from_user
    if not user:
        return

    game = game_engine.get_game_by_chat(message.chat.id)
    if not game or game["phase"] == GamePhase.FINISHED:
        await message.answer("Aktif oyun yok.")
        return

    # Check if user is creator or group administrator
    is_admin = False
    try:
        member = await message.bot.get_chat_member(message.chat.id, user.id)
        is_admin = member.status in ("administrator", "creator")
    except Exception:
        pass

    if user.id != game.get("creator_id") and not is_admin:
        await message.answer("❌ Yalnızca oyunu kuran kişi veya grup yöneticileri oyunu iptal edebilir!")
        return

    game["phase"] = GamePhase.FINISHED
    await game_engine._safe_db_call("end_game", game["game_id"])
    await message.answer("🛑 Oyun iptal edildi.")


# ------------------------------------------------------------------
# Callbacks
# ------------------------------------------------------------------

@router.callback_query(F.data.startswith("gj:"))
async def cb_join(callback: CallbackQuery) -> None:
    """Join game via inline button."""
    game_id = callback.data.split(":")[1]
    user = callback.from_user
    game = game_engine.games.get(game_id)

    if not game:
        await callback.answer("Oyun bulunamadı.", show_alert=True)
        return
    if game["phase"] != GamePhase.LOBBY:
        await callback.answer("Oyun zaten başladı!", show_alert=True)
        return
    if user.id in game["players"]:
        await callback.answer("Zaten oyundasınız!", show_alert=False)
        return

    ok = await game_engine.add_player(game_id, user.id, user.full_name or user.username)
    if not ok:
        await callback.answer("Katılınamadı.", show_alert=True)
        return

    await callback.answer("Oyuna katıldınız! 🎉")

    count = len(game["players"])
    plist = "\n".join(f"{i+1}. {p['username']}" for i, p in enumerate(game["players"].values()))
    creator = game["players"].get(game.get("creator_id"), {}).get("username", "?")

    try:
        await callback.message.edit_text(
            "🧛 <b>VAMPİR - KÖYLÜ OYUNU</b> 👨‍🌾\n\n"
            f"👑 <b>Kurucu:</b> {creator}\n"
            f"👥 <b>Oyuncular ({count}):</b>\n{plist}\n\n"
            "Katılmak için butona tıklayın. Başlatmak: /baslat",
            reply_markup=join_kb(game_id),
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(F.data.startswith("nk:"))
async def cb_vampir_kill(callback: CallbackQuery, bot: Bot) -> None:
    """Vampir night kill."""
    parts = callback.data.split(":")
    game_id, tid = parts[1], int(parts[2])

    result = await game_engine.process_night_action(game_id, callback.from_user.id, "kill", tid)
    if result["status"] == "error":
        await callback.answer(result["message"], show_alert=True)
        return

    await callback.answer("Kurban seçildi! 🩸")
    try:
        await callback.message.edit_text(f"🩸 {result['message']}\n\nSonucu bekleyin...")
    except Exception:
        pass

    if result.get("all_actions_complete"):
        await _trigger_day(bot, game_id)


@router.callback_query(F.data.startswith("ns:"))
async def cb_doktor_save(callback: CallbackQuery, bot: Bot) -> None:
    """Doktor night save."""
    parts = callback.data.split(":")
    game_id, tid = parts[1], int(parts[2])

    result = await game_engine.process_night_action(game_id, callback.from_user.id, "save", tid)
    if result["status"] == "error":
        await callback.answer(result["message"], show_alert=True)
        return

    await callback.answer("Koruma seçildi! 🩺")
    try:
        await callback.message.edit_text(f"🩺 {result['message']}\n\nSabahı bekleyin...")
    except Exception:
        pass

    if result.get("all_actions_complete"):
        await _trigger_day(bot, game_id)


@router.callback_query(F.data.startswith("nr:"))
async def cb_kahin_reveal(callback: CallbackQuery, bot: Bot) -> None:
    """Kahin night reveal."""
    parts = callback.data.split(":")
    game_id, tid = parts[1], int(parts[2])

    result = await game_engine.process_night_action(game_id, callback.from_user.id, "reveal", tid)
    if result["status"] == "error":
        await callback.answer(result["message"], show_alert=True)
        return

    seer = result.get("seer_result", {})
    msg = seer.get("message", "Bilgi alındı.")

    await callback.answer("Kimlik açığa çıktı! 🔮")
    try:
        await callback.message.edit_text(f"{msg}\n\n🤫 Bu bilgiyi gündüz dikkatli kullanın!")
    except Exception:
        pass

    if result.get("all_actions_complete"):
        await _trigger_day(bot, game_id)


@router.callback_query(F.data.startswith("gv:"))
async def cb_day_vote(callback: CallbackQuery, bot: Bot) -> None:
    """Day vote."""
    parts = callback.data.split(":")
    game_id, tid = parts[1], int(parts[2])
    uid = callback.from_user.id

    result = await game_engine.process_vote(game_id, uid, tid)
    if result["status"] == "error":
        await callback.answer(result["message"], show_alert=True)
        return

    import html
    voter = html.escape(callback.from_user.full_name or "Oyuncu")
    game = game_engine.games.get(game_id)
    raw_target = game["players"].get(tid, {}).get("username", "Bilinmeyen") if game else "Bilinmeyen"
    target_name = html.escape(str(raw_target))

    await callback.answer(f"Oy verildi! ({result['votes_count']}/{result['total_alive']})")

    try:
        await callback.message.answer(
            f"🗳 <b>{voter}</b> oyunu <b>{target_name}</b> için kullandı!\n"
            f"📊 Toplam: {result['votes_count']}/{result['total_alive']}",
            parse_mode="HTML",
        )
    except Exception:
        pass

    if result.get("all_voted"):
        # Resolve voting
        game = game_engine.games.get(game_id)
        if not game:
            return

        chat_id = game["chat_id"]

        try:
            vresult = await game_engine.resolve_voting(game_id)
        except Exception as e:
            logger.error("resolve_voting error: %s", e)
            return

        eliminated = vresult.get("eliminated")
        narrative = vresult.get("narrative", "")

        await bot.send_message(chat_id, f"⚖️ <b>OYLAMA SONUCU</b>\n\n{narrative}", parse_mode="HTML")

        win = vresult.get("win_result")
        if win:
            await _announce_winner(bot, game_id, win)
            return

        # Next night
        alive = game_engine.get_alive_players(game_id)

        try:
            night_narr = await game_engine.ai.generate_game_narrative({
                "phase": "NIGHT_START",
                "round": game.get("round", 2),
            })
        except Exception:
            night_narr = "🌙 Gece düştü..."

        await bot.send_message(
            chat_id,
            f"🌙 <b>GECE DÜŞTÜ (Raund {game.get('round', '?')})</b>\n\n{night_narr}\n\n"
            "🤫 Roller DM'den hareket ediyor...",
            parse_mode="HTML",
        )

        # Send night action DMs
        for p in alive:
            uid = p["user_id"]
            role = p["role"]
            markup = None
            text = ""

            if role == GameRole.VAMPIR:
                text = "🩸 Bu gece kurban seçin:"
                markup = target_kb(game_id, "nk", alive, exclude=uid)
            elif role == GameRole.DOKTOR:
                text = "🩺 Korumak istediğiniz kişiyi seçin:"
                markup = target_kb(game_id, "ns", alive)
            elif role == GameRole.KAHIN:
                text = "🔮 Kimliğini öğrenmek istediğiniz kişiyi seçin:"
                markup = target_kb(game_id, "nr", alive, exclude=uid)
            else:
                continue

            try:
                await bot.send_message(uid, text, reply_markup=markup)
            except Exception:
                pass
