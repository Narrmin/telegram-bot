"""
Fortune telling handlers for Telegram bot using aiogram 3.x.

Features:
- /fal command showing interactive inline keyboard (Kahve, Tarot, Burç)
- Coffee cup fortune reading using AI
- Tarot reading picking 3 random cards from the full 78 Major + Minor Arcana deck (Turkish)
- Daily horoscope reading for 12 astrological signs
- All user-facing text in Turkish with mystical emojis and formatting
"""

import asyncio
import html
import inspect
import logging
import random
from typing import List

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction, ParseMode
from aiogram.filters import Command
from aiogram.types import (
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from services.ai_service import ai_service

logger = logging.getLogger(__name__)

router = Router(name="fortune")

# ---------------------------------------------------------------------------
# TAROT DECK DEFINITION (All 78 Major + Minor Arcana cards in Turkish)
# ---------------------------------------------------------------------------

MAJOR_ARCANA: List[str] = [
    "0 - Deli (The Fool)",
    "I - Büyücü (The Magician)",
    "II - Başrahibe / Azize (The High Priestess)",
    "III - İmparatoriçe (The Empress)",
    "IV - İmparator (The Emperor)",
    "V - Başrahip / Aziz (The Hierophant)",
    "VI - Aşıklar (The Lovers)",
    "VII - Savaş Arabası (The Chariot)",
    "VIII - Güç (Strength)",
    "IX - Ermiş (The Hermit)",
    "X - Kader Çarkı (Wheel of Fortune)",
    "XI - Adalet (Justice)",
    "XII - Asılan Adam (The Hanged Man)",
    "XIII - Ölüm (Death)",
    "XIV - Denge (Temperance)",
    "XV - Şeytan (The Devil)",
    "XVI - Yıkılan Kule (The Tower)",
    "XVII - Yıldız (The Star)",
    "XVIII - Ay (The Moon)",
    "XIX - Güneş (The Sun)",
    "XX - Mahkeme / Uyanış (Judgement)",
    "XXI - Dünya (The World)",
]

MINOR_ARCANA_SUITS = {
    "Değnekler": [
        "Değnek Ası",
        "Değnek İkilisi",
        "Değnek Üçlüsü",
        "Değnek Dörtlüsü",
        "Değnek Beşlisi",
        "Değnek Altılısı",
        "Değnek Yedilisi",
        "Değnek Sekizlisi",
        "Değnek Dokuzlusu",
        "Değnek Onlusu",
        "Değnek Prensi",
        "Değnek Şövalyesi",
        "Değnek Kraliçesi",
        "Değnek Kralı",
    ],
    "Kupalar": [
        "Kupa Ası",
        "Kupa İkilisi",
        "Kupa Üçlüsü",
        "Kupa Dörtlüsü",
        "Kupa Beşlisi",
        "Kupa Altılısı",
        "Kupa Yedilisi",
        "Kupa Sekizlisi",
        "Kupa Dokuzlusu",
        "Kupa Onlusu",
        "Kupa Prensi",
        "Kupa Şövalyesi",
        "Kupa Kraliçesi",
        "Kupa Kralı",
    ],
    "Kılıçlar": [
        "Kılıç Ası",
        "Kılıç İkilisi",
        "Kılıç Üçlüsü",
        "Kılıç Dörtlüsü",
        "Kılıç Beşlisi",
        "Kılıç Altılısı",
        "Kılıç Yedilisi",
        "Kılıç Sekizlisi",
        "Kılıç Dokuzlusu",
        "Kılıç Onlusu",
        "Kılıç Prensi",
        "Kılıç Şövalyesi",
        "Kılıç Kraliçesi",
        "Kılıç Kralı",
    ],
    "Tılsımlar": [
        "Tılsım Ası",
        "Tılsım İkilisi",
        "Tılsım Üçlüsü",
        "Tılsım Dörtlüsü",
        "Tılsım Beşlisi",
        "Tılsım Altılısı",
        "Tılsım Yedilisi",
        "Tılsım Sekizlisi",
        "Tılsım Dokuzlusu",
        "Tılsım Onlusu",
        "Tılsım Prensi",
        "Tılsım Şövalyesi",
        "Tılsım Kraliçesi",
        "Tılsım Kralı",
    ],
}

TAROT_DECK: List[str] = (
    MAJOR_ARCANA
    + MINOR_ARCANA_SUITS["Değnekler"]
    + MINOR_ARCANA_SUITS["Kupalar"]
    + MINOR_ARCANA_SUITS["Kılıçlar"]
    + MINOR_ARCANA_SUITS["Tılsımlar"]
)

# ---------------------------------------------------------------------------
# ZODIAC SIGNS (12 signs in Turkish)
# ---------------------------------------------------------------------------

ZODIAC_SIGNS = [
    ("♈ Koç", "aries", "21 Mart - 19 Nisan"),
    ("♉ Boğa", "taurus", "20 Nisan - 20 Mayıs"),
    ("♊ İkizler", "gemini", "21 Mayıs - 20 Haziran"),
    ("♋ Yengeç", "cancer", "21 Haziran - 22 Temmuz"),
    ("♌ Aslan", "leo", "23 Temmuz - 22 Ağustos"),
    ("♍ Başak", "virgo", "23 Ağustos - 22 Eylül"),
    ("♎ Terazi", "libra", "23 Eylül - 22 Ekim"),
    ("♏ Akrep", "scorpio", "23 Ekim - 21 Kasım"),
    ("♐ Yay", "sagittarius", "22 Kasım - 21 Aralık"),
    ("♑ Oğlak", "capricorn", "22 Aralık - 19 Ocak"),
    ("♒ Kova", "aquarius", "20 Ocak - 18 Şubat"),
    ("♓ Balık", "pisces", "19 Şubat - 20 Mart"),
]

# ---------------------------------------------------------------------------
# KEYBOARDS
# ---------------------------------------------------------------------------

def get_fortune_menu_keyboard() -> InlineKeyboardMarkup:
    """Returns the main fortune selection keyboard."""
    buttons = [
        [InlineKeyboardButton(text="☕ Kahve Falı", callback_data="fal_coffee")],
        [InlineKeyboardButton(text="🔮 Tarot Falı", callback_data="fal_tarot")],
        [InlineKeyboardButton(text="⭐ Günlük Burç Falı", callback_data="fal_zodiac_menu")],
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


def get_zodiac_keyboard() -> InlineKeyboardMarkup:
    """Returns the 12 zodiac signs in a 2-column layout."""
    keyboard: List[List[InlineKeyboardButton]] = []
    row: List[InlineKeyboardButton] = []

    for name, code, _ in ZODIAC_SIGNS:
        row.append(InlineKeyboardButton(text=name, callback_data=f"fal_sign:{code}"))
        if len(row) == 2:
            keyboard.append(row)
            row = []

    if row:
        keyboard.append(row)

    keyboard.append([
        InlineKeyboardButton(text="🔙 Geri Dön", callback_data="fal_back_to_menu")
    ])
    return InlineKeyboardMarkup(inline_keyboard=keyboard)


def get_after_fortune_keyboard() -> InlineKeyboardMarkup:
    """Keyboard shown below a fortune reading."""
    buttons = [
        [InlineKeyboardButton(text="✨ Başka Bir Fal Baktır", callback_data="fal_back_to_menu")]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)


# ---------------------------------------------------------------------------
# HANDLERS
# ---------------------------------------------------------------------------

@router.message(Command("fal"))
async def cmd_fal(message: Message) -> None:
    """Handles /fal command: shows the mystical fortune selection menu."""
    user_name = message.from_user.first_name if message.from_user else "Değerli Misafir"
    text = (
        f"✨ <b>Merhaba, {user_name}! Fal ve Kehanet Dünyasına Hoş Geldiniz!</b> ✨\n\n"
        "Yıldızların dizilimi, kadim kartlar ve fincandaki gizemli şekiller "
        "sizin için konuşmaya hazır. 🔮\n\n"
        "Hangi fala baktırmak istersiniz? Seçiminizi yapın: 👇"
    )
    await message.answer(
        text=text,
        reply_markup=get_fortune_menu_keyboard(),
        parse_mode=ParseMode.HTML,
    )


@router.callback_query(F.data == "fal_back_to_menu")
async def cb_back_to_menu(callback: CallbackQuery) -> None:
    """Returns user back to the main fortune menu."""
    await callback.answer()
    user_name = callback.from_user.first_name if callback.from_user else "Değerli Misafir"
    text = (
        f"✨ <b>Fal ve Kehanet Dünyası</b> ✨\n\n"
        f"Sevgili <b>{user_name}</b>, hangi gizemli kapıyı aralamak istersiniz? 👇"
    )
    if callback.message:
        await callback.message.edit_text(
            text=text,
            reply_markup=get_fortune_menu_keyboard(),
            parse_mode=ParseMode.HTML,
        )


@router.callback_query(F.data == "fal_coffee")
async def cb_coffee_fortune(callback: CallbackQuery, bot: Bot) -> None:
    """Handles Coffee Fortune reading."""
    await callback.answer("☕ Fincanınız çevriliyor ve telveler inceleniyor...")

    chat_id = callback.message.chat.id if callback.message else callback.from_user.id
    user_name = callback.from_user.full_name or callback.from_user.first_name or "Misafir"

    await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)

    wait_msg = await callback.message.reply(
        "☕ <i>Fincanınız soğuyor, telveler gizemli şekillere dönüşüyor...</i>",
        parse_mode=ParseMode.HTML,
    )

    prompt_type = "Türk kahvesi falı (semboller, yollar, kısmet, haber, dilek)"
    ai_reading = await ai_service.generate_fortune(prompt_type, user_name)

    safe_name = html.escape(user_name)
    safe_reading = html.escape(ai_reading)

    response_text = (
        f"☕ <b>KAHVE FALI — {safe_name}</b> ☕\n"
        "══════════════════════════\n\n"
        f"{safe_reading}\n\n"
        "══════════════════════════\n"
        "✨ <i>Fincanınızdaki güzellikler hayatınıza neşe katsın!</i>"
    )

    try:
        await wait_msg.edit_text(
            text=response_text,
            reply_markup=get_after_fortune_keyboard(),
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        try:
            await wait_msg.edit_text(
                text=response_text,
                reply_markup=get_after_fortune_keyboard(),
                parse_mode=None,
            )
        except Exception:
            await callback.message.answer(
                text=response_text,
                reply_markup=get_after_fortune_keyboard(),
                parse_mode=None,
            )


@router.callback_query(F.data == "fal_tarot")
async def cb_tarot_fortune(callback: CallbackQuery, bot: Bot) -> None:
    """Handles 3-card Tarot reading."""
    await callback.answer("🃏 Tarot kartları karıştırılıyor ve 3 kart seçiliyor...")

    chat_id = callback.message.chat.id if callback.message else callback.from_user.id
    user_name = callback.from_user.full_name or callback.from_user.first_name or "Yolcu"

    selected_cards = random.sample(TAROT_DECK, 3)
    card_past, card_present, card_future = selected_cards

    await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)

    wait_msg = await callback.message.reply(
        f"🔮 <i>Üç kader kartı seçildi:</i>\n"
        f"1️⃣ Geçmiş: <b>{card_past}</b>\n"
        f"2️⃣ Şimdiki Zaman: <b>{card_present}</b>\n"
        f"3️⃣ Gelecek: <b>{card_future}</b>\n\n"
        f"✨ <i>Kartların enerjisi yorumlanıyor...</i>",
        parse_mode=ParseMode.HTML,
    )

    tarot_prompt = (
        f"Tarot Falı (Üç Kart Açılımı: 1. Geçmiş={card_past}, "
        f"2. Şimdiki Zaman={card_present}, 3. Gelecek={card_future})"
    )
    ai_reading = await ai_service.generate_fortune(tarot_prompt, user_name)

    safe_name = html.escape(user_name)
    safe_reading = html.escape(ai_reading)

    response_text = (
        f"🔮 <b>TAROT FALI — {safe_name}</b> 🔮\n"
        "══════════════════════════\n\n"
        f"🎴 <b>Çekilen Kartlar:</b>\n"
        f"▫️ <b>Geçmiş:</b> {card_past}\n"
        f"▫️ <b>Şimdiki Zaman:</b> {card_present}\n"
        f"▫️ <b>Gelecek:</b> {card_future}\n\n"
        f"📜 <b>Mistik Yorum:</b>\n\n"
        f"{safe_reading}\n\n"
        "══════════════════════════\n"
        "🌌 <i>Kartların bilgeliği yolunuzu aydınlatsın!</i>"
    )

    try:
        await wait_msg.edit_text(
            text=response_text,
            reply_markup=get_after_fortune_keyboard(),
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        try:
            await wait_msg.edit_text(
                text=response_text,
                reply_markup=get_after_fortune_keyboard(),
                parse_mode=None,
            )
        except Exception:
            await callback.message.answer(
                text=response_text,
                reply_markup=get_after_fortune_keyboard(),
                parse_mode=None,
            )


@router.callback_query(F.data == "fal_zodiac_menu")
async def cb_zodiac_menu(callback: CallbackQuery) -> None:
    """Shows the 12 zodiac signs menu."""
    await callback.answer()
    text = (
        "⭐ <b>GÜNLÜK BURÇ FALI — YILDIZLARIN SESİ</b> ⭐\n\n"
        "Gökyüzündeki gezegenlerin hareketi bugün sizin için ne söylüyor?\n"
        "Lütfen burcunuzu seçin: 👇"
    )
    if callback.message:
        await callback.message.edit_text(
            text=text,
            reply_markup=get_zodiac_keyboard(),
            parse_mode=ParseMode.HTML,
        )


@router.callback_query(F.data.startswith("fal_sign:"))
async def cb_zodiac_reading(callback: CallbackQuery, bot: Bot) -> None:
    """Handles daily horoscope for a chosen zodiac sign."""
    sign_code = callback.data.split(":")[1]

    sign_entry = next((s for s in ZODIAC_SIGNS if s[1] == sign_code), None)
    sign_title = sign_entry[0] if sign_entry else sign_code.capitalize()
    sign_dates = sign_entry[2] if sign_entry else ""

    await callback.answer(f"{sign_title} burcu için gökyüzü inceleniyor...")

    chat_id = callback.message.chat.id if callback.message else callback.from_user.id
    user_name = callback.from_user.full_name or callback.from_user.first_name or "Dostumuz"

    await bot.send_chat_action(chat_id=chat_id, action=ChatAction.TYPING)

    wait_msg = await callback.message.reply(
        f"⭐ <i>{sign_title} burcunun gezegen etkileri hesaplanıyor...</i>",
        parse_mode=ParseMode.HTML,
    )

    zodiac_prompt = f"Burç Falı ({sign_title}, {sign_dates}, aşk, kariyer, sağlık ve günün tavsiyesi)"
    ai_reading = await ai_service.generate_fortune(zodiac_prompt, user_name)

    safe_name = html.escape(user_name)
    safe_reading = html.escape(ai_reading)

    response_text = (
        f"⭐ <b>GÜNLÜK BURÇ FALI — {sign_title}</b> ⭐\n"
        f"🗓 <i>{sign_dates}</i>\n"
        f"👤 <i>Sevgili {safe_name} için</i>\n"
        "══════════════════════════\n\n"
        f"{safe_reading}\n\n"
        "══════════════════════════\n"
        "🌟 <i>Yıldızlar daima yolunuzu aydınlatsın!</i>"
    )

    try:
        await wait_msg.edit_text(
            text=response_text,
            reply_markup=get_after_fortune_keyboard(),
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        try:
            await wait_msg.edit_text(
                text=response_text,
                reply_markup=get_after_fortune_keyboard(),
                parse_mode=None,
            )
        except Exception:
            await callback.message.answer(
                text=response_text,
                reply_markup=get_after_fortune_keyboard(),
                parse_mode=None,
            )
