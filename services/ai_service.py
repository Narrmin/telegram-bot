"""
AI Service module using Google Gemini API.
Provides profanity detection, general chat, vision analysis,
game narratives, fortune telling, and daily summaries.
Includes multi-model fallback (gemini-2.5-flash -> gemini-2.0-flash -> gemini-1.5-flash)
and automatic retry for maximum reliability.
"""

import asyncio
import logging
import re
from typing import List, Optional, Set

try:
    from google import genai
    from google.genai import types
    HAS_GENAI = True
except ImportError:
    HAS_GENAI = False
    genai = None
    types = None

try:
    from config import GEMINI_API_KEY
except ImportError:
    GEMINI_API_KEY = ""

logger = logging.getLogger(__name__)

# List of models in order of priority (for automatic fallback if one is busy/503)
MODELS: List[str] = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
]

# Cache of verified clean messages to reduce API calls by 90%+
_CLEAN_CACHE: Set[str] = set()
_MAX_CACHE_SIZE = 10000

# Comprehensive zero-latency pattern for REAL/HEAVY slurs & profanities (Azerbaijani, Turkish, English & Russian)
# Mild words like 'salak', 'mal', 'zıkkım', 'aptal', 'deli' are intentionally excluded per group rules.
_PROFANITY_ROOTS = [
    # Sexual / Genital / Heavy Turkish & Azerbaijani curses
    r"s[i1!*]kt[iı]r[\w]*",                   # siktir, siktirin, siktirgit
    r"s[i1!*]kd[iı]r[\w]*",                   # sikdir, sikdirin
    r"\bs[i1!*]k(?:i[sş]|ik|im|e[cç]|ler)?\b", # sik, sikiş, sikik, sikim, sikecem
    r"\bs1k\b",                               # s1k
    r"[a4]m[cç][iı!][k|q][\w]*",             # amcık, amcıq, amcığı
    r"\b[a4]m[k|q]\b",                        # amk, amq
    r"\baq\b",                                # aq
    r"[o0]r[o0][sş]pu[\w]*",                  # orospu, orospuçocuğu
    r"[o0][\.\s_-]?[çc]\b",                   # o.ç, oç, o ç
    r"\bp[i1!ı][çc][\w]*",                    # piç, pic, piçler
    r"\bg[o0ö]t(?:ver[eə]n|lek|o[sş]|l[eə]r)?\b", # göt, götveren, götlek, götoş
    r"k[a4]hp[e3][\w]*",                      # kahpe
    r"y[a4]rr?[a4][kq][\w]*",                 # yarrak, yarak, yarram
    r"p[e3]ys[eə]r[\w]*",                     # peysər, peyser
    r"q[e3ə]hb[eə][\w]*",                     # qəhbə, qehbe
    r"f[a4]h[i1ı][sş][eə][\w]*",             # fahişə, fahise
    r"g[i1!ı]jd[i1!ı]ll[a4][kq][\w]*",      # gijdıllaq, gijdillaq
    r"[i1ı]bn[e3][\w]*",                      # ibne
    r"pu[sş]t[\w]*",                          # puşt
    r"y[a4]v[sş][a4]k[\w]*",                  # yavşak
    r"d[a4]lba[e3ə]b[\w]*",                   # dalbaeb, dalbayob
    r"[sş][e3ə]r[e3ə]fs[i1ı]z[\w]*",          # şərəfsiz, serefsiz
    r"\bp[o0]x[\w]*",                         # pox, poxu
    # Russian heavy
    r"m[uü]d[a4]k[\w]*",                      # mudak
    r"g[a4]nd[o0]n[\w]*",                     # gandon
    r"bl[y|i]a[td][\w]*",                     # blyat, bliad
    r"\bs[uü]k[a4]\b",                        # suka
    # English heavy
    r"f[uü]ck[\w]*",                          # fuck, fucking
    r"b[i1]tch[\w]*",                         # bitch
    r"[a4]ssh[o0]l[e3][\w]*",                 # asshole
    r"c[uü]nt[\w]*",                          # cunt
    r"d[i1]ck[\w]*",                          # dick
    r"p[uü]ssy[\w]*",                         # pussy
]

OBVIOUS_PROFANITY_PATTERN = re.compile(
    r"\b(?:" + "|".join(_PROFANITY_ROOTS) + r")\b",
    re.UNICODE,
)

