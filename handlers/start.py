"""Start and help command handlers — Turkish."""

from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message

router = Router(name="start")


@router.message(Command("start"))
async def cmd_start(message: Message) -> None:
    await message.answer(
        "👋 <b>Merhaba! Ben Gelişmiş Grup Yönetim ve Eğlence Botuyum.</b>\n\n"
        "Grup düzenini sağlamak, eğlenmek ve güvenliği korumak için 7/24 hizmetinizdeyim!\n\n"
        "🛡️ <b>Yönetici / Moderasyon Komutları:</b>\n"
        "• <code>/moderation</code> — Detaylı yönetici kılavuzunu açar\n"
        "• <code>/ban [@kullanıcı / ID] [sebep]</code> — Gruptan atmadan kalıcı yasaklar (yazma engeli)\n"
        "• <code>/unban [@kullanıcı / ID]</code> — Kullanıcının yasağını kaldırır\n"
        "• <code>/mute [@kullanıcı / ID] [dk] [sebep]</code> — Kullanıcıyı susturur (varsayılan 15 dk)\n"
        "• <code>/unmute [@kullanıcı / ID]</code> — Kullanıcının susturmasını kaldırır\n"
        "• <code>/kick [@kullanıcı / ID] [sebep]</code> — Kullanıcıyı gruptan atar (tekrar gelebilir)\n"
        "• <code>/warn [@kullanıcı / ID] [sebep]</code> — Uyarı verir (3 uyarıda 1 saat mute)\n\n"
        "🤖 <b>Kullanıcı & Eğlence Komutları:</b>\n"
        "• <code>/ai &lt;soru&gt;</code> — Yapay zekaya dilediğiniz soruyu sorun\n"
        "• <code>/fal</code> — Fal baktırın (Kahve, Tarot, Burç)\n"
        "• <code>/oyun</code> — Vampir-Köylü oyunu lobisi açın\n"
        "• <code>/help</code> — Tüm komutları ve detaylı açıklamaları görün\n\n"
        "💡 <i>Ceza komutlarını mesaja <b>yanıt vererek (reply)</b>, <b>@kullanıcıadı</b> yazarak veya <b>ID</b> belirterek kullanabilirsiniz.</i>",
        parse_mode="HTML",
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    await message.answer(
        "📖 <b>TAM KOMUT VE KULLANIM REHBERİ</b>\n\n"
        "🛡️ <b>YÖNETİCİ & MODERASYON KOMUTLARI:</b>\n"
        "<i>(Mesaja yanıt vererek, @kullanıcıadı veya ID belirterek kullanılabilir)</i>\n"
        "• <code>/moderation</code> veya <code>/admin</code> — Yönetici kılavuzu ve kurallar\n"
        "• <code>/ban [@kullanıcı] [sebep]</code> — Kullanıcıyı gruptan atmadan kalıcı olarak yasaklar (yazma engeli)\n"
        "  └ Örnek: <code>/ban @vespera Spam</code> veya yanıtlayarak <code>/ban Spam</code>\n"
        "• <code>/unban [@kullanıcı / ID]</code> — Kullanıcının yasağını kaldırır, tekrar mesaj yazabilir\n"
        "  └ Örnek: <code>/unban @vespera</code> veya <code>/unban 123456789</code>\n"
        "• <code>/mute [@kullanıcı] [dakika] [sebep]</code> — Kullanıcıyı belirtilen süre susturur\n"
        "  └ Örnek: <code>/mute @vespera 30 Reklam</code> veya yanıtlayarak <code>/mute 30 Reklam</code>\n"
        "• <code>/unmute [@kullanıcı / ID]</code> — Susturulan kullanıcının cezasını kaldırır\n"
        "  └ Örnek: <code>/unmute @vespera</code> veya yanıtlayarak <code>/unmute</code>\n"
        "• <code>/kick [@kullanıcı] [sebep]</code> — Kullanıcıyı gruptan atar (tekrar katılabilir)\n"
        "  └ Örnek: <code>/kick @vespera Tartışma</code> veya yanıtlayarak <code>/kick Tartışma</code>\n"
        "• <code>/warn [@kullanıcı] [sebep]</code> — Kullanıcıya resmi uyarı verir (3 uyarıda 1 saat mute)\n"
        "  └ Örnek: <code>/warn @vespera Saygısızlık</code> veya yanıtlayarak <code>/warn Saygısızlık</code>\n\n"
        "🤖 <b>YAPAY ZEKA & EĞLENCE:</b>\n"
        "• <code>/ai &lt;soru&gt;</code> — Gemini yapay zekasına soru sorun (örn: <code>/ai İstanbul hava durumu</code>)\n"
        "• <code>/fal</code> — Fal menüsü (Kahve falı, Tarot falı, Günlük burç)\n"
        "• <code>/oyun</code> — Vampir-Köylü oyun lobisi oluşturur\n"
        "• <code>/katil</code> — Açık oyuna oyuncu olarak katılır\n"
        "• <code>/baslat</code> — Oyunu başlatır (Oyun kurucusu)\n"
        "• <code>/oyun_bitir</code> — Devam eden veya takılı kalan oyunu bitirir\n\n"
        "⚙️ <b>OTOMATİK GÜVENLİK SİSTEMLERİ:</b>\n"
        "• <b>Katılım İsteği Onayı:</b> Linkle katılanlar admin onayı bekler; onaylayan yönetici ve saat diğer adminlere DM ile raporlanır.\n"
        "• <b>Küfür ve Hakaret Filtresi:</b> Ağır söyüş ve küfürler tespit edilip 15 dk susturulur.\n"
        "• <b>Medya & Video İndirici:</b> 3 dakikadan kısa TikTok/Reels/Shorts linkleri indirilip temiz mesaj olarak atılır.\n"
        "• <b>Kişisel Veri Koruması:</b> Kimlik, ehliyet, pasaport, kredi kartı fotoğrafları AI ile tespit edilip anında silinir.\n"
        "• <b>Yönetici Bildirimleri:</b> Tüm işlemler grup sahibine ve yöneticilere özel mesajla iletilir.",
        parse_mode="HTML",
    )
