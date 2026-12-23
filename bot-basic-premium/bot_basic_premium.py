# -*- coding: utf-8 -*-
"""
Bot Utama Basic/Premium (VIP/VVIP)
Konsep: Paket Basic & Premium dengan validasi subscription berbasis limit harian.
Tidak ada token deduction per scraping — semua termasuk dalam paket langganan.
"""
import os
import asyncio
import sys
import datetime
import logging
import pytz
import urllib.parse

if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.stderr.reconfigure(encoding="utf-8")

# pyrefly: ignore [missing-import]
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
# pyrefly: ignore [missing-import]
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ConversationHandler, ContextTypes, filters
)
from telegram.error import NetworkError, TimedOut, RetryAfter

import config
from database import crud
from services.subscription import (
    check_daily_limits,
    check_subscription,
    ensure_all_admins,
)

_root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _root_dir not in sys.path:
    sys.path.insert(0, _root_dir)
from free_scrapers.common import DATA_DIR, get_engine_status, get_twitter_cookies_path
from free_scrapers.data_formatter import (
    build_scrape_brief,
    esc_md,
    export_clean_csv,
    export_professional_xlsx,
    friendly_error,
)
from free_scrapers.osint_recon import run_osint_recon
from free_scrapers.tg_helpers import (
    acquire_instance_lock,
    check_rate_limit,
    claim_callback,
    edit_safe_md,
    release_user_job,
    reply_safe_md,
    sanitize_filename,
    send_safe_md,
    should_notify_cooldown,
    try_acquire_user_job,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("bot_main")
tz_wib = pytz.timezone(config.TZ)

# ──────────────────────────────────────────────────────────────────
# State ConversationHandler
# Basic & Premium: subscription-based, tidak ada token deduction per scraping.
# Exec Summary GRATIS untuk keduanya (termasuk dalam paket langganan).
# ──────────────────────────────────────────────────────────────────
(
    STATE_PLATFORM,
    STATE_SCRAPE_TYPE,    # TikTok: trending/hashtag/profile
    STATE_KEYWORD,
    STATE_LIMIT,
    STATE_YEARS_BACK,     # Twitter saja
    STATE_FORMAT,         # Pilih format output (CSV/JSON/TXT/Semua)
    STATE_EXEC_SUMMARY,   # Tanya PDF
    STATE_LANG,           # Pilih bahasa PDF laporan (id/en)
    STATE_CONFIRM,        # Konfirmasi akhir
    STATE_LIMIT_CUSTOM,   # Input limit manual
) = range(10)

def _build_limit_keyboard(tier: str, max_data: int):
    if tier == "basic":
        keyboard = [
            [InlineKeyboardButton("20", callback_data="limit_20"), InlineKeyboardButton("50", callback_data="limit_50"), InlineKeyboardButton("100", callback_data="limit_100")],
            [InlineKeyboardButton("250", callback_data="limit_250"), InlineKeyboardButton("500", callback_data="limit_500"), InlineKeyboardButton("750", callback_data="limit_750")],
            [InlineKeyboardButton(f"{max_data:,} ✅ Max", callback_data=f"limit_{max_data}")],
            [InlineKeyboardButton("✏️ Masukkan Jumlah Custom", callback_data="limit_custom")],
        ]
    else:
        keyboard = [
            [InlineKeyboardButton("20", callback_data="limit_20"), InlineKeyboardButton("50", callback_data="limit_50"), InlineKeyboardButton("100", callback_data="limit_100")],
            [InlineKeyboardButton("250", callback_data="limit_250"), InlineKeyboardButton("500", callback_data="limit_500"), InlineKeyboardButton("1.000", callback_data="limit_1000")],
            [InlineKeyboardButton("1.500", callback_data="limit_1500"), InlineKeyboardButton(f"{max_data:,} ✅ Max", callback_data=f"limit_{max_data}")],
            [InlineKeyboardButton("✏️ Masukkan Jumlah Custom", callback_data="limit_custom")],
        ]
    return InlineKeyboardMarkup(keyboard)

# ──────────────────────────────────────────────────────────────────
# Helper: tampilkan menu utama
# ──────────────────────────────────────────────────────────────────
def _build_start_text(user, user_data, tier, sisa_hari_str, limits, scheduled_active=0):
    uname    = esc_md(f"@{user.username}" if user.username else user.first_name or f"User {user.id}")
    tier_ico = "👑 BASIC (VIP)" if tier == "basic" else "💎 PREMIUM (VVIP)"

    status_lines = (
        f"👋 *Halo, {uname}*\n"
        f"Selamat datang di Layanan Data Scraper!\n\n"
        f"📊 *Status Langganan*\n"
        f"• User ID: `{user.id}`\n"
        f"• Tier: {tier_ico}\n"
        f"• Sisa Hari: {sisa_hari_str}\n"
        f"• Scrape Hari Ini: {user_data.daily_scrape_count} / {limits['max_scrapes']}\n"
    )

    if tier == "premium":
        status_lines += (
            f"• Data Hari Ini: {user_data.daily_data_count:,} / {limits['max_data_per_day']:,}\n"
            f"• Scheduled Jobs: {scheduled_active} aktif\n\n"
        )
    else:
        status_lines += (
            f"• Data Hari Ini: {user_data.daily_data_count:,} / {limits['max_data_per_day']:,}\n\n"
        )

    return (
        status_lines
        + "⏰ Reset harian: 00:00 WIB\n"
          "🔄 Auto-restart: 01:00 WIB\n\n"
          "⬇️ *Pilih menu di bawah ini:*"
    )

def _build_main_keyboard(tier: str):
    keyboard = [
        [
            InlineKeyboardButton("🔍 Mulai Scraping", callback_data="scrape_start")
        ],
        [
            InlineKeyboardButton("📊 Exec Summary", callback_data="menu_exec"),
            InlineKeyboardButton("📁 Riwayat",   callback_data="menu_history"),
        ],
        [
            InlineKeyboardButton("💬 Chat CS",   callback_data="menu_cs"),
            InlineKeyboardButton("📈 Status Akun", callback_data="menu_status"),
        ],
        [
            InlineKeyboardButton("⚙️ Pengaturan", callback_data="menu_settings"),
            InlineKeyboardButton("❓ Bantuan",   callback_data="menu_help"),
        ],
    ]
    return InlineKeyboardMarkup(keyboard)

def _sisa_hari_str(subscription_end, now):
    delta = subscription_end - now
    secs  = delta.total_seconds()
    if secs <= 0:
        return "Habis"
    if secs >= 86400:
        return f"{int(secs // 86400)} hari"
    return f"{int(secs // 3600)} jam {int((secs % 3600) // 60)} menit"

# ──────────────────────────────────────────────────────────────────
# /start
# ──────────────────────────────────────────────────────────────────
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    uid  = user.id
    if update.message and not check_rate_limit("bp_start", uid, cooldown=2.0):
        return

    ok, tier_or_msg = check_subscription(uid)
    if not ok:
        public_text = (
            "🤖 *SELAMAT DATANG DI LAYANAN DATA SCRAPER PREMIUM*\n\n"
            f"Halo, {esc_md(user.first_name)}! Saat ini Anda belum memiliki langganan aktif.\n\n"
            "Berikut adalah paket langganan yang kami tawarkan:\n\n"
            "👑 *TIER BASIC (VIP)* — Rp 15.000.000 / bln\n"
            "• 10 kali scrape / hari\n"
            "• Maks 1.000 data / scrape\n"
            "• Format: CSV & JSON\n"
            "• Gratis PDF Executive Summary\n\n"
            "💎 *TIER PREMIUM (VVIP)* — Rp 30.000.000 / bln\n"
            "• 20 kali scrape / hari\n"
            "• Maks 2.000 data / scrape\n"
            "• Format: CSV, JSON, Plain Text\n"
            "• Akses Prioritas & Dashboard Web\n"
            "• Gratis PDF Executive Summary Eksklusif\n\n"
            "Tertarik untuk mendaftar atau bertanya lebih lanjut? Silakan hubungi tim Admin kami."
        )
        
        # Format pre-filled message untuk admin
        cur_uname = user.username or f"user_{uid}"
        admin_msg = (
            f"Halo Admin, saya tertarik untuk berlangganan Bot KIIBOT.\n\n"
            f"Berikut data saya:\n"
            f"- User ID: {uid}\n"
            f"- Username: @{cur_uname}\n"
            f"- Nama: {user.first_name}\n\n"
            f"Mohon informasi cara pendaftarannya. Terima kasih."
        )
        encoded_msg = urllib.parse.quote(admin_msg)
        # Username admin dari config (tidak hardcode di kode)
        admin_target = config.ADMIN_USERNAME or "admin"
        admin_url = f"https://t.me/{admin_target}?text={encoded_msg}"

        keyboard = [
            [InlineKeyboardButton("💬 Hubungi Admin / Pendaftaran", url=admin_url)]
        ]
        
        await reply_safe_md(
            update.effective_message,
            public_text,
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
        if config.ADMIN_GROUP_CHAT_ID and should_notify_cooldown("bp_start_guest", uid, cooldown=1800.0):
            notif_text = (
                f"🔔 *Aktivitas User Baru*\n"
                f"User @{esc_md(cur_uname)} (ID: `{uid}`) membuka bot (/start) namun *belum berlangganan*."
            )
            context.application.create_task(
                send_safe_md(context.bot, config.ADMIN_GROUP_CHAT_ID, notif_text, parse_mode="Markdown")
            )
        return ConversationHandler.END

    tier = tier_or_msg
    user_data = crud.get_user_subscription(uid)

    # Update username jika berubah
    cur_uname = user.username or f"user_{uid}"
    if user_data.username != cur_uname:
        crud.create_or_update_subscription(
            uid=uid, username=cur_uname, tier=user_data.tier,
            start_date=user_data.subscription_start,
            end_date=user_data.subscription_end,
            tokens=user_data.tokens_remaining
        )
        user_data = crud.get_user_subscription(uid)

    # Reset harian jika hari baru
    today = datetime.datetime.now(tz_wib).date()
    if user_data.daily_reset_date != today:
        crud.reset_daily_counters(uid, today)
        user_data = crud.get_user_subscription(uid)

    now      = datetime.datetime.now(tz_wib).replace(tzinfo=None)
    sisa_str = _sisa_hari_str(user_data.subscription_end, now) if user_data.subscription_end else "Tidak diketahui"
    limits   = config.LIMITS[tier]

    # Hitung scheduled jobs aktif untuk tampilan Premium
    scheduled_active = 0
    if tier == "premium":
        scheduled_active = crud.get_active_scheduled_jobs_count(uid)

    teks    = _build_start_text(user, user_data, tier, sisa_str, limits, scheduled_active)
    markup  = _build_main_keyboard(tier)

    if update.message:
        await reply_safe_md(update.effective_message, teks, reply_markup=markup, parse_mode="Markdown")
        if config.ADMIN_GROUP_CHAT_ID and should_notify_cooldown("bp_start_user", uid, cooldown=1800.0):
            admin_notif = (
                f"🔔 *Aktivitas User*\n"
                f"User {esc_md(cur_uname)} (ID: `{uid}`) membuka bot (/start).\n"
                f"Tier: {tier.upper()} | Sisa Hari: {sisa_str}"
            )
            context.application.create_task(
                send_safe_md(context.bot, config.ADMIN_GROUP_CHAT_ID, admin_notif, parse_mode="Markdown")
            )
    else:
        await edit_safe_md(update.callback_query, teks, reply_markup=markup, parse_mode="Markdown")

    return ConversationHandler.END

# ──────────────────────────────────────────────────────────────────
# Tombol Non-Scraping
# ──────────────────────────────────────────────────────────────────
async def menu_button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:menu", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    data  = query.data

    if data == "menu_cs":
        cs_bot = config.CS_BOT_USERNAME or "cswarungosintbot"
        keyboard = [[InlineKeyboardButton("💬 Hubungi CS Bot", url=f"https://t.me/{cs_bot}")]]
        await edit_safe_md(
            query,
            "🛡️ *PUSAT BANTUAN & LAYANAN KLIEN*\n\n"
            "Layanan Customer Support kami tersedia melalui bot terpisah yang didukung oleh AI 24/7 dan Tim Live Agent.\n\n"
            f"👉 Silakan hubungi: @{esc_md(cs_bot)}",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard)
        )
    elif data == "menu_help":
        await edit_safe_md(
            query,
            "❓ *BANTUAN PENGGUNAAN BOT*\n\n"
            "📌 *Cara Scraping:*\n"
            "1. Tekan tombol *Mulai Scraping* lalu pilih platform.\n"
            "2. Masukkan keyword atau target.\n"
            "3. Masukkan jumlah data yang diinginkan.\n"
            "4. Pilih format output (CSV / JSON / Plain Text).\n"
            "5. Bot mengirimkan file hasil scraping.\n\n"
            "📌 *Executive Summary PDF:*\n"
            "• ✨ GRATIS untuk semua tier (Basic & Premium)\n"
            "• Ditawarkan otomatis setelah scraping selesai\n"
            "• Tersedia dalam 🇮🇩 Indonesia / 🇬🇧 English\n\n"
            "📌 *Tier:*\n"
            "• 👑 *Basic (VIP)* → scrape hingga 1.000 data/sesi\n"
            "• 💎 *Premium (VVIP)* → scrape hingga 2.000 data/sesi + fitur eksklusif\n\n"
            "_Ketik /start untuk kembali ke menu utama._",
            parse_mode="Markdown"
        )
    elif data == "menu_status":
        uid = query.from_user.id
        ok, tier_or_msg = check_subscription(uid)
        if not ok:
            await query.edit_message_text(f"❌ {tier_or_msg}")
            return
        user_data  = crud.get_user_subscription(uid)
        tier       = tier_or_msg
        limits     = config.LIMITS[tier]
        now        = datetime.datetime.now(tz_wib).replace(tzinfo=None)
        sisa       = _sisa_hari_str(user_data.subscription_end, now)
        tier_label = "👑 BASIC (VIP)" if tier == "basic" else "💎 PREMIUM (VVIP)"
        sisa_scrape = max(0, limits['max_scrapes'] - user_data.daily_scrape_count)
        sisa_data   = max(0, limits['max_data_per_day'] - user_data.daily_data_count)

        await query.edit_message_text(
            "📈 *STATUS AKUN & KUOTA*\n\n"
            f"• Tier: {tier_label}\n"
            f"• Masa Aktif: {sisa}\n\n"
            "📊 *Sisa Kuota Hari Ini:*\n"
            f"• Sisa Scrape: {sisa_scrape} kali (dari total {limits['max_scrapes']})\n"
            f"• Sisa Data: {sisa_data:,} baris (dari total {limits['max_data_per_day']:,})\n\n"
            "_Ketik /start untuk kembali ke menu utama._",
            parse_mode="Markdown"
        )
    elif data == "menu_history":
        uid = query.from_user.id
        logs = crud.get_user_logs(uid, limit=5)
        if not logs:
            teks_history = "📁 *RIWAYAT SCRAPING*\n\nBelum ada riwayat aktivitas scraping."
        else:
            teks_history = "📁 *RIWAYAT SCRAPING (5 Terakhir)*\n\n"
            for i, log in enumerate(logs, 1):
                t_str = log.created_at.strftime("%d %b %Y %H:%M") if getattr(log, "created_at", None) else "-"
                plat = (log.platform or "-").upper()
                teks_history += f"*{i}. {plat}* ({t_str})\n"
                teks_history += f"└ {log.data_count:,} data | Tipe: {log.log_type}\n"
        
        await query.edit_message_text(
            teks_history + "\n\n_Ketik /start untuk kembali._",
            parse_mode="Markdown"
        )
    elif data == "none":
        await query.answer("Menu Premium", show_alert=False)
    elif data == "menu_exec":
        await query.edit_message_text(
            "📊 *EXECUTIVE SUMMARY PDF*\n\n"
            "Fitur ini menghasilkan laporan analisis mendalam secara otomatis dari data scraping Anda.\n\n"
            "✨ *GRATIS* untuk semua pengguna Basic & Premium.\n"
            "• Anda akan diberikan opsi untuk membuat PDF ini *setelah* setiap proses scraping berhasil.\n"
            "• Laporan tersedia dalam 🇮🇩 Indonesia atau 🇬🇧 English.\n\n"
            "_Ketik /start untuk kembali ke menu utama._",
            parse_mode="Markdown"
        )
    elif data == "menu_settings":
        uid = query.from_user.id
        ok, tier_or_msg = check_subscription(uid)
        tier_label = "👑 BASIC (VIP)" if tier_or_msg == "basic" else "💎 PREMIUM (VVIP)" if ok else "-"
        
        await query.edit_message_text(
            "⚙️ *PENGATURAN AKUN*\n\n"
            f"👤 *User ID:* `{uid}`\n"
            f"🔰 *Tier Aktif:* {tier_label}\n\n"
            "🔔 *Notifikasi Laporan:* Aktif\n"
            "📄 *Format Default:* Tanya setiap kali\n\n"
            "_Ketik /start untuk kembali ke menu utama._",
            parse_mode="Markdown"
        )
    elif data == "scrape_start":
        keyboard = [
            [InlineKeyboardButton("📰 News",      callback_data="scrape_news")],
            [InlineKeyboardButton("🎵 TikTok",    callback_data="scrape_tiktok")],
            [InlineKeyboardButton("🐦 Twitter/X", callback_data="scrape_twitter")],
            [InlineKeyboardButton("📸 Instagram", callback_data="scrape_ig")],
            [InlineKeyboardButton("🔎 OSINT Username/Email", callback_data="menu_osint")],
            [InlineKeyboardButton("🔙 Kembali",   callback_data="back_main")],
        ]
        await query.edit_message_text(
            "🔍 *PILIH PLATFORM SCRAPING*\n\n"
            "Pilih platform yang ingin Anda scraping:",
            reply_markup=InlineKeyboardMarkup(keyboard),
            parse_mode="Markdown"
        )
    elif data == "menu_osint":
        await edit_safe_md(
            query,
            "🔎 *OSINT RECON (USERNAME & EMAIL)*\n\n"
            "Lacak jejak akun publik lintas ratusan platform atau cek layanan terdaftar dari sebuah email:\n\n"
            "• Username: `/osint username_target`\n"
            "• Email: `/osint target@domain.com`\n\n"
            "_Ketik perintah di atas langsung di chat, atau /start untuk kembali._",
            parse_mode="Markdown"
        )
    elif data == "back_main":
        await start(update, context)
    else:
        await query.answer("Menu tidak dikenali.", show_alert=True)

# ──────────────────────────────────────────────────────────────────
# Conversation: Scraping Flow
# ──────────────────────────────────────────────────────────────────
async def conv_entry_news(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    uid = query.from_user.id
    ok, msg = check_subscription(uid)
    if not ok:
        await query.edit_message_text(f"❌ {msg}\nKetik /start untuk info lebih lanjut.")
        return ConversationHandler.END

    context.user_data["platform"] = "news"
    limits = config.LIMITS[msg]
    max_kw = limits.get("max_keywords", 5)

    await query.edit_message_text(
            "📰 *SCRAPING BERITA*\n\n"
            f"Masukkan keyword berita (pisah koma, maks {max_kw} keyword).\n"
            "Contoh: `anies baswedan, pilkada 2024`\n\n"
            "_Ketik /batal untuk membatalkan._",
            parse_mode="Markdown"
        )
    return STATE_KEYWORD

async def conv_entry_tiktok(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    uid = query.from_user.id
    ok, msg = check_subscription(uid)
    if not ok:
        await query.edit_message_text(f"❌ {msg}\nKetik /start untuk info lebih lanjut.")
        return ConversationHandler.END

    context.user_data["platform"] = "tiktok"
    keyboard = [
        [InlineKeyboardButton("🔥 Trending/Search", callback_data="tt_trending")],
        [InlineKeyboardButton("#️⃣ Hashtag",         callback_data="tt_hashtag")],
        [InlineKeyboardButton("👤 Profile",          callback_data="tt_profile")],
        [InlineKeyboardButton("🔙 Batal",            callback_data="tt_cancel")],
    ]
    await query.edit_message_text(
        "🎵 *SCRAPING TIKTOK*\n\n"
        "Pilih jenis scraping:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown"
    )
    return STATE_SCRAPE_TYPE

async def conv_entry_twitter(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    uid = query.from_user.id
    ok, msg = check_subscription(uid)
    if not ok:
        await query.edit_message_text(f"❌ {msg}\nKetik /start untuk info lebih lanjut.")
        return ConversationHandler.END

    context.user_data["platform"] = "twitter"
    limits = config.LIMITS[msg]
    max_kw = limits.get("max_keywords", 5)
    await query.edit_message_text(
        "🐦 *SCRAPING TWITTER/X*\n\n"
        f"Masukkan keyword Twitter (pisah koma, maks {max_kw} keyword).\n"
        "Contoh: `jokowi, IKN, pemilu 2024`\n\n"
        "_Ketik /batal untuk membatalkan._",
        parse_mode="Markdown"
    )
    return STATE_KEYWORD

async def conv_entry_ig(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    uid = query.from_user.id
    ok, msg = check_subscription(uid)
    if not ok:
        await query.edit_message_text(f"❌ {msg}\nKetik /start untuk info lebih lanjut.")
        return ConversationHandler.END

    context.user_data["platform"] = "instagram"
    await query.edit_message_text(
        "📸 *SCRAPING INSTAGRAM*\n\n"
        "Masukkan target Instagram:\n"
        "• Username: `@namaakun` atau `namaakun`\n"
        "• Hashtag: `#topik` atau `topik`\n"
        "• URL Profile: `https://www.instagram.com/namaakun/`\n\n"
        "_Ketik /batal untuk membatalkan._",
        parse_mode="Markdown"
    )
    return STATE_KEYWORD

# STATE_SCRAPE_TYPE — hanya untuk TikTok
async def recv_tiktok_type(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    data  = query.data

    if data == "tt_cancel":
        await query.edit_message_text("❌ Scraping dibatalkan.\nKetik /start untuk kembali ke menu.")
        return ConversationHandler.END

    type_map = {"tt_trending": "trending", "tt_hashtag": "hashtag", "tt_profile": "profile"}
    context.user_data["scrape_type"] = type_map.get(data, "trending")
    s = context.user_data["scrape_type"]

    if s == "trending":
        prompt = "Masukkan kata kunci pencarian TikTok:"
        example = "`jokowi`, `masak mudah`, dll."
    elif s == "hashtag":
        prompt = "Masukkan hashtag TikTok (tanpa #):"
        example = "`fyp`, `viral`, `indonesia`, dll."
    else:
        prompt = "Masukkan username akun TikTok (tanpa @):"
        example = "`namaakun`"

    await query.edit_message_text(
        f"🎵 *TikTok — {s.capitalize()}*\n\n"
        f"{prompt}\nContoh: {example}\n\n"
        "_Ketik /batal untuk membatalkan._",
        parse_mode="Markdown"
    )
    return STATE_KEYWORD

# STATE_KEYWORD
async def recv_keyword(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid      = update.effective_user.id
    text     = update.effective_message.text.strip()
    platform = context.user_data.get("platform", "")

    ok, tier_or_msg = check_subscription(uid)
    if not ok:
        await update.effective_message.reply_text(f"❌ {tier_or_msg}")
        return ConversationHandler.END

    tier   = tier_or_msg
    limits = config.LIMITS[tier]
    max_kw = limits.get("max_keywords", 5)

    if platform in ("news", "twitter"):
        kws = [k.strip() for k in text.split(",") if k.strip()]
        if not kws:
            await update.effective_message.reply_text("❌ Keyword tidak boleh kosong. Coba lagi:")
            return STATE_KEYWORD
        if len(kws) > max_kw:
            await update.effective_message.reply_text(
                f"❌ Tier {tier.upper()} hanya mendukung maks {max_kw} keyword.\n"
                f"Masukkan ulang (pisah koma, maks {max_kw}):"
            )
            return STATE_KEYWORD
        context.user_data["keywords"] = kws
    else:
        # Instagram/TikTok: satu target
        context.user_data["keywords"] = [text]

    max_data = limits["max_data_per_scrape"]

    if platform == "twitter":
        await update.effective_message.reply_text(
            "📅 *Periode Pengambilan Data*\n\n"
            "Berapa tahun ke belakang? (0 = semua waktu, maks 5)\n"
            "Masukkan angka (0-5):",
            parse_mode="Markdown"
        )
        return STATE_YEARS_BACK

    keyboard = _build_limit_keyboard(tier, max_data)
    if tier == "premium":
        tier_text = f"💎 PREMIUM (VVIP) — Maks {max_data:,} data/sesi"
    else:
        tier_text = f"👑 BASIC (VIP) — Maks {max_data:,} data/sesi"

    await update.effective_message.reply_text(
        f"📊 *Jumlah Data*\n{tier_text}\n\n"
        f"Pilih jumlah data yang ingin di-scrape atau masukkan angka custom:",
        reply_markup=keyboard,
        parse_mode="Markdown"
    )
    return STATE_LIMIT

# STATE_YEARS_BACK (Twitter only)
async def recv_years_back(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid    = update.effective_user.id
    text   = update.effective_message.text.strip()

    ok, tier_or_msg = check_subscription(uid)
    if not ok:
        await update.effective_message.reply_text(f"❌ {tier_or_msg}")
        return ConversationHandler.END

    try:
        yb = int(text)
        if yb < 0 or yb > 5:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("❌ Masukkan angka 0-5:")
        return STATE_YEARS_BACK

    context.user_data["years_back"] = yb
    limits   = config.LIMITS[tier_or_msg]
    max_data = limits["max_data_per_scrape"]

    keyboard = _build_limit_keyboard(tier_or_msg, max_data)
    if tier_or_msg == "premium":
        tier_text = f"💎 PREMIUM (VVIP) — Maks {max_data:,} data/sesi"
    else:
        tier_text = f"👑 BASIC (VIP) — Maks {max_data:,} data/sesi"

    await update.effective_message.reply_text(
        f"📊 *Jumlah Tweet*\n{tier_text}\n\n"
        f"Pilih jumlah data yang ingin di-scrape atau masukkan angka custom:",
        reply_markup=keyboard,
        parse_mode="Markdown"
    )
    return STATE_LIMIT

# STATE_LIMIT
async def recv_limit_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    data = query.data
    uid = query.from_user.id

    ok, tier_or_msg = check_subscription(uid)
    if not ok:
        await query.edit_message_text(f"❌ {tier_or_msg}")
        return ConversationHandler.END
    
    tier = tier_or_msg
    limits = config.LIMITS[tier]
    max_data = limits["max_data_per_scrape"]

    if data == "limit_custom":
        await query.edit_message_text(
            f"✏️ *Masukkan Jumlah Custom*\n\n"
            f"Maksimal per sesi: {max_data:,} data\n"
            f"Masukkan angka (1 - {max_data:,}):",
            parse_mode="Markdown"
        )
        return STATE_LIMIT_CUSTOM

    limit_str = data.replace("limit_", "")
    try:
        limit = int(limit_str)
    except ValueError:
        limit = 100

    return await _process_limit(limit, update, context, query=query)

# STATE_LIMIT_CUSTOM
async def recv_limit_custom(update: Update, context: ContextTypes.DEFAULT_TYPE):
    uid  = update.effective_user.id
    text = update.effective_message.text.strip()

    ok, tier_or_msg = check_subscription(uid)
    if not ok:
        await update.effective_message.reply_text(f"❌ {tier_or_msg}")
        return ConversationHandler.END

    tier     = tier_or_msg
    limits   = config.LIMITS[tier]
    max_data = limits["max_data_per_scrape"]

    try:
        limit = int(text)
        if limit < 1 or limit > max_data:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text(f"❌ Masukkan angka valid antara 1 - {max_data:,}:")
        return STATE_LIMIT_CUSTOM

    return await _process_limit(limit, update, context, query=None)

async def _process_limit(limit: int, update: Update, context: ContextTypes.DEFAULT_TYPE, query=None):
    uid = update.effective_user.id if not query else query.from_user.id
    ok, tier_or_msg = check_subscription(uid)
    if not ok:
        if query:
            await query.edit_message_text(f"❌ {tier_or_msg}")
        else:
            await update.effective_message.reply_text(f"❌ {tier_or_msg}")
        return ConversationHandler.END

    tier = tier_or_msg

    context.user_data["limit"] = limit
    context.user_data["tier"] = tier

    # Tanya pilihan format output
    if tier == "premium":
        keyboard = [
            [
                InlineKeyboardButton("📊 Excel (.xlsx)", callback_data="fmt_xlsx"),
                InlineKeyboardButton("📄 CSV",           callback_data="fmt_csv"),
            ],
            [
                InlineKeyboardButton("📋 JSON",          callback_data="fmt_json"),
                InlineKeyboardButton("📝 Plain Text",    callback_data="fmt_txt"),
            ],
            [
                InlineKeyboardButton("📦 Semua Format (Lengkap)", callback_data="fmt_all"),
            ],
        ]
    else:
        keyboard = [
            [
                InlineKeyboardButton("📊 Excel (.xlsx)", callback_data="fmt_xlsx"),
                InlineKeyboardButton("📄 CSV",           callback_data="fmt_csv"),
            ],
            [
                InlineKeyboardButton("📋 JSON",          callback_data="fmt_json"),
                InlineKeyboardButton("📦 Semua Format",  callback_data="fmt_all"),
            ],
        ]

    text = (
        f"✅ Target dan Limit ({limit:,} data) tersimpan.\n\n"
        f"Pilih format file output yang ingin diunduh:"
    )

    if query:
        await edit_safe_md(query, text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    else:
        await reply_safe_md(update.effective_message, text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
        
    return STATE_FORMAT

# STATE_FORMAT
async def recv_format_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    
    context.user_data["fmt"] = query.data
    tier = context.user_data.get("tier", "basic")
    tier_label = "👑 BASIC (VIP)" if tier == "basic" else "💎 PREMIUM (VVIP)"

    keyboard = [
        [
            InlineKeyboardButton("📄 Ya, Generate PDF!", callback_data="exec_yes"),
            InlineKeyboardButton("⏭ Lewati",              callback_data="exec_no"),
        ]
    ]
    await query.edit_message_text(
        f"📊 Ingin generate *Executive Summary PDF*?\n"
        f"✨ *GRATIS* — Termasuk dalam paket {tier_label}\n\n"
        f"Laporan analisis mendalam berbasis data scraping yang akan dijalankan.",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown"
    )
    return STATE_EXEC_SUMMARY

# STATE_EXEC_SUMMARY
async def recv_exec_summary(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()

    if query.data == "exec_no":
        context.user_data["exec_yes"] = False
        return await _show_confirm_dialog(query, context)

    context.user_data["exec_yes"] = True
    keyboard = [
        [
            InlineKeyboardButton("🇮🇩 Indonesia", callback_data="lang_id"),
            InlineKeyboardButton("🇬🇧 English",   callback_data="lang_en"),
        ]
    ]
    await query.edit_message_text(
        "📄 *PILIH BAHASA LAPORAN*\n\n"
        "Pilih bahasa untuk Executive Summary PDF Anda:",
        reply_markup=InlineKeyboardMarkup(keyboard),
        parse_mode="Markdown"
    )
    return STATE_LANG

# STATE_LANG
async def recv_lang_choice(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:conv", ttl=2.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    
    context.user_data["lang"] = "id" if query.data == "lang_id" else "en"
    return await _show_confirm_dialog(query, context)

async def _show_confirm_dialog(query, context):
    platform   = context.user_data.get("platform", "")
    keywords   = context.user_data.get("keywords", [])
    scrape_type= context.user_data.get("scrape_type", "")
    years_back = context.user_data.get("years_back", 0)
    limit      = context.user_data.get("limit", 100)
    fmt        = context.user_data.get("fmt", "fmt_csv")
    exec_yes   = context.user_data.get("exec_yes", False)
    lang       = context.user_data.get("lang", "id")

    plat_label = {
        "news": "📰 Berita",
        "tiktok": f"🎵 TikTok — {scrape_type.capitalize()}",
        "twitter": "🐦 Twitter/X",
        "instagram": "📸 Instagram",
    }.get(platform, platform)

    kw_display = esc_md(", ".join(keywords))
    years_str  = f"\n• Periode : {years_back} tahun ke belakang" if years_back > 0 else ""
    fmt_label  = {"fmt_xlsx": "Excel (.xlsx)", "fmt_csv": "CSV", "fmt_json": "JSON", "fmt_txt": "Plain Text", "fmt_all": "Semua Format"}.get(fmt, fmt)
    exec_label = f"Ya (Bahasa {'Indonesia' if lang=='id' else 'English'})" if exec_yes else "Tidak"

    confirm_text = (
        f"✅ *KONFIRMASI AKHIR*\n\n"
        f"• Platform: {plat_label}\n"
        f"• Target: {kw_display}{years_str}\n"
        f"• Jumlah: {limit:,} data\n"
        f"• Format: {fmt_label}\n"
        f"• PDF Exec: {exec_label}\n\n"
        f"Mulai scraping sekarang?"
    )
    keyboard = [
        [
            InlineKeyboardButton("✅ YA, Mulai Scraping!", callback_data="confirm_yes"),
            InlineKeyboardButton("❌ Batal",               callback_data="confirm_no"),
        ]
    ]
    await edit_safe_md(query, confirm_text, reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")
    return STATE_CONFIRM

# STATE_CONFIRM
async def recv_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="bp:confirm", ttl=3.0):
        try: await query.answer()
        except Exception: pass
        return
    await query.answer()
    uid   = query.from_user.id

    if query.data == "confirm_no":
        await edit_safe_md(query, "❌ Scraping dibatalkan.\nKetik /start untuk kembali ke menu.", parse_mode=None)
        context.user_data.clear()
        return ConversationHandler.END

    limit = context.user_data.get("limit", 100)
    tier  = context.user_data.get("tier", "basic")

    # Validasi limit harian
    ok, msg = check_daily_limits(uid, tier, limit)
    if not ok:
        await edit_safe_md(query, f"❌ {msg}", parse_mode=None)
        context.user_data.clear()
        return ConversationHandler.END

    if not try_acquire_user_job("bp_scrape", uid, ttl=600.0):
        await edit_safe_md(query, "⏳ Proses scraping Anda sebelumnya masih berjalan. Mohon tunggu hingga selesai.", parse_mode=None)
        context.user_data.clear()
        return ConversationHandler.END

    await edit_safe_md(
        query,
        "⏳ Sedang memproses scraping di background...\n\n"
        "Anda dapat menutup percakapan ini. Bot akan mengirimkan file hasil scraping dan laporan (jika ada) saat selesai.\n"
        "Proses ini bisa memakan waktu 1-5 menit.",
        parse_mode=None
    )

    # Spawn background task menggunakan PTB API resmi (v20+)
    # context.application.create_task() memastikan task terdaftar ke lifecycle PTB
    context.application.create_task(_run_scrape_and_send(context.bot, uid, context.user_data.copy()))
    
    context.user_data.clear()
    return ConversationHandler.END

async def _run_scrape_and_send(bot, uid, user_data):
    try:
        await _run_scrape_and_send_inner(bot, uid, user_data)
    finally:
        release_user_job("bp_scrape", uid)


async def _run_scrape_and_send_inner(bot, uid, user_data):
    platform   = user_data.get("platform")
    keywords   = user_data.get("keywords", [])
    limit      = user_data.get("limit", 100)
    scrape_type= user_data.get("scrape_type", "trending")
    years_back = user_data.get("years_back", 0)
    tier       = user_data.get("tier", "basic")
    fmt        = user_data.get("fmt", "fmt_csv")
    exec_yes   = user_data.get("exec_yes", False)
    lang       = user_data.get("lang", "id")

    loop = asyncio.get_running_loop()
    try:
        result = await loop.run_in_executor(
            None, _run_scraping, platform, keywords, limit, scrape_type, years_back, str(uid)
        )
    except Exception as e:
        logger.error(f"Scraping exception uid={uid}: {e}")
        result = {"success": False, "message": str(e)}

    if not result.get("success"):
        err_detail = result.get('message', 'Error tidak diketahui')
        logger.error(f"[SCRAPE GAGAL] uid={uid}: {err_detail}")
        safe_reason = esc_md(friendly_error(err_detail, platform))
        await bot.send_message(
            chat_id=uid,
            text=(
                "❌ *Scraping Gagal*\n"
                "━━━━━━━━━━━━━━━━━━━━━━\n"
                f"📌 *Keterangan:* {safe_reason}\n\n"
                "💡 Silakan cek ulang target/kata kunci, atau hubungi CS bila kendala berlanjut."
            ),
            parse_mode="Markdown"
        )
        return

    # ✅ Scraping SUKSES — update counter harian
    count = result.get("count", 0)
    crud.increment_usage(uid, count, 0)
    crud.log_activity(
        uid=uid, log_type="scrape", platform=platform, data_count=count, tokens_used=0,
        detail=f"keywords={', '.join(keywords)}, limit={limit}, dapat={count}"
    )

    df         = result.get("df")
    file_path  = result.get("csv_path", "")
    src_engine = result.get("source", "")
    kw_str     = ", ".join(keywords) if keywords else "-"

    # Kirim Intelligence Brief singkat & rapi terlebih dahulu
    if df is not None and not df.empty:
        brief_text = build_scrape_brief(
            df, platform=platform, keyword=kw_str, source_engine=src_engine, requested=limit
        )
        await send_safe_md(bot, uid, brief_text, parse_mode="Markdown")
    else:
        await bot.send_message(chat_id=uid, text="⏳ Scraping selesai! Menyiapkan dan mengirim file...")

    # Siapkan file output terstruktur sesuai pilihan format
    xlsx_path = ""
    csv_out   = ""
    json_path = ""
    txt_path  = ""
    if df is not None and not df.empty and file_path:
        try:
            base_path = os.path.splitext(file_path)[0]
            ext_orig  = os.path.splitext(file_path)[1].lower()

            if fmt in ("fmt_xlsx", "fmt_all"):
                if ext_orig == ".xlsx" and os.path.exists(file_path):
                    xlsx_path = file_path
                else:
                    xlsx_path = export_professional_xlsx(
                        df, f"{base_path}.xlsx", platform=platform, keyword=kw_str, source_engine=src_engine
                    )

            if fmt in ("fmt_csv", "fmt_all"):
                if ext_orig == ".csv" and os.path.exists(file_path):
                    csv_out = file_path
                else:
                    csv_out = export_clean_csv(df, f"{base_path}.csv")

            if fmt in ("fmt_json", "fmt_all"):
                json_path = f"{base_path}.json"
                df.to_json(json_path, orient="records", force_ascii=False, indent=2)

            if fmt in ("fmt_txt", "fmt_all") and tier == "premium":
                txt_path = f"{base_path}.txt"
                df.to_csv(txt_path, sep="\t", index=False, encoding="utf-8-sig")
        except Exception as e:
            logger.error(f"Gagal generate format tambahan: {e}")

    # Kirim file
    sent_any = False
    src_tag = f" | Engine: {src_engine}" if src_engine else ""
    try:
        for fpath, cap_prefix in [
            (xlsx_path, "📊 Excel Report (Ringkasan + Data)"),
            (csv_out,   "📄 CSV Terstruktur"),
            (json_path, "📋 JSON"),
            (txt_path,  "📝 Plain Text (TSV)"),
        ]:
            if fpath and os.path.exists(fpath):
                with open(fpath, "rb") as f:
                    await bot.send_document(
                        chat_id=uid,
                        document=f,
                        filename=os.path.basename(fpath),
                        caption=f"{cap_prefix} — {count:,} data{src_tag}",
                    )
                sent_any = True
        if not sent_any:
            await bot.send_message(chat_id=uid, text=f"✅ {count:,} data berhasil diproses, namun file tidak dapat dikirim.")
    except Exception as e:
        logger.error(f"Gagal kirim file: {e}")
        await bot.send_message(chat_id=uid, text=f"✅ Data {count:,} item diproses, tapi gagal dikirim: {e}")

    # Generate PDF jika yes
    if exec_yes and df is not None and not df.empty:
        await bot.send_message(chat_id=uid, text="⏳ Generating Executive Summary PDF... Mohon tunggu.")
        keyword  = "_".join(keywords[:2])
        try:
            from services.report_generator import generate_pdf_report
            pdf_path = await loop.run_in_executor(None, generate_pdf_report, df, keyword, tier, lang, config.OUTPUT_DIR)
            crud.log_activity(uid=uid, log_type="executive_summary", platform=platform, data_count=0, tokens_used=0, detail=f"keyword={keyword}, lang={lang}, tier={tier}")
            if pdf_path and os.path.exists(pdf_path):
                lang_label = "🇮🇩 Indonesia" if lang == "id" else "🇬🇧 English"
                tier_label = "💎 PREMIUM (VVIP)" if tier == "premium" else "👑 BASIC (VIP)"
                with open(pdf_path, "rb") as f:
                    await bot.send_document(
                        chat_id=uid, document=f, filename=os.path.basename(pdf_path),
                        caption=(f"📄 Executive Summary PDF selesai!\nTier   : {tier_label}\nBahasa : {lang_label}\n✨ GRATIS — Termasuk dalam paket langganan")
                    )
            else:
                await bot.send_message(chat_id=uid, text="❌ PDF gagal dibuat.")
        except Exception as e:
            logger.error(f"PDF error uid={uid}: {e}")
            await bot.send_message(chat_id=uid, text="❌ Gagal generate PDF. Tim kami telah mencatat masalah ini.")
            if config.ADMIN_GROUP_CHAT_ID:
                try:
                    await bot.send_message(
                        chat_id=config.ADMIN_GROUP_CHAT_ID,
                        text=f"🚨 *Gagal Generate PDF*\nUID: `{uid}`\nPlatform: `{platform}`\nTier: `{tier}`\nBahasa: `{lang}`\nError: `{str(e)[:500]}`",
                        parse_mode="Markdown"
                    )
                except Exception:
                    pass

    await bot.send_message(chat_id=uid, text="✅ Semua proses selesai! Ketik /start untuk menu utama.")

# ──────────────────────────────────────────────────────────────────
# Helper: jalankan scraping di thread terpisah (blocking)
# ──────────────────────────────────────────────────────────────────
def _run_scraping(platform, keywords, limit, scrape_type, years_back, uid_str):
    try:
        if platform == "news":
            from services.news_scraper import scrape_news
            return scrape_news(keywords=keywords, limit=limit, uid=uid_str)

        elif platform == "instagram":
            from services.instagram_scraper import scrape_instagram, scrape_instagram_multi
            target = keywords[0]
            if len(keywords) > 1:
                return scrape_instagram_multi(keywords, limit, uid=uid_str)
            return scrape_instagram(target=target, limit=limit, uid=uid_str)

        elif platform == "twitter":
            from services.twitter_scraper import scrape_twitter, scrape_twitter_multi
            if len(keywords) > 1:
                return scrape_twitter_multi(keywords=keywords, total_limit=limit, years_back=years_back, uid=uid_str)
            return scrape_twitter(keyword=keywords[0], limit=limit, years_back=years_back, uid=uid_str)

        elif platform == "tiktok":
            from services.tiktok_scraper import scrape_tiktok, scrape_tiktok_multi
            if len(keywords) > 1:
                return scrape_tiktok_multi(keywords=keywords, scrape_type=scrape_type, limit=limit, uid=uid_str)
            return scrape_tiktok(scrape_type=scrape_type, keyword=keywords[0], limit=limit, uid=uid_str)

        else:
            return {"success": False, "message": f"Platform tidak dikenal: {platform}"}
    except Exception as e:
        logger.exception(f"_run_scraping error: {e}")
        return {"success": False, "message": str(e)}

# ──────────────────────────────────────────────────────────────────
# Cancel handler
# ──────────────────────────────────────────────────────────────────
async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.effective_message.reply_text(
        "❌ Scraping dibatalkan.\nKetik /start untuk kembali ke menu utama."
    )
    return ConversationHandler.END

# ──────────────────────────────────────────────────────────────────
# Admin Commands
# ──────────────────────────────────────────────────────────────────
async def _notify_admin_group(context: ContextTypes.DEFAULT_TYPE, current_chat_id: int, message: str):
    """Kirim notifikasi ke grup admin jika command dilakukan di private chat."""
    if config.ADMIN_GROUP_CHAT_ID and current_chat_id != config.ADMIN_GROUP_CHAT_ID:
        try:
            await context.bot.send_message(
                chat_id=config.ADMIN_GROUP_CHAT_ID, 
                text=message, 
                parse_mode="Markdown"
            )
        except Exception as e:
            logger.error(f"Gagal kirim notif grup admin: {e}")

async def broadcast_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak.")
        return

    pesan = " ".join(context.args)
    if not pesan:
        await update.effective_message.reply_text("Format: `/broadcast Isi Pesan...`", parse_mode="Markdown")
        return

    users = crud.get_all_users()
    active_users = [u for u in users if u.is_active]
    
    if not active_users:
        await update.effective_message.reply_text("Tidak ada pengguna aktif untuk dibroadcast.")
        return
        
    await update.effective_message.reply_text(f"⏳ Mengirim broadcast ke {len(active_users)} pengguna aktif...")
    
    count = 0
    for u in active_users:
        try:
            await send_safe_md(
                context.bot,
                chat_id=u.uid,
                text=f"📢 *PENGUMUMAN PENTING*\n\n{esc_md(pesan)}\n\n_— Admin KIIBOT_",
                parse_mode="Markdown"
            )
            count += 1
            await asyncio.sleep(0.05)
        except Exception as e:
            logger.error(f"Gagal broadcast ke {u.uid}: {e}")
            
    await update.effective_message.reply_text(f"✅ Broadcast selesai! Terkirim ke {count}/{len(active_users)} pengguna.")


async def add_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak.")
        return

    args = context.args
    if len(args) < 2:
        await update.effective_message.reply_text("Format: /add_user <basic/premium> [trial] <uid>")
        return

    tier = args[0].lower()
    if tier not in ["basic", "premium"]:
        await update.effective_message.reply_text("Tier harus 'basic' atau 'premium'.")
        return

    is_trial = False
    if len(args) >= 3 and args[1].lower() == "trial":
        is_trial = True
        target_uid_str = args[2]
    else:
        target_uid_str = args[1]

    if not target_uid_str.isdigit():
        await update.effective_message.reply_text("UID harus berupa angka.")
        return

    target_uid = int(target_uid_str)
    days   = 3 if is_trial else config.SUBSCRIPTION_DAYS
    tokens = config.BASIC_TOKENS if tier == "basic" else config.PREMIUM_TOKENS
    now    = datetime.datetime.now(tz_wib).replace(tzinfo=None)
    end    = now + datetime.timedelta(days=days)

    crud.create_or_update_subscription(
        uid=target_uid, username=f"user_{target_uid}",
        tier=tier, start_date=now, end_date=end, tokens=tokens
    )
    tipe = "Trial (3 Hari)" if is_trial else "Regular (30 Hari)"
    msg = f"✅ User `{target_uid}` berhasil ditambahkan sebagai *{tier.upper()}* ({tipe}) oleh Admin."
    await update.effective_message.reply_text(msg, parse_mode="Markdown")
    await _notify_admin_group(context, update.effective_chat.id, f"📝 *Aktivitas Admin*\n{msg}")

async def add_tokens(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """[ADMIN] Tambah token legacy user (opsional, tidak mempengaruhi limit harian)."""
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak.")
        return
    args = context.args
    if len(args) < 2 or not args[0].isdigit() or not args[1].isdigit():
        await update.effective_message.reply_text("Format: /add_tokens <uid> <jumlah>")
        return
    target_uid  = int(args[0])
    token_add   = int(args[1])
    user_data   = crud.get_user_subscription(target_uid)
    if not user_data:
        await update.effective_message.reply_text(f"User {target_uid} tidak ditemukan.")
        return
    new_token = user_data.tokens_remaining + token_add
    crud.create_or_update_subscription(
        uid=target_uid, username=user_data.username, tier=user_data.tier,
        start_date=user_data.subscription_start, end_date=user_data.subscription_end,
        tokens=new_token
    )
    msg = f"✅ Token legacy user `{target_uid}` ditambah `{token_add}`.\nTotal sekarang: `{new_token}`"
    await update.effective_message.reply_text(msg, parse_mode="Markdown")
    await _notify_admin_group(context, update.effective_chat.id, f"📝 *Aktivitas Admin*\n{msg}")

async def list_users(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak.")
        return

    users         = crud.get_all_users()
    now           = datetime.datetime.now(tz_wib).replace(tzinfo=None)
    basic_active  = [u for u in users if u.tier == "basic"   and u.is_active]
    premium_active= [u for u in users if u.tier == "premium" and u.is_active]

    teks = "📋 DAFTAR USER AKTIF\n━━━━━━━━━━━━━━━━━━━━━━\n\n"

    def fmt_user(idx, u):
        if u.subscription_end:
            secs  = (u.subscription_end - now).total_seconds()
            sisa  = f"{int(secs//86400)} Hari" if secs >= 86400 else (f"{int(secs//3600)} Jam" if secs > 0 else "Habis")
        else:
            sisa = "Tidak diketahui"
        uname = f"@{u.username}" if u.username and not u.username.startswith("user_") else f"User {u.uid}"
        if u.subscription_end and u.subscription_start:
            dur  = (u.subscription_end - u.subscription_start).days
            tipe = "Trial (3 Hari)" if dur <= 5 else "Regular (30 Hari)"
            aktif_str = f"{u.subscription_start.strftime('%d %b %y')} → {u.subscription_end.strftime('%d %b %y')}"
        else:
            tipe = "Tidak diketahui"
            aktif_str = "-"
        return (
            f"{idx}. {uname} (ID: {u.uid})\n"
            f"   ├ Tipe  : {tipe}\n"
            f"   ├ Aktif : {aktif_str}\n"
            f"   └ Sisa  : {sisa} | Token: {u.tokens_remaining}\n"
        )

    teks += "👑 BASIC (VIP)\n"
    for i, u in enumerate(basic_active, 1): teks += fmt_user(i, u)
    teks += "\n💎 PREMIUM (VVIP)\n"
    for i, u in enumerate(premium_active, 1): teks += fmt_user(i, u)
    teks += f"\n━━━━━━━━━━━━━━━━━━━━━━\n📊 Total: {len(basic_active)} Basic | {len(premium_active)} Premium"
    await reply_safe_md(update.effective_message, teks, parse_mode=None)

async def activate_sub(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak."); return
    args = context.args
    if not args or not args[0].isdigit():
        await update.effective_message.reply_text("Format: /activate_sub <uid>"); return
    
    uid = int(args[0])
    if not crud.get_user_subscription(uid):
        await update.effective_message.reply_text(f"❌ User `{uid}` tidak ditemukan di database.", parse_mode="Markdown"); return
    crud.activate_subscription(uid)
    msg = f"✅ Langganan UID `{uid}` telah *diaktifkan*."
    await update.effective_message.reply_text(msg, parse_mode="Markdown")
    await _notify_admin_group(context, update.effective_chat.id, f"📝 *Aktivitas Admin*\n{msg}")

async def deactivate_sub(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak."); return
    args = context.args
    if not args or not args[0].isdigit():
        await update.effective_message.reply_text("Format: /deactivate_sub <uid>"); return
        
    uid = int(args[0])
    if not crud.get_user_subscription(uid):
        await update.effective_message.reply_text(f"❌ User `{uid}` tidak ditemukan di database.", parse_mode="Markdown"); return
    crud.deactivate_subscription(uid)
    msg = f"✅ Langganan UID `{uid}` telah *dinonaktifkan*."
    await update.effective_message.reply_text(msg, parse_mode="Markdown")
    await _notify_admin_group(context, update.effective_chat.id, f"📝 *Aktivitas Admin*\n{msg}")

async def remove_user(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak.")
        return

    args = context.args
    if not args or not args[0].isdigit():
        await update.effective_message.reply_text("Format: /remove_user <uid>")
        return

    uid = int(args[0])
    success = crud.delete_subscription(uid)
    if success:
        msg = f"✅ User `{uid}` berhasil dihapus secara permanen dari database."
        await update.effective_message.reply_text(msg, parse_mode="Markdown")
        await _notify_admin_group(context, update.effective_chat.id, f"🗑️ *Aktivitas Admin*\n{msg}")
    else:
        await update.effective_message.reply_text(f"❌ User `{uid}` tidak ditemukan di database.", parse_mode="Markdown")

# ─────────────────────────────────────────────────────────────────────────────
# GLOBAL ERROR HANDLER
# ─────────────────────────────────────────────────────────────────────────────

async def global_error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    error = context.error

    # ── Abaikan error jaringan transient (Bad Gateway, Timeout, dll) ──
    # Error ini bukan bug kode, hanya gangguan jaringan sementara ke Telegram API.
    # PTB secara otomatis akan retry — tidak perlu spam ke admin.
    if isinstance(error, (NetworkError, TimedOut)):
        logger.warning(f"[NET] Transient network error (akan auto-retry): {error}")
        return
    if isinstance(error, RetryAfter):
        logger.warning(f"[NET] Telegram rate-limit, retry setelah {error.retry_after}s")
        return

    logger.error("Exception while handling an update:", exc_info=error)
    
    if update and update.effective_message:
        text = "⚠️ Maaf, terjadi kesalahan internal pada server kami saat memproses permintaanmu. Silakan lapor ke admin atau coba lagi nanti."
        try:
            await update.effective_message.reply_text(text)
        except Exception:
            pass
            
    if config.ADMIN_GROUP_CHAT_ID:
        pass # Admin notification disabled for general errors per user request

async def list_tiket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak.")
        return
        
    tickets = crud.get_open_tickets()
    if not tickets:
        await update.effective_message.reply_text("🎉 Tidak ada tiket keluhan yang terbuka. Semua aman!")
        return
        
    teks = "📋 *DAFTAR TIKET AKTIF*\n━━━━━━━━━━━━━━━━━━━━━━\n\n"
    for i, t in enumerate(tickets, 1):
        status = "Menunggu Balasan" if t.status == 'open' else "Sudah Dibalas"
        waktu = t.created_at.strftime("%d %b %Y %H:%M") if t.created_at else "-"
        teks += (
            f"*{i}. {t.ticket_id}* ({status})\n"
            f"   ├ Dari  : {esc_md(t.username)} (UID: `{t.uid}`)\n"
            f"   ├ Waktu : {waktu}\n"
            f"   └ Pesan : {esc_md((t.message or '')[:100])}...\n\n"
        )
    await reply_safe_md(update.effective_message, teks, parse_mode="Markdown")

async def osint_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Unified OSINT Recon: /osint <username_atau_email>."""
    uid = update.effective_user.id
    if not check_rate_limit("bp_osint", uid, cooldown=3.0):
        return
    if uid not in config.ADMIN_IDS:
        ok, err_msg = check_subscription(uid)
        if not ok:
            await update.effective_message.reply_text(f"❌ {err_msg}")
            return

    if not context.args:
        await update.effective_message.reply_text(
            "🔎 *OSINT RECON*\nGunakan:\n• `/osint username_target`\n• `/osint email@domain.com`",
            parse_mode="Markdown"
        )
        return

    if not try_acquire_user_job("bp_osint", uid, ttl=300.0):
        await update.effective_message.reply_text("⏳ Proses OSINT sebelumnya masih berjalan. Mohon tunggu hingga selesai.")
        return

    target = context.args[0].strip()
    msg_wait = await reply_safe_md(
        update.effective_message,
        f"⏳ Menjalankan OSINT Recon untuk `{esc_md(target)}`...\n_(Sherlock / Maigret / Holehe)_",
        parse_mode="Markdown"
    )
    try:
        loop = asyncio.get_running_loop()
        res = await loop.run_in_executor(None, run_osint_recon, target, config.OUTPUT_DIR, str(uid))
        if not res.get("success"):
            await edit_safe_md(msg_wait, f"❌ {res.get('message', 'Tidak ditemukan data.')}", parse_mode=None)
            return

        rows = res["results"]
        preview_lines = [f"• *{esc_md(r['site'])}*: `{r['url']}`" for r in rows[:20]]
        extra = f"\n_...dan {len(rows) - 20} lainnya di file CSV._" if len(rows) > 20 else ""
        await edit_safe_md(
            msg_wait,
            f"✅ *OSINT Recon Selesai* (`{esc_md(res['tool'])}`)\n"
            f"🎯 Target: `{esc_md(res['target'])}` ({res['kind']})\n"
            f"📊 Ditemukan: *{res['count']}* hasil\n\n"
            + "\n".join(preview_lines)
            + extra,
            parse_mode="Markdown",
            disable_web_page_preview=True,
        )
        if res.get("csv_path") and os.path.exists(res["csv_path"]):
            with open(res["csv_path"], "rb") as f:
                await update.effective_message.reply_document(
                    document=f,
                    filename=os.path.basename(res["csv_path"]),
                    caption=f"📎 OSINT Report — {res['target']} ({res['count']} hasil)",
                )
    finally:
        release_user_job("bp_osint", uid)


async def scraper_status_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """[ADMIN] Cek status seluruh hybrid scraper, OSINT tools, cookies, dan Docker services."""
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("⛔ Akses ditolak.")
        return
    st = get_engine_status()
    pkgs = st["packages"]
    pkg_lines = " ".join(f"{'✅' if ok else '❌'}`{name}`" for name, ok in pkgs.items())
    ap = st["apify_tokens"]
    teks = (
        f"⚙️ *STATUS HYBRID SCRAPER & OSINT*\n"
        f"• Mode: `{st['mode']}` | Proxy: {'✅' if st['proxy_configured'] else '⚪ Tidak diset'}\n"
        f"• Cookies.txt (yt-dlp/gallery-dl): {'✅' if st['cookies_txt'] else '⚪ Kosong'}\n"
        f"• Twitter/X Auth: {'✅' if st['twitter_auth'] else '⚪ Kosong'}\n"
        f"• Instagram Auth: {'✅' if st['ig_auth'] else '⚪ Kosong'}\n"
        f"• SearXNG ({esc_md(st['searxng_url'])}): {'✅ Aktif' if st['searxng_alive'] else '⚪ Tidak aktif'}\n"
        f"• RSS-Bridge ({esc_md(st['rss_bridge_url'])}): {'✅ Aktif' if st['rss_bridge_alive'] else '⚪ Tidak aktif'}\n"
        f"• Apify Fallback: TT={'✅' if ap['tiktok'] else '❌'} IG={'✅' if ap['instagram'] else '❌'} X={'✅' if ap['twitter'] else '❌'}\n\n"
        f"📦 *Modul Terpasang:*\n{pkg_lines}"
    )
    await reply_safe_md(update.effective_message, teks, parse_mode="Markdown")


async def set_cookies_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """[ADMIN] Simpan file cookies.txt / twitter_cookies.json yang di-reply atau dikirim."""
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("⛔ Akses ditolak.")
        return
    doc = update.effective_message.document
    if not doc and update.effective_message.reply_to_message:
        doc = update.effective_message.reply_to_message.document
    if not doc:
        await update.effective_message.reply_text(
            "📎 Reply file `cookies.txt` atau `twitter_cookies.json` dengan `/set_cookies`, "
            "atau kirim dokumen dengan caption `/set_cookies`.",
            parse_mode="Markdown"
        )
        return
    if doc.file_size and doc.file_size > 5 * 1024 * 1024:
        await update.effective_message.reply_text("❌ File cookies terlalu besar (maks 5 MB).")
        return
    fname = sanitize_filename(doc.file_name or "", default="cookies").lower()
    if fname.endswith(".json"):
        dest = get_twitter_cookies_path()
    elif fname.endswith(".txt"):
        dest = str(DATA_DIR / "cookies.txt")
    else:
        await update.effective_message.reply_text("❌ Format harus `.txt` (Netscape cookies) atau `.json` (Twitter cookies).")
        return
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    tg_file = await context.bot.get_file(doc.file_id)
    await tg_file.download_to_drive(dest)
    await reply_safe_md(update.effective_message, f"✅ Cookies disimpan ke `{dest}`.", parse_mode="Markdown")


async def history_tiket(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in config.ADMIN_IDS:
        await update.effective_message.reply_text("Akses ditolak.")
        return
        
    args = context.args
    uid = None
    if args and args[0].isdigit():
        uid = int(args[0])
        
    tickets = crud.get_closed_tickets(limit=10, uid=uid)
    if not tickets:
        msg = f"Belum ada history tiket untuk UID {uid}." if uid else "Belum ada history tiket yang ditutup."
        await update.effective_message.reply_text(msg)
        return
        
    teks = f"📁 *HISTORY TIKET (Maks 10)* {'[UID: '+str(uid)+']' if uid else ''}\n━━━━━━━━━━━━━━━━━━━━━━\n\n"
    for i, t in enumerate(tickets, 1):
        waktu = t.created_at.strftime("%d %b %Y %H:%M") if t.created_at else "-"
        admin_uname = t.admin_username or "Unknown"
        laporan = (t.admin_reply or "").replace('\n', ' ')
        if len(laporan) > 60:
            laporan = laporan[:60] + "..."
            
        teks += (
            f"*{i}. {t.ticket_id}*\n"
            f"   ├ Dari  : {esc_md(t.username)} (UID: `{t.uid}`)\n"
            f"   ├ Waktu : {waktu}\n"
            f"   ├ Admin : {esc_md(admin_uname)}\n"
            f"   └ Laporan : {esc_md(laporan)}\n\n"
        )
    await reply_safe_md(update.effective_message, teks, parse_mode="Markdown")

# ──────────────────────────────────────────────────────────────────
# main()
# ──────────────────────────────────────────────────────────────────
def main():
    if not config.BOT_TOKEN_BASIC_PREMIUM:
        print("❌ BOT_TOKEN_BASIC_PREMIUM belum diset di .env")
        return
    if not config.DB_URI:
        print("❌ DB_URI belum diset di .env!")
        print("   Contoh: DB_URI=sqlite:///./data/kiibot_premium.db")
        return

    if not acquire_instance_lock("kiibot_basic_premium", lock_dir=os.path.join(_root_dir, "data")):
        print("⚠️ Bot Basic/Premium sudah berjalan di proses lain. Keluar agar tidak bentrok/double.")
        return

    ensure_all_admins()

    app = (
        Application.builder()
        .token(config.BOT_TOKEN_BASIC_PREMIUM)
        .concurrent_updates(True)
        .connect_timeout(20)
        .read_timeout(25)
        .write_timeout(25)
        .get_updates_read_timeout(30)   # Toleransi lebih besar untuk long-polling
        .pool_timeout(30)
        .build()
    )

    # ConversationHandler untuk alur scraping
    conv_handler = ConversationHandler(
        entry_points=[
            CallbackQueryHandler(conv_entry_news,    pattern="^scrape_news$"),
            CallbackQueryHandler(conv_entry_tiktok,  pattern="^scrape_tiktok$"),
            CallbackQueryHandler(conv_entry_twitter, pattern="^scrape_twitter$"),
            CallbackQueryHandler(conv_entry_ig,      pattern="^scrape_ig$"),
        ],
        states={
            STATE_SCRAPE_TYPE: [
                CallbackQueryHandler(recv_tiktok_type, pattern="^tt_(trending|hashtag|profile|cancel)$"),
            ],
            STATE_KEYWORD: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, recv_keyword),
            ],
            STATE_YEARS_BACK: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, recv_years_back),
            ],
            STATE_LIMIT: [
                CallbackQueryHandler(recv_limit_choice, pattern="^limit_"),
            ],
            STATE_LIMIT_CUSTOM: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, recv_limit_custom),
            ],
            STATE_CONFIRM: [
                CallbackQueryHandler(recv_confirm, pattern="^confirm_(yes|no)$"),
            ],
            STATE_FORMAT: [
                CallbackQueryHandler(recv_format_choice, pattern="^fmt_(xlsx|csv|json|txt|all)$"),
            ],
            STATE_EXEC_SUMMARY: [
                CallbackQueryHandler(recv_exec_summary, pattern="^exec_(yes|no)$"),
            ],
            STATE_LANG: [
                CallbackQueryHandler(recv_lang_choice, pattern="^lang_(id|en)$"),
            ],
        },
        fallbacks=[CommandHandler("batal", cancel), CommandHandler("start", start)],
        allow_reentry=True,
    )

    # Handler umum (menu non-scraping)
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("add_user",       add_user))
    app.add_handler(CommandHandler("add_tokens",     add_tokens))
    app.add_handler(CommandHandler("list_users",     list_users))
    app.add_handler(CommandHandler("list_user",      list_users))
    app.add_handler(CommandHandler("activate_sub",   activate_sub))
    app.add_handler(CommandHandler("deactivate_sub", deactivate_sub))
    app.add_handler(CommandHandler("remove_user",    remove_user))
    app.add_handler(CommandHandler("del_user",       remove_user))
    app.add_handler(CommandHandler("broadcast",      broadcast_cmd))
    app.add_handler(CommandHandler("list_tiket",     list_tiket))
    app.add_handler(CommandHandler("list_ticket",    list_tiket))
    app.add_handler(CommandHandler("history_tiket",  history_tiket))
    app.add_handler(CommandHandler("historis_tiket", history_tiket))
    app.add_handler(CommandHandler("riwayat_tiket",  history_tiket))
    app.add_handler(CommandHandler("osint",          osint_cmd))
    app.add_handler(CommandHandler("scraper_status", scraper_status_cmd))
    app.add_handler(CommandHandler("set_cookies",    set_cookies_cmd))
    app.add_handler(MessageHandler(filters.Document.ALL & filters.CaptionRegex(r"^/set_cookies"), set_cookies_cmd))
    app.add_handler(conv_handler)
    app.add_handler(CallbackQueryHandler(menu_button_handler))

    # Register error handler
    app.add_error_handler(global_error_handler)

    print("🚀 Bot Basic/Premium aktif — polling...")
    app.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=True,   # Buang update lama saat restart
        poll_interval=0.1,
        timeout=30,
    )

if __name__ == "__main__":
    main()