# Harmless pattern: only digits, punctuation, whitespace, emojis
SAFE_TEXT_PATTERN = re.compile(
    r"^[\s0-9\.,!?\-+*=/:;()\[\]{}'\"~`\U00010000-\U0010ffff]+$"
)

def _detect_image_mime(data: bytes) -> str:
    """Detect image MIME type from initial magic bytes."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and len(data) >= 12 and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return "image/jpeg"


class AIService:
    """Wrapper for Google Gemini API with multi-model fallback."""

    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key or GEMINI_API_KEY
        self.configured = False
        self._client = None

        if self.api_key and HAS_GENAI:
            try:
                self._client = genai.Client(api_key=self.api_key)
                self.configured = True
                logger.info("AIService: Gemini client initialized successfully.")
            except Exception as e:
                logger.error("AIService config failed: %s", e)
        else:
            logger.warning("AIService: GEMINI_API_KEY missing or SDK not installed.")

    # ------------------------------------------------------------------
    # Low-level generate with multi-model fallback & retry
    # ------------------------------------------------------------------
    async def generate(self, prompt: str, system_prompt: Optional[str] = None) -> str:
        if not self.configured or not self._client:
            return ""

        config = None
        if system_prompt:
            config = types.GenerateContentConfig(
                system_instruction=system_prompt,
            )

        for model_name in MODELS:
            for attempt in range(2):
                try:
                    response = await asyncio.to_thread(
                        self._client.models.generate_content,
                        model=model_name,
                        contents=prompt,
                        config=config,
                    )
                    if response and response.text:
                        return response.text.strip()
                except Exception as e:
                    err_str = str(e).lower()
                    logger.warning(
                        "Model %s failed (attempt %d): %s",
                        model_name, attempt + 1, e,
                    )
                    # If high demand or rate limit, wait slightly and retry or try next model
                    if "503" in err_str or "demand" in err_str or "quota" in err_str or "rate" in err_str:
                        await asyncio.sleep(1)
                        continue
                    # For 404 or other errors, immediately try next model
                    break

        logger.error("All Gemini models failed to generate response.")
        return ""

    # ------------------------------------------------------------------
    # Profanity check (returns True if message is profane)
    # ------------------------------------------------------------------
    async def check_profanity(self, text: str) -> bool:
        """Use fast heuristics + AI to detect profanity/slurs in ANY language."""
        if not text:
            return False

        clean_text = text.strip()
        if not clean_text:
            return False

        # 1. Fast pre-filter: purely emojis, numbers, or standard punctuation
        if SAFE_TEXT_PATTERN.match(clean_text):
            return False

        # 2. Fast check: very short harmless single words
        normalized = clean_text.lower()
        if len(normalized) <= 3 and normalized in {
            "ok", "he", "yo", "ha", "sa", "as", "hi", "hm", "ay", "ne", "de", "ve", "ki", "ox"
        }:
            return False

        # 3. Fast hit: previously cached clean text (zero API calls)
        if normalized in _CLEAN_CACHE:
            return False

        # 4. Instant hit: obvious profane slur
        if OBVIOUS_PROFANITY_PATTERN.search(normalized):
            return True

        if not self.configured or not self._client:
            return False

        prompt = (
            "You are a content-moderation classifier for a friendly Telegram group.\n"
            "Analyse the following message and decide whether it contains SEVERE profanity, "
            "vulgar sexual slurs, heavy cursing, explicit anatomical slurs, or hardcore hate speech.\n\n"
            "STRICT RULES:\n"
            "1. ONLY flag REAL, HEAVY curses: sexual organs, mother/family insults, hardcore slurs, "
            "vulgar obscenities (e.g. siktir, sikdir, sik..., amcık, amk, oç, orospu, götveren, "
            "yarrak, peysər, qəhbə, fahişə, gijdıllaq, fuck, bitch, blyat, suka, etc.).\n"
            "2. DO NOT flag mild words, everyday teasing, or low-level banter like: "
            "'salak', 'salaq', 'mal', 'zıkkım', 'zikkim', 'aptal', 'ahmak', 'axmaq', 'deli', "
            "'səfeh', 'gic', 'avara', 'tupoy'. These mild words are ALLOWED and must be treated as CLEAN.\n\n"
            f'Message: """{clean_text}"""\n\n'
            "Reply with EXACTLY one word: PROFANE or CLEAN\n"
            "Nothing else."
        )

        try:
            result = await self.generate(prompt)
            is_profane = "PROFANE" in result.upper()
            if not is_profane and result:
                # Add to clean cache to save API quota on repeated messages
                if len(_CLEAN_CACHE) >= _MAX_CACHE_SIZE:
                    _CLEAN_CACHE.clear()
                _CLEAN_CACHE.add(normalized)
            return is_profane
        except Exception as e:
            logger.error("Profanity check error: %s", e)
            return False

    # ------------------------------------------------------------------
    # Vision — check image for identity documents
    # ------------------------------------------------------------------
    async def check_sensitive_image(self, image_bytes: bytes) -> bool:
        """Use Gemini Vision to check if image contains identity documents."""
        if not self.configured or not self._client or not image_bytes:
            return False

        prompt = (
            "You are a security classifier. Analyze this image and determine if it "
            "contains ANY sensitive personal documents: national ID card (TC kimlik), "
            "passport, driver's license, credit/debit card, SSN, fin kodu, tax ID, "
            "birth certificate, bank documents, or any official ID document.\n\n"
            "Reply with EXACTLY one word: SENSITIVE or SAFE"
        )

        mime_type = _detect_image_mime(image_bytes)

        for model_name in MODELS:
            try:
                image_part = types.Part.from_bytes(data=image_bytes, mime_type=mime_type)
                response = await asyncio.to_thread(
                    self._client.models.generate_content,
                    model=model_name,
                    contents=[prompt, image_part],
                )
                if response and response.text:
                    return "SENSITIVE" in response.text.strip().upper()
            except Exception as e:
                logger.warning("Vision analysis error on %s: %s", model_name, e)
                continue

        return False

    # ------------------------------------------------------------------
    # General chat (/ai command)
    # ------------------------------------------------------------------
    async def chat(self, question: str, user_name: str = "") -> str:
        system_prompt = (
            "Sen yardımsever, zeki ve samimi bir Telegram grup asistanısın.\n"
            "DİL KURALI (ÇOK ÖNEMLİ):\n"
            "1. Her zaman varsayılan olarak TÜRKÇE cevap ver.\n"
            "2. İSTİSNA: Yalnızca kullanıcı sorusunda veya mesajında açıkça başka bir dilde cevap vermeni istemişse "
            "(örneğin 'İngilizce cevap ver', 'respond in English', 'rusça cavab ver', 'fransızca yaz' vb.), "
            "o zaman kullanıcının talep ettiği dilde cevap ver.\n"
            "3. Bu açık talep haricinde soru hangi dilde olursa olsun (Azerbaycan Türkçesi, İngilizce, Rusça vb.) "
            "cevap kesinlikle daima TÜRKÇE olmalıdır.\n\n"
            "Selamlaşmalara ('salam', 'merhaba', 'selam') samimi ve hoş bir dille Türkçe karşılık ver. "
            "Kısa, net ve faydalı cevaplar ver. Uygun emojiler kullan. "
            "Cevabın maksimum 3-4 cümle olsun."
        )
        result = await self.generate(f"Kullanıcı ({user_name}): {question}", system_prompt)
        return result or "Şu an cevap veremedim, lütfen tekrar deneyin. 🤔"

    # ------------------------------------------------------------------
    # Game narrative
    # ------------------------------------------------------------------
    async def generate_game_narrative(self, game_context: dict) -> str:
        system_prompt = (
            "Sen 'Vampir-Köylü' oyununun karanlık ve gerilimli hikâyecisisin. "
            "Türkçe yaz. Kısa (2-3 cümle), dramatik ve sinematik ol."
        )

        phase = game_context.get("phase", "GENERAL")
        victim = game_context.get("victim")
        eliminated = game_context.get("eliminated")
        winner = game_context.get("winner")
        rnd = game_context.get("round", 1)
        role = game_context.get("role", "")
        saved = game_context.get("saved", False)

        prompts = {
            "NIGHT_START": f"Raund {rnd}: Gece çöktü, vampirler ava çıkıyor. Kısa gerilim metni yaz.",
            "NIGHT_RESULT": (
                f"Raund {rnd}: {'Doktor ' + str(victim) + ' kişisini kurtardı!' if saved else (str(victim) + ' vampirler tarafından öldürüldü.' if victim else 'Kimse ölmedi.')}"
                " Bu anı dramatik anlat."
            ),
            "DAY_START": f"Raund {rnd}: Gündüz oldu, köylüler toplaşıp şüphelileri tartışıyor.",
            "VOTING_RESULT": (
                f"{'Oylama sonucu ' + str(eliminated) + ' idam edildi! Rolü: ' + role if eliminated else 'Oylar eşit, kimse idam edilmedi.'}"
            ),
            "GAME_OVER": (
                f"Oyun bitti! {'Vampirler kazandı!' if winner == 'VAMPIR' else 'Köylüler kazandı!'}"
            ),
        }

        prompt = prompts.get(phase, "Oyun devam ediyor. Gerilimli atmosfer metni yaz.")

        fallbacks = {
            "NIGHT_START": "🌙 Gece düştü... Vampirler ava çıkıyor.",
            "NIGHT_RESULT": f"☀️ Sabah oldu. {'Doktor kurtardı!' if saved else (str(victim) + ' öldürüldü...' if victim else 'Kimse ölmedi.')}",
            "DAY_START": "🌤 Köylüler meydanda toplandı.",
            "VOTING_RESULT": f"⚖️ {str(eliminated) + ' idam edildi! Rolü: ' + role if eliminated else 'Eşit oy, kimse idam edilmedi.'}",
            "GAME_OVER": f"🏆 {'🧛 Vampirler kazandı!' if winner == 'VAMPIR' else '👨‍🌾 Köylüler kazandı!'}",
        }

        result = await self.generate(prompt, system_prompt)
        return result or fallbacks.get(phase, "🌙 Oyun devam ediyor...")

    # ------------------------------------------------------------------
    # Fortune
    # ------------------------------------------------------------------
    async def generate_fortune(self, fortune_type: str, user_name: str) -> str:
        system_prompt = (
            "Sen kadim ve bilge bir falcısın. Türkçe yaz. "
            "Mistik, eğlenceli ve detaylı fallar aç. 4-6 cümle yaz."
        )
        prompt = (
            f"Kullanıcı: {user_name}\nFal türü: {fortune_type}\n"
            f"{user_name} için ilgi çekici bir {fortune_type} falı hazırla. "
            "Gelecekte onu bekleyen olaylar, şanslı rakam ve renk ver."
        )

        result = await self.generate(prompt, system_prompt)
        return result or (
            f"🔮 {user_name} için {fortune_type}:\n\n"
            "Yıldızlar parlak bir yol gösteriyor! Yakın zamanda güzel haberler alacaksınız. "
            "Şanslı rakamınız: 7, renkleriniz: Mavi! ✨"
        )

    # ------------------------------------------------------------------
    # Daily summary
    # ------------------------------------------------------------------
    async def generate_daily_summary(self, messages: list, mod_logs: list) -> str:
        system_prompt = (
            "Sen bir Telegram grubunun günlük özetçisisin. "
            "Türkçe yaz. Kısa, bilgilendirici ve eğlenceli özetle."
        )

        msg_text = "\n".join(
            f"- {m.get('username', 'Kullanıcı')}: {m.get('text', '')}"
            for m in (messages[-50:] if messages else [])
        ) or "Bugün kayda değer mesaj yok."

        mod_text = "\n".join(
            f"- {l.get('action', 'Ceza')}: {l.get('username', 'Kullanıcı')} ({l.get('reason', 'Kural ihlali')})"
            for l in (mod_logs[-20:] if mod_logs else [])
        ) or "Kural ihlali olmadı."

        prompt = (
            "Aşağıdaki bilgilere göre grubun günlük özetini hazırla:\n\n"
            f"💬 Mesajlar:\n{msg_text}\n\n"
            f"🛡 Moderasyon:\n{mod_text}\n\n"
            "Format: Ana konular, dikkat çeken olaylar, en aktif kişiler."
        )

        result = await self.generate(prompt, system_prompt)
        return result or "Bugün grupta genel olarak sakin bir gün geçti."


# Singleton
ai_service = AIService()
