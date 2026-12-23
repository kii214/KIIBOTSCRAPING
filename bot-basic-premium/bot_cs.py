import asyncio
import datetime
import logging
import os
import re
import sys
from pathlib import Path
from telegram.error import NetworkError, TimedOut, RetryAfter
# pyrefly: ignore [missing-import]
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
# pyrefly: ignore [missing-import]
from telegram.ext import Application, CommandHandler, MessageHandler, CallbackQueryHandler, filters, ContextTypes

import config
from database import crud
from services.ai_responder import get_ai_response
from services.subscription import ensure_admin_subscription, ensure_all_admins

_root_dir = str(Path(__file__).resolve().parent.parent)
if _root_dir not in sys.path:
    sys.path.insert(0, _root_dir)
from free_scrapers.data_formatter import esc_md  # noqa: E402
from free_scrapers.tg_helpers import (  # noqa: E402
    acquire_instance_lock,
    check_rate_limit,
    claim_callback,
    edit_safe_md,
    reply_safe_md,
    send_safe_md,
    should_notify_cooldown,
)

# Pastikan direktori logs ada sebelum FileHandler dibuat
os.makedirs("logs", exist_ok=True)

logging.basicConfig(
    level=logging.INFO, 
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[
        logging.FileHandler("logs/bot_cs_debug.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("bot_cs")

# ID Grup Admin untuk meneruskan komplain.
# Aman dari IndexError jika ADMIN_IDS kosong.
ADMIN_GROUP_ID = config.ADMIN_GROUP_CHAT_ID or (config.ADMIN_IDS[0] if config.ADMIN_IDS else None)

# ──────────────────────────────────────────────────────────────────
# User Commands
# ──────────────────────────────────────────────────────────────────

async def start_cs(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    uid = user.id
    if not check_rate_limit("cs:start", uid, cooldown=2.0):
        return

    # Cek Tier user
    if uid in config.ADMIN_IDS:
        ensure_admin_subscription(uid)
    user_data = crud.get_user_subscription(uid)
    if not user_data or not user_data.is_active:
        await update.effective_message.reply_text("❌ Maaf, layanan Customer Service ini eksklusif untuk pengguna VIP/VVIP yang aktif.")
        return

    tier = user_data.tier
    tier_label = "💎 PREMIUM (VVIP)" if tier == "premium" else "👑 BASIC (VIP)"

    # Bersihkan history lama saat start baru
    context.user_data["history"] = []

    teks = (
        f"👋 *Halo, {esc_md(user.first_name)}!*\n"
        f"Selamat datang di Pusat Bantuan & Layanan Klien.\n\n"
        f"Sistem mendeteksi Anda sebagai klien dengan tier:\n"
        f"*{tier_label}*\n\n"
        f"Asisten AI kami siap membantu Anda 24/7. "
        f"Silakan ketik pertanyaan Anda secara bebas di kolom chat, "
        f"atau pilih menu cepat di bawah ini:"
    )

    keyboard = [
        [
            InlineKeyboardButton("🔍 Panduan Scraping", callback_data='faq_scrape'),
            InlineKeyboardButton("⚙️ Kendala Teknis", callback_data='faq_tech')
        ],
        [
            InlineKeyboardButton("💳 Info Billing", callback_data='faq_billing'),
            InlineKeyboardButton("📑 Format Laporan", callback_data='faq_report')
        ],
        [
            InlineKeyboardButton("📊 Tentang Paket", callback_data='faq_package'),
        ],
        [
            InlineKeyboardButton("💬 Tanya ke Admin (Live Agent)", callback_data='handoff_human')
        ]
    ]
    
    await reply_safe_md(update.effective_message, teks, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(keyboard))


async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    uid = user.id
    pesan = update.effective_message.text or update.effective_message.caption or "[Media Attachment]"

    if uid in config.ADMIN_IDS:
        ensure_admin_subscription(uid)
    user_data = crud.get_user_subscription(uid)
    if not user_data or not user_data.is_active:
        await update.effective_message.reply_text("❌ Maaf, layanan Customer Service ini eksklusif untuk pengguna VIP/VVIP yang aktif. Ketik /start di bot utama untuk info langganan.")
        return

    tier = user_data.tier
    uname = user.first_name

    # Cek apakah user sedang berada di state WAIT_TICKET_MSG
    if context.user_data.get('state') == 'WAIT_TICKET_MSG':
        context.user_data['state'] = None
        category = context.user_data.get('ticket_category') or 'Lainnya'
        context.user_data['ticket_category'] = None
        
        username_display = f"@{user.username}" if user.username else user.first_name
        ticket_id = crud.create_ticket(
            uid=uid,
            username=username_display,
            tier=tier,
            subject=f"[{category}] Permintaan Live Agent",
            message=pesan,
            category=category
        )
        
        await reply_safe_md(
            update.effective_message,
            f"✅ *Pesan Diterima*\n\n"
            f"Mohon ditunggu, kami sedang mencari agent admin yang tersedia (Tiket ID: `{ticket_id}`).",
            parse_mode="Markdown"
        )
        
        # Kirim notifikasi ke grup admin
        if ADMIN_GROUP_ID:
            try:
                # Membuat tag all admin
                admin_tags = " ".join([f"[Admin](tg://user?id={ad})" for ad in config.ADMIN_IDS])
                admin_text = (
                    f"🚨 *TIKET BARU MASUK* 🚨 {admin_tags}\n\n"
                    f"🎫 *ID:* `{ticket_id}`\n"
                    f"💎 *Tier:* {esc_md(tier.upper())}\n"
                    f"📑 *Kategori:* {esc_md(category)}\n\n"
                    f"_Tiket ini belum ada yang menangani. Siapa cepat dia dapat._"
                )
                
                keyboard = [[InlineKeyboardButton("🙋‍♂️ Ambil Tiket (Claim)", callback_data=f"claim_{ticket_id}_{update.effective_message.message_id}")]]
                reply_markup = InlineKeyboardMarkup(keyboard)
                
                await send_safe_md(
                    context.bot,
                    chat_id=ADMIN_GROUP_ID,
                    text=admin_text,
                    parse_mode="Markdown",
                    reply_markup=reply_markup
                )
            except Exception as e:
                logger.error(f"Gagal menyiapkan notif tiket: {e}")
        return

    # Cek apakah user sudah punya tiket yang open/replied
    existing_ticket = crud.get_ticket_by_uid(uid)
    if existing_ticket and existing_ticket.status in ['open', 'replied']:
        # Update timestamp pesan terakhir user (untuk inactivity tracking)
        crud.update_last_user_message(existing_ticket.ticket_id)
        # Teruskan pesan user ke admin yang handle tiket ini (Japri Admin)
        crud.append_conversation(existing_ticket.ticket_id, "user", pesan)
        
        assigned_admin_id = getattr(existing_ticket, 'assigned_admin_id', None)
        
        if assigned_admin_id:
            try:
                admin_text = (
                    f"📨 *BALASAN DARI USER*\n\n"
                    f"🎫 *ID Tiket:* `{existing_ticket.ticket_id}`\n"
                    f"👤 *Dari:* {esc_md(user.first_name)} (@{esc_md(user.username or '-')})\n\n"
                    f"📝 *Pesan:*\n{esc_md(pesan)}"
                )
                if update.effective_message.photo or update.effective_message.video or update.effective_message.document or update.effective_message.voice:
                    await context.bot.copy_message(
                        chat_id=assigned_admin_id,
                        from_chat_id=update.effective_chat.id,
                        message_id=update.effective_message.message_id,
                        caption=admin_text[:1024],
                        parse_mode="Markdown"
                    )
                else:
                    await send_safe_md(
                        context.bot,
                        chat_id=assigned_admin_id,
                        text=admin_text,
                        parse_mode="Markdown"
                    )
            except Exception as e:
                logger.error(f"Gagal mem-forward pesan user ke DM admin: {e}")
        else:
            # Tiket belum ada yang ambil, beri notifikasi tambahan ke Grup Admin agar admin tahu ada pesan susulan
            await update.effective_message.reply_text("⏳ Pesan tersimpan. Mohon tunggu sebentar, tiket Anda sedang dicarikan admin yang kosong.")
            if ADMIN_GROUP_ID:
                try:
                    await send_safe_md(
                        context.bot,
                        chat_id=ADMIN_GROUP_ID,
                        text=(
                            f"⚠️ *Pesan Susulan (Belum Di-Claim)*\n"
                            f"🎫 `{existing_ticket.ticket_id}`\n"
                            f"👤 {esc_md(user.first_name)}\n"
                            f"📝 _{esc_md(pesan)}_"
                        ),
                        parse_mode="Markdown"
                    )
                except Exception as e:
                    logger.error(f"Gagal notif pesan susulan ke grup: {e}")
            
        # Jangan dijawab AI
        return

    # Cek jika ada tiket open/pending, mungkin kita beri warning atau catat pesannya?
    # Untuk kesederhanaan: Biarkan user ngobrol dengan AI terus menerus. 
    # Jika dia mau lapor, klik tombol Handoff Human.

    # Ambil history percakapan sebelumnya
    if not check_rate_limit("cs:ai", uid, cooldown=0.8):
        return
    history = context.user_data.get("history", [])

    # Typing action agar terasa natural
    await context.bot.send_chat_action(chat_id=update.effective_chat.id, action='typing')

    loop = asyncio.get_running_loop()
    jawaban_ai = await loop.run_in_executor(None, get_ai_response, pesan, tier, uname, history)
    # Guard: jika AI offline / semua key habis, jawaban_ai bisa None
    if not jawaban_ai:
        jawaban_ai = (
            "⚠️ *Sistem AI sedang tidak tersedia sementara.*\n\n"
            "Mohon coba lagi dalam beberapa menit, atau gunakan tombol "
            "*Tanya ke Admin* untuk bantuan langsung."
        )
    jawaban_ai = jawaban_ai.replace("**", "*")
    
    # Update history: append interaksi user → model
    history.append({"role": "user", "parts": [pesan]})
    history.append({"role": "model", "parts": [jawaban_ai]})
    
    # Simpan max 10 turn (20 pesan) agar tidak terlalu berat / melebihi token limits
    if len(history) > 20:
        history = history[-20:]
    context.user_data["history"] = history

    await reply_safe_md(update.effective_message, jawaban_ai, parse_mode="Markdown")


async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not claim_callback(query, scope="cs:cb", ttl=3.0):
        try:
            await query.answer()
        except Exception:
            pass
        return
    await query.answer()

    user = query.from_user
    uid = user.id
    data = query.data

    if uid in config.ADMIN_IDS:
        ensure_admin_subscription(uid)
    user_data = crud.get_user_subscription(uid)
    if not user_data or not user_data.is_active:
        await query.message.reply_text("❌ Layanan tidak tersedia untuk akun ini.")
        return

    history = context.user_data.get("history", [])

    if data.startswith('ticket_cat_'):
        category = data.replace('ticket_cat_', '')
        context.user_data['ticket_category'] = category
        context.user_data['state'] = 'WAIT_TICKET_MSG'
        
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        now_wib = now_utc + datetime.timedelta(hours=7)
        hour = now_wib.hour
        
        tier = user_data.tier if user_data else "basic"
        
        extra_msg = ""
        if hour < 8 or hour >= 22:
            if tier == 'premium':
                extra_msg = "\n\n⚠️ *Di Luar Jam Operasional*\nSaat ini di luar jam kerja reguler (08.00 - 22.00 WIB). Sebagai klien *Premium*, tiket Anda akan diteruskan, namun respons bergantung pada ketersediaan admin piket."
            else:
                extra_msg = "\n\n⚠️ *Di Luar Jam Operasional*\nSaat ini tim kami sedang *offline* (jam kerja: 08.00 - 22.00 WIB). Anda tetap dapat membuat tiket, dan kami akan merespons secepatnya pada pukul 08.00 esok hari."

        await query.edit_message_text(
            f"📝 *Kategori: {category}*\n\n"
            f"Silakan ketikkan detail masalah atau pertanyaan yang ingin Anda sampaikan:{extra_msg}",
            parse_mode="Markdown"
        )
        return

    if data.startswith('csat_'):
        parts = data.split('_')
        ticket_id = parts[1]
        rating = int(parts[2])
        crud.update_ticket_rating(ticket_id, rating)
        await edit_safe_md(query, f"{esc_md(query.message.text)}\n\n🙏 *Terima kasih!* Penilaian {rating} Bintang Anda telah disimpan.", parse_mode="Markdown")
        return

    if data.startswith('reopen_'):
        ticket_id = data.split('_')[1]
        success = crud.reopen_ticket(ticket_id)
        if success:
            await query.edit_message_text(f"🔄 Tiket `{ticket_id}` berhasil dibuka kembali. Admin kami akan segera merespons.", parse_mode="Markdown")
            if ADMIN_GROUP_ID:
                try:
                    await context.bot.send_message(
                        chat_id=ADMIN_GROUP_ID,
                        text=f"🔄 *TIKET DI-REOPEN OLEH USER*\n🎫 ID: `{ticket_id}`\nMohon segera dicek kembali.",
                        parse_mode="Markdown"
                    )
                except:
                    pass
        else:
            await query.answer("❌ Gagal membuka kembali tiket.", show_alert=True)
        return

    if data.startswith('claim_'):
        # Format data: claim_{ticket_id}_{message_id}
        parts = data.split('_')
        ticket_id = parts[1]
        msg_id = parts[2] if len(parts) > 2 else None
        
        ticket = crud.get_ticket(ticket_id)
        if not ticket or ticket.status == 'closed':
            await query.answer("❌ Tiket sudah ditutup atau tidak ada.", show_alert=True)
            return
            
        if getattr(ticket, 'assigned_admin_id', None):
            await query.answer("⚠️ Tiket ini sudah diambil oleh admin lain.", show_alert=True)
            # Update UI to show who took it
            await edit_safe_md(query, f"{esc_md(query.message.text)}\n\n👨‍💻 *Tiket Telah Diambil*", parse_mode="Markdown")
            return
            
        admin_id = update.effective_user.id
        admin_name = update.effective_user.first_name
        
        success = crud.assign_ticket(ticket_id, admin_id)
        if success:
            await edit_safe_md(
                query,
                f"{esc_md(query.message.text)}\n\n"
                f"👨‍💻 *Di-handle oleh:* {esc_md(admin_name)}",
                parse_mode="Markdown"
            )
            
            try:
                admin_text = (
                    f"📨 *TIKET BARU DIAMBIL*\n\n"
                    f"🎫 *ID Tiket:* `{ticket_id}`\n"
                    f"👤 *Dari:* {esc_md(ticket.username)} (ID: `{ticket.uid}`)\n"
                    f"💎 *Tier:* {esc_md(ticket.tier)}\n\n"
                    f"📝 *Pesan Utama:*\n{esc_md(ticket.message)}\n\n"
                    f"💡 _Balas pesan ini langsung untuk chat dengan user. Ketik /close saat selesai._"
                )
                await send_safe_md(
                    context.bot,
                    chat_id=admin_id,
                    text=admin_text,
                    parse_mode="Markdown"
                )
                if msg_id and msg_id != '0':
                    try:
                        await context.bot.copy_message(
                            chat_id=admin_id,
                            from_chat_id=ticket.uid,
                            message_id=int(msg_id)
                        )
                    except Exception as e:
                        logger.error(f"Gagal copy message user: {e}")
                
                await query.answer("✅ Tiket berhasil diklaim! Cek DM Anda.")
            except Exception as e:
                logger.error(f"Gagal mengirim pesan claim ke DM admin: {e}")
                await query.answer("⚠️ Gagal ke DM. Pastikan Anda sudah START bot secara japri!", show_alert=True)

            # ── Notifikasi ke USER bahwa agent sudah ditemukan ──
            try:
                await context.bot.send_message(
                    chat_id=ticket.uid,
                    text=(
                        f"🎉 *Agent Ditemukan!*\n\n"
                        f"Tiket Anda `{ticket_id}` sedang ditangani oleh tim kami.\n"
                        f"Silakan lanjutkan mengetik pertanyaan atau pesan Anda langsung di sini — "
                        f"agent akan segera merespons! 💬"
                    ),
                    parse_mode="Markdown"
                )
            except Exception as e:
                logger.error(f"Gagal kirim notif 'agent ditemukan' ke user: {e}")
        else:
            await query.answer("❌ Gagal mengklaim tiket.", show_alert=True)
        return

    if data == 'handoff_human':
        # Cek apakah user sudah punya tiket yang open
        existing_ticket = crud.get_ticket_by_uid(uid)
        if existing_ticket and existing_ticket.status in ['open', 'replied']:
            await query.edit_message_text(
                f"⚠️ *Anda Memiliki Tiket Aktif*\n\n"
                f"Silakan ketikkan langsung pesan Anda di chat ini untuk membalas admin (Tiket ID: `{existing_ticket.ticket_id}`).",
                parse_mode="Markdown"
            )
            return

        await query.edit_message_text(
            "📝 *Tanya ke Admin*\n\n"
            "Silakan pilih kategori masalah Anda agar kami dapat membantu lebih cepat:",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("🛠️ Kendala Teknis / Error", callback_data="ticket_cat_Kendala Teknis")],
                [InlineKeyboardButton("💳 Tagihan & Pembayaran", callback_data="ticket_cat_Tagihan & Pembayaran")],
                [InlineKeyboardButton("💡 Pertanyaan Seputar Fitur", callback_data="ticket_cat_Bantuan Fitur")],
                [InlineKeyboardButton("📞 Lainnya", callback_data="ticket_cat_Lainnya")]
            ])
        )
                
    else:
        # Predefined beautiful markdown responses for FAQ
        faq_responses = {
            "faq_scrape": (
                "🔍 *Panduan Scraping Data*\n\n"
                "Proses scraping di KIIBOT sangat mudah. Berikut langkah-langkahnya:\n"
                "1. Buka bot utama dan ketik `/start`.\n"
                "2. Klik tombol *Mulai Scraping* dan pilih platform (News, TikTok, Twitter/X, Instagram).\n"
                "3. Masukkan target keyword, username, atau hashtag.\n"
                "4. Tentukan jumlah data yang ingin ditarik.\n"
                "5. Pilih format file output yang Anda inginkan (CSV/JSON).\n"
                "6. Selesai! Bot akan memproses dan langsung mengirimkan file hasil ke chat Anda."
            ),
            "faq_tech": (
                "⚙️ *Penanganan Kendala Teknis*\n\n"
                "Jika Anda mengalami kegagalan saat proses scraping, periksa hal berikut:\n"
                "• *Target Tidak Valid*: Pastikan ejaan keyword, username, atau hashtag sudah benar.\n"
                "• *Kuota Habis*: Cek sisa kuota harian Anda melalui menu *Status Akun* di bot utama.\n"
                "• *Gangguan Platform*: Terkadang sumber data sedang mengalami penyesuaian sistem sementara.\n\n"
                "*Solusi:* Silakan tunggu beberapa saat dan coba ulangi. Jika kendala berlanjut, gunakan tombol *Tanya ke Admin* untuk membuat tiket."
            ),
            "faq_billing": (
                "💳 *Informasi Billing & Perpanjangan*\n\n"
                "Masa aktif langganan Anda dapat dicek kapan saja melalui menu *Status Akun* di bot utama.\n\n"
                "• Reset kuota harian dilakukan otomatis setiap pukul *00:00 WIB*.\n"
                "• Sistem kami berbasis langganan flat (tidak ada token deduction per baris data).\n"
                "• Untuk perpanjangan masa aktif atau *upgrade tier*, silakan hubungi tim kami via tombol *Tanya ke Admin*."
            ),
            "faq_report": (
                "📑 *Format Laporan & Output*\n\n"
                "Kami menyediakan berbagai format output data sesuai kebutuhan Anda:\n"
                "• *CSV*: Optimal untuk analisis manual menggunakan Microsoft Excel atau Google Sheets.\n"
                "• *JSON*: Optimal untuk integrasi sistem, API, atau database pihak ketiga.\n"
                "• *Plain Text*: Tersedia khusus pengguna Premium.\n\n"
                "✨ *Executive Summary PDF*\n"
                "Laporan analitik instan berbasis AI. Fitur ini kami berikan secara *GRATIS* setelah setiap sesi scraping selesai."
            ),
            "faq_package": (
                "📊 *Perbandingan Fitur Paket*\n\n"
                "👑 *Tier Basic (VIP)*\n"
                "• 10 kali scrape/hari\n"
                "• Maks 1.000 data/sesi\n"
                "• 5 keywords per sesi\n"
                "• Harga: Rp 15.000.000 / bulan\n\n"
                "💎 *Tier Premium (VVIP)*\n"
                "• 20 kali scrape/hari\n"
                "• Maks 2.000 data/sesi\n"
                "• Maks 100 keywords per sesi\n"
                "• Harga: Rp 30.000.000 / bulan\n"
                "• Ekstra: Prioritas server & Laporan PDF dengan desain *STRICTLY CONFIDENTIAL*."
            )
        }

        if data in faq_responses:
            jawaban = faq_responses[data]
            # Simpan ke history seolah-olah user bertanya dan AI menjawab
            pertanyaan_user = "Tolong jelaskan info tentang " + data.split('_')[1]
            history.append({"role": "user", "parts": [pertanyaan_user]})
            history.append({"role": "model", "parts": [jawaban]})
            if len(history) > 20: history = history[-20:]
            context.user_data["history"] = history
            
            await query.edit_message_text(jawaban, parse_mode="Markdown")
        else:
            await query.answer("Menu tidak dikenali.")

# ──────────────────────────────────────────────────────────────────
# Admin Commands
# ──────────────────────────────────────────────────────────────────

async def my_tickets_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Command /mytickets — Admin lihat daftar tiket aktif yang mereka handle."""
    admin_id = update.effective_user.id

    # Hanya bisa diakses admin
    if admin_id not in config.ADMIN_IDS:
        return

    tickets = crud.get_tickets_by_admin(admin_id)

    if not tickets:
        await update.effective_message.reply_text(
            "📭 *Tidak ada tiket aktif.*\n\n"
            "Semua tiket yang Anda tangani sudah selesai atau belum ada yang Anda klaim.",
            parse_mode="Markdown"
        )
        return

    now = datetime.datetime.now()
    lines = [f"📋 *TIKET AKTIF ANDA* ({len(tickets)} tiket)\n{'━' * 28}"]

    for t in tickets:
        # Hitung berapa lama tiket sudah dibuka
        delta = now - t.created_at
        total_minutes = int(delta.total_seconds() / 60)
        if total_minutes < 60:
            durasi = f"{total_minutes} menit lalu"
        elif total_minutes < 1440:
            durasi = f"{total_minutes // 60} jam lalu"
        else:
            durasi = f"{total_minutes // 1440} hari lalu"

        # Status badge
        status_badge = "🟡 Menunggu" if t.status == 'open' else "🟢 Aktif"

        # Tier badge
        tier_badge = "💎 PREMIUM" if t.tier == 'premium' else "👑 BASIC"

        # Preview pesan (maks 80 karakter)
        preview = (t.message[:80] + "...") if len(t.message) > 80 else t.message

        lines.append(
            f"\n🎫 `{t.ticket_id}`\n"
            f"👤 {esc_md(t.username)} | {tier_badge}\n"
            f"📝 _{esc_md(preview)}_\n"
            f"⏱ Dibuka: {durasi}\n"
            f"📊 Status: {status_badge}"
        )

    lines.append(f"\n{'━' * 28}\n💡 _Reply pesan tiket di DM Anda untuk membalas user._")

    await reply_safe_md(update.effective_message, "\n".join(lines), parse_mode="Markdown")

async def handle_admin_reply(update: Update, context: ContextTypes.DEFAULT_TYPE):
    # Proses pesan jika berada di grup admin ATAU di DM salah satu admin
    is_admin_group = (update.effective_chat.id == ADMIN_GROUP_ID)
    is_admin_dm = (update.effective_chat.id in config.ADMIN_IDS)
    
    if not (is_admin_group or is_admin_dm):
        return
    
    if not update.effective_message.reply_to_message:
        return

    reply_to = update.effective_message.reply_to_message.text or update.effective_message.reply_to_message.caption or ""
    if not reply_to:
        return

    # Cari Ticket ID di dalam pesan yang di-reply
    match = re.search(r'(TKT-\d{8}-[A-Z0-9]{4})', reply_to)
        
    if not match:
        logger.error(f"[DEBUG] Reply regex gagal pada teks: {reply_to}")
        return
        
    ticket_id = match.group(1)
    logger.info(f"[DEBUG] Tiket ID ditemukan: {ticket_id}")
    admin_user = update.effective_user
    admin_real_uname = f"@{admin_user.username}" if admin_user.username else admin_user.first_name
    admin_alias = config.AGENT_ALIASES.get(admin_user.id, "Agent-Support")
    admin_msg = update.effective_message.text or update.effective_message.caption or ""
    
    # Jangan strip dulu di sini agar pengecekan /close tetap berfungsi
    original_msg = admin_msg.strip()
    
    ticket = crud.get_ticket(ticket_id)
    if not ticket or ticket.status == 'closed':
        await update.effective_message.reply_text(f"❌ Tiket `{ticket_id}` sudah ditutup atau tidak ditemukan.", parse_mode="Markdown")
        return

    uid = ticket.uid

    if original_msg.startswith("/close"):
        # Format: /close Judul Laporan | Bukti Laporan
        parts = original_msg.replace("/close", "").strip().split("|", 1)
        title = parts[0].strip() if len(parts) > 0 and parts[0].strip() else "Diselesaikan"
        proof = parts[1].strip() if len(parts) > 1 else "-"
        
        crud.close_ticket_with_report(ticket_id, admin_real_uname, title, proof)
        
        try:
            await send_safe_md(
                context.bot,
                chat_id=uid,
                text=(
                    f"✅ *Tiket Selesai*\n\n"
                    f"Terima kasih sudah menghubungi admin, kami selalu siap sedia untuk melayani Anda.\n\n"
                    f"🎫 *Ticket ID:* `{ticket_id}`\n"
                    f"📝 *Laporan Akhir:* {esc_md(title)}\n\n"
                    f"Bagaimana pelayanan kami terkait tiket ini? Silakan berikan penilaian Anda di bawah ini:"
                ),
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("⭐ 1", callback_data=f"csat_{ticket_id}_1"),
                        InlineKeyboardButton("⭐⭐ 2", callback_data=f"csat_{ticket_id}_2"),
                        InlineKeyboardButton("⭐⭐⭐ 3", callback_data=f"csat_{ticket_id}_3")
                    ],
                    [
                        InlineKeyboardButton("⭐⭐⭐⭐ 4", callback_data=f"csat_{ticket_id}_4"),
                        InlineKeyboardButton("⭐⭐⭐⭐⭐ 5", callback_data=f"csat_{ticket_id}_5")
                    ],
                    [
                        InlineKeyboardButton("🔄 Buka Kembali Tiket", callback_data=f"reopen_{ticket_id}")
                    ]
                ])
            )
            await update.effective_message.reply_text(f"✅ Tiket `{ticket_id}` berhasil ditutup.", parse_mode="Markdown")
            
            # Beri notifikasi ke Grup Utama
            if ADMIN_GROUP_ID and update.effective_chat.id != ADMIN_GROUP_ID:
                await send_safe_md(
                    context.bot,
                    chat_id=ADMIN_GROUP_ID,
                    text=(
                        f"✅ *TIKET SELESAI*\n\n"
                        f"🎫 *ID Tiket:* `{ticket_id}`\n"
                        f"👨‍💻 *Diselesaikan Oleh:* {esc_md(admin_real_uname)}\n"
                        f"📝 *Laporan Akhir:* {esc_md(title)} | {esc_md(proof)}"
                    ),
                    parse_mode="Markdown"
                )
        except Exception as e:
            logger.error(f"Gagal mengirim penutupan ke user: {e}")
            await update.effective_message.reply_text("⚠️ Tiket ditutup, tetapi gagal mengirim pesan ke user.")
    else:
        # Reply biasa
        admin_msg = re.sub(r'^/\S+\s*', '', original_msg).strip()
        
        if not admin_msg:
            await update.effective_message.reply_text("⚠️ Mohon sertakan teks jawaban atau command (teks tidak boleh kosong).")
            return
            
        is_first_reply = (ticket.status == 'open')
        crud.reply_ticket(ticket_id, admin_msg, admin_real_uname)
        crud.append_conversation(ticket_id, "admin", admin_msg)
        
        try:
            if is_first_reply:
                user_msg = (
                    f"🎉 *Selamat, agent telah ditemukan!*\n"
                    f"Agent yang merespons: {esc_md(admin_alias)}\n\n"
                    f"💬 *Balasan Agent:*\n{esc_md(admin_msg)}"
                )
            else:
                user_msg = f"💬 *Balasan Agent ({esc_md(admin_alias)}):*\n{esc_md(admin_msg)}"
                
            if update.effective_message.photo or update.effective_message.video or update.effective_message.document or update.effective_message.voice:
                await context.bot.copy_message(
                    chat_id=uid,
                    from_chat_id=update.effective_chat.id,
                    message_id=update.effective_message.message_id,
                    caption=user_msg[:1024],
                    parse_mode="Markdown"
                )
            else:
                await send_safe_md(
                    context.bot,
                    chat_id=uid,
                    text=user_msg,
                    parse_mode="Markdown"
                )
        except Exception as e:
            logger.error(f"Gagal mengirim pesan admin ke user: {e}")
            await update.effective_message.reply_text("⚠️ Gagal mengirim pesan ke user.")


async def handle_admin_reply_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    logger.info(f"[DEBUG] /reply command received. Chat ID: {update.effective_chat.id}, ADMIN_GROUP_ID: {ADMIN_GROUP_ID}")
    is_admin_group = (update.effective_chat.id == ADMIN_GROUP_ID)
    is_admin_dm = (update.effective_chat.id in config.ADMIN_IDS)
    
    if not (is_admin_group or is_admin_dm):
        logger.warning(f"Abaikan /reply, ID tidak cocok. {update.effective_chat.id} bukan admin.")
        return

    admin_user = update.effective_user
    admin_real_uname = f"@{admin_user.username}" if admin_user.username else admin_user.first_name
    admin_alias = config.AGENT_ALIASES.get(admin_user.id, "Agent-Support")

    # format: /reply TKT-12345678-ABCD pesan bla bla
    if not context.args or len(context.args) < 2:
        await update.effective_message.reply_text("⚠️ Format salah.\nGunakan: `/reply TKT-XXXXXX-XXXX pesan jawaban Anda`", parse_mode="Markdown")
        return

    ticket_id = context.args[0]
    admin_msg = " ".join(context.args[1:])

    # Hapus awalan slash jika admin secara tidak sengaja mengetiknya
    admin_msg = re.sub(r'^/\S+\s*', '', admin_msg).strip()

    if not re.match(r'^TKT-\d{8}-[A-Z0-9]{4}$', ticket_id):
        await update.effective_message.reply_text("⚠️ Format ID Tiket tidak valid.")
        return

    ticket = crud.get_ticket(ticket_id)
    if not ticket or ticket.status == 'closed':
        await update.effective_message.reply_text(f"❌ Tiket `{ticket_id}` sudah ditutup atau tidak ditemukan.", parse_mode="Markdown")
        return

    uid = ticket.uid
    is_first_reply = (ticket.status == 'open')
    crud.reply_ticket(ticket_id, admin_msg, admin_real_uname)
    crud.append_conversation(ticket_id, "admin", admin_msg)
    
    try:
        if is_first_reply:
            user_msg = (
                f"🎉 *Selamat, agent telah ditemukan!*\n"
                f"Agent yang merespons: {esc_md(admin_alias)}\n\n"
                f"💬 *Balasan Agent:*\n{esc_md(admin_msg)}"
            )
        else:
            user_msg = f"💬 *Balasan Agent ({esc_md(admin_alias)}):*\n{esc_md(admin_msg)}"
            
        await send_safe_md(
            context.bot,
            chat_id=uid,
            text=user_msg,
            parse_mode="Markdown"
        )
        await update.effective_message.reply_text(f"✅ Balasan berhasil dikirim ke tiket `{ticket_id}`.", parse_mode="Markdown")
    except Exception as e:
        logger.error(f"Gagal mengirim pesan admin ke user via /reply: {e}")
        await update.effective_message.reply_text("⚠️ Gagal mengirim pesan ke user.")

async def handle_close_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    is_admin_group = (update.effective_chat.id == ADMIN_GROUP_ID)
    is_admin_dm = (update.effective_chat.id in config.ADMIN_IDS)
    
    if not (is_admin_group or is_admin_dm):
        return
        
    admin_msg = " ".join(context.args)
    
    ticket_id = None
    
    match_arg = re.search(r'(TKT-\d{8}-[A-Z0-9]{4})', update.effective_message.text)
    if match_arg:
        ticket_id = match_arg.group(1)
        admin_msg = admin_msg.replace(ticket_id, "").strip()
    
    if not ticket_id and update.effective_message.reply_to_message:
        reply_to = update.effective_message.reply_to_message.text or update.effective_message.reply_to_message.caption or ""
        match_reply = re.search(r'(TKT-\d{8}-[A-Z0-9]{4})', reply_to)
        if match_reply:
            ticket_id = match_reply.group(1)
            
    if not ticket_id:
        await update.effective_message.reply_text("⚠️ Gagal menemukan ID Tiket. Format: `/close <Ticket-ID> <Laporan>` ATAU reply pesan tiket dengan `/close <Laporan>`", parse_mode="Markdown")
        return
        
    ticket = crud.get_ticket(ticket_id)
    if not ticket or ticket.status == 'closed':
        await update.effective_message.reply_text(f"❌ Tiket `{ticket_id}` sudah ditutup atau tidak ditemukan.", parse_mode="Markdown")
        return

    admin_user = update.effective_user
    admin_real_uname = f"@{admin_user.username}" if admin_user.username else admin_user.first_name
    
    parts = admin_msg.split("|", 1)
    title = parts[0].strip() if len(parts) > 0 and parts[0].strip() else "Diselesaikan"
    proof = parts[1].strip() if len(parts) > 1 else "-"
    
    crud.close_ticket_with_report(ticket_id, admin_real_uname, title, proof)
    
    uid = ticket.uid
    try:
        await send_safe_md(
                context.bot,
                chat_id=uid,
                text=(
                    f"✅ *Tiket Selesai*\n\n"
                    f"Terima kasih sudah menghubungi admin, kami selalu siap sedia untuk melayani Anda.\n\n"
                    f"🎫 *Ticket ID:* `{ticket_id}`\n"
                    f"📝 *Laporan Akhir:* {esc_md(title)}\n\n"
                    f"Bagaimana pelayanan kami terkait tiket ini? Silakan berikan penilaian Anda di bawah ini:"
                ),
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton("⭐ 1", callback_data=f"csat_{ticket_id}_1"),
                        InlineKeyboardButton("⭐⭐ 2", callback_data=f"csat_{ticket_id}_2"),
                        InlineKeyboardButton("⭐⭐⭐ 3", callback_data=f"csat_{ticket_id}_3")
                    ],
                    [
                        InlineKeyboardButton("⭐⭐⭐⭐ 4", callback_data=f"csat_{ticket_id}_4"),
                        InlineKeyboardButton("⭐⭐⭐⭐⭐ 5", callback_data=f"csat_{ticket_id}_5")
                    ],
                    [
                        InlineKeyboardButton("🔄 Buka Kembali Tiket", callback_data=f"reopen_{ticket_id}")
                    ]
                ])
            )
        await update.effective_message.reply_text(f"✅ Tiket `{ticket_id}` berhasil ditutup.", parse_mode="Markdown")
        
        # Beri notifikasi ke Grup Utama
        if ADMIN_GROUP_ID and update.effective_chat.id != ADMIN_GROUP_ID:
            await send_safe_md(
                context.bot,
                chat_id=ADMIN_GROUP_ID,
                text=(
                    f"✅ *TIKET SELESAI*\n\n"
                    f"🎫 *ID Tiket:* `{ticket_id}`\n"
                    f"👨‍💻 *Diselesaikan Oleh:* {esc_md(admin_real_uname)}\n"
                    f"📝 *Laporan Akhir:* {esc_md(title)} | {esc_md(proof)}"
                ),
                parse_mode="Markdown"
            )
    except Exception as e:
        logger.error(f"Gagal mengirim penutupan ke user via command: {e}")
        await update.effective_message.reply_text("⚠️ Tiket ditutup, tetapi gagal mengirim pesan ke user.")


# ──────────────────────────────────────────────────────────────────
# Background Jobs
# ──────────────────────────────────────────────────────────────────

async def check_unclaimed_tickets(context: ContextTypes.DEFAULT_TYPE):
    """
    Job: Jalankan tiap 1 menit.
    Re-ping grup admin jika ada tiket unclaimed > TICKET_UNCLAIMED_PING_MINUTES menit.
    """
    if not ADMIN_GROUP_ID:
        return

    ping_cooldown = max(600.0, float(config.TICKET_UNCLAIMED_PING_MINUTES) * 60.0)
    unclaimed = crud.get_unclaimed_tickets_older_than(config.TICKET_UNCLAIMED_PING_MINUTES)
    for ticket in unclaimed:
        if not should_notify_cooldown("cs_unclaimed_ping", ticket.ticket_id, cooldown=ping_cooldown):
            continue
        try:
            admin_tags = " ".join([f"[Admin](tg://user?id={ad})" for ad in config.ADMIN_IDS])
            preview = (ticket.message[:100] + "...") if len(ticket.message) > 100 else ticket.message
            tier_badge = "💎 PREMIUM" if ticket.tier == 'premium' else "👑 BASIC"

            await send_safe_md(
                context.bot,
                chat_id=ADMIN_GROUP_ID,
                text=(
                    f"⏰ *TIKET BELUM DIAMBIL!* {admin_tags}\n\n"
                    f"🎫 `{ticket.ticket_id}` sudah *{config.TICKET_UNCLAIMED_PING_MINUTES} menit* "
                    f"tidak ada yang handle!\n"
                    f"👤 {esc_md(ticket.username)} | {tier_badge}\n"
                    f"📝 _{esc_md(preview)}_"
                ),
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton(
                        "🙋 Ambil Tiket Sekarang",
                        callback_data=f"claim_{ticket.ticket_id}_0"
                    )
                ]])
            )
            logger.info(f"[JOB] Re-ping tiket unclaimed: {ticket.ticket_id}")
        except Exception as e:
            logger.error(f"[JOB] Gagal re-ping tiket {ticket.ticket_id}: {e}")

    # Tambahan: Cek tiket yang sudah diklaim tapi admin lupa balas
    forgotten = crud.get_forgotten_tickets(config.TICKET_UNCLAIMED_PING_MINUTES)
    for ticket in forgotten:
        if not should_notify_cooldown("cs_forgotten_ping", ticket.ticket_id, cooldown=ping_cooldown):
            continue
        try:
            admin_alias = config.AGENT_ALIASES.get(ticket.assigned_admin_id, f"Admin {ticket.assigned_admin_id}")
            admin_mention = f"[Admin](tg://user?id={ticket.assigned_admin_id})"
            preview = (ticket.message[:100] + "...") if len(ticket.message) > 100 else ticket.message
            
            # Ping spesifik ke DM admin yang bersangkutan
            await context.bot.send_message(
                chat_id=ticket.assigned_admin_id,
                text=(
                    f"⚠️ *PENGINGAT TIKET MENGGANTUNG*\n\n"
                    f"🎫 `{ticket.ticket_id}` sudah lebih dari *{config.TICKET_UNCLAIMED_PING_MINUTES} menit* "
                    f"belum Anda balas!\n"
                    f"Mohon segera balas atau tutup jika sudah selesai."
                ),
                parse_mode="Markdown"
            )
            
            # Ping juga ke grup admin agar admin lain tahu
            await send_safe_md(
                context.bot,
                chat_id=ADMIN_GROUP_ID,
                text=(
                    f"⚠️ *TIKET MENGGANTUNG!* {admin_mention}\n\n"
                    f"🎫 `{ticket.ticket_id}` sudah *{config.TICKET_UNCLAIMED_PING_MINUTES} menit* "
                    f"belum dibalas oleh {esc_md(admin_alias)}!\n"
                    f"👤 {esc_md(ticket.username)}\n"
                    f"📝 _{esc_md(preview)}_"
                ),
                parse_mode="Markdown"
            )
            logger.info(f"[JOB] Re-ping tiket forgotten: {ticket.ticket_id}")
        except Exception as e:
            logger.error(f"[JOB] Gagal re-ping tiket forgotten {ticket.ticket_id}: {e}")


async def check_user_inactivity(context: ContextTypes.DEFAULT_TYPE):
    """
    Job: Jalankan tiap 30 detik.
    - Kirim peringatan ke user jika tidak respon > TICKET_INACTIVITY_WARN_MINUTES menit.
    - Auto-close tiket jika tidak respon > TICKET_INACTIVITY_CLOSE_MINUTES menit.
    """
    warn_minutes  = config.TICKET_INACTIVITY_WARN_MINUTES
    close_minutes = config.TICKET_INACTIVITY_CLOSE_MINUTES
    sisa_menit    = int(close_minutes - warn_minutes)

    # ── 1. Kirim WARNING (>2.5 menit, <5 menit, belum diperingatkan) ──
    warn_tickets = crud.get_inactive_user_tickets(
        min_minutes=warn_minutes,
        max_minutes=close_minutes,
        warned=False
    )
    for ticket in warn_tickets:
        try:
            display_name = esc_md(ticket.username or "Kak")
            await send_safe_md(
                context.bot,
                chat_id=ticket.uid,
                text=(
                    f"👋 *Halo {display_name}, masih ada di sana?*\n\n"
                    f"Kami mendeteksi tidak ada respons dari Anda.\n"
                    f"Tiket `{ticket.ticket_id}` akan otomatis *ditutup dalam {sisa_menit} menit* "
                    f"jika tidak ada balasan.\n\n"
                    f"Silakan kirim pesan jika masih butuh bantuan! 💬"
                ),
                parse_mode="Markdown"
            )
            crud.set_inactivity_warned(ticket.ticket_id)
            logger.info(f"[JOB] Warning inactivity dikirim ke uid={ticket.uid}, tiket={ticket.ticket_id}")
        except Exception as e:
            logger.error(f"[JOB] Gagal kirim warning inactivity tiket {ticket.ticket_id}: {e}")

    # ── 2. AUTO-CLOSE (>5 menit, sudah diperingatkan) ──
    close_tickets = crud.get_inactive_user_tickets(
        min_minutes=close_minutes,
        warned=True
    )
    for ticket in close_tickets:
        try:
            closed = crud.auto_close_ticket(ticket.ticket_id)
            if not closed:
                continue  # Sudah ditutup sebelumnya

            logger.info(f"[JOB] Auto-close tiket {ticket.ticket_id} (uid={ticket.uid})")

            # Notif ke USER
            await context.bot.send_message(
                chat_id=ticket.uid,
                text=(
                    f"🔒 *Tiket Ditutup Otomatis*\n\n"
                    f"Tiket `{ticket.ticket_id}` ditutup karena tidak ada respons "
                    f"dalam *{int(close_minutes)} menit*.\n\n"
                    f"Jika masih butuh bantuan, silakan buat tiket baru melalui menu "
                    f"*Tanya ke Admin* di bot. Kami siap membantu! 🙏"
                ),
                parse_mode="Markdown"
            )

            # Notif ke ADMIN yang handle (jika ada)
            if ticket.assigned_admin_id:
                await send_safe_md(
                    context.bot,
                    chat_id=ticket.assigned_admin_id,
                    text=(
                        f"🔒 *Tiket Auto-Closed*\n\n"
                        f"🎫 `{ticket.ticket_id}`\n"
                        f"👤 {esc_md(ticket.username)}\n"
                        f"Alasan: User tidak respon dalam {int(close_minutes)} menit."
                    ),
                    parse_mode="Markdown"
                )

            # Notif ke GRUP ADMIN
            if ADMIN_GROUP_ID:
                await send_safe_md(
                    context.bot,
                    chat_id=ADMIN_GROUP_ID,
                    text=(
                        f"🔒 *TIKET AUTO-CLOSED*\n\n"
                        f"🎫 `{ticket.ticket_id}` | {esc_md(ticket.username)}\n"
                        f"Alasan: User tidak respon dalam {int(close_minutes)} menit."
                    ),
                    parse_mode="Markdown"
                )
        except Exception as e:
            logger.error(f"[JOB] Gagal auto-close tiket {ticket.ticket_id}: {e}")


# ──────────────────────────────────────────────────────────────────
# Global Error Handler
# ──────────────────────────────────────────────────────────────────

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


# ──────────────────────────────────────────────────────────────────
# Main
# ──────────────────────────────────────────────────────────────────

async def ping_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(f"PONG! Chat ID: {update.effective_chat.id}, Group ID: {ADMIN_GROUP_ID}")

async def debug_all_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_chat:
        msg = update.effective_message.text if update.message else 'No text'
        logger.info(f"[DEBUG-ALL] Chat: {update.effective_chat.id} | Msg: {msg}")

def main():
    if not config.BOT_TOKEN_CS_PREMIUM:
        logger.error("BOT_TOKEN_CS_PREMIUM belum diset di .env")
        return

    if not acquire_instance_lock("kiibot_cs", lock_dir=os.path.join(_root_dir, "data")):
        logger.warning("⚠️ Bot CS sudah berjalan di proses lain. Keluar agar tidak bentrok/double.")
        return

    ensure_all_admins()

    application = (
        Application.builder()
        .token(config.BOT_TOKEN_CS_PREMIUM)
        .concurrent_updates(True)
        .connect_timeout(20)
        .read_timeout(25)
        .write_timeout(25)
        .get_updates_read_timeout(30)   # Toleransi lebih besar untuk long-polling
        .pool_timeout(30)
        .build()
    )

    # Admin Handlers (WAJIB DI ATAS AGAR TIDAK TERTABRAK HANDLER USER)
    application.add_handler(CommandHandler("close", handle_close_cmd))
    application.add_handler(CommandHandler("mytickets", my_tickets_cmd))
    _reply_filter = filters.REPLY & ~filters.COMMAND
    _admin_scope = filters.User(user_id=config.ADMIN_IDS)
    if ADMIN_GROUP_ID:
        _admin_scope = _admin_scope | filters.Chat(chat_id=ADMIN_GROUP_ID)
    application.add_handler(MessageHandler(_reply_filter & _admin_scope, handle_admin_reply))
    application.add_handler(CommandHandler("reply", handle_admin_reply_cmd))
    application.add_handler(CommandHandler("ping", ping_cmd))

    # User Handlers
    application.add_handler(CommandHandler("start", start_cs))
    application.add_handler(MessageHandler((filters.TEXT | filters.ATTACHMENT) & ~filters.COMMAND & filters.ChatType.PRIVATE, handle_message))
    application.add_handler(CallbackQueryHandler(button_handler))

    # Debugger (runs in parallel group 1)
    application.add_handler(MessageHandler(filters.ALL, debug_all_messages), group=1)

    # Register error handler
    application.add_error_handler(global_error_handler)

    # ── Background Jobs ──
    job_queue = application.job_queue
    if job_queue:
        # Re-ping tiket unclaimed setiap 1 menit
        job_queue.run_repeating(check_unclaimed_tickets, interval=60, first=60)
        # Cek inactivity user setiap 30 detik
        job_queue.run_repeating(check_user_inactivity, interval=30, first=30)
        logger.info("✅ Background jobs terdaftar: check_unclaimed_tickets (60s), check_user_inactivity (30s)")
    else:
        logger.warning("⚠️ JobQueue tidak tersedia. Install: pip install 'python-telegram-bot[job-queue]'")

    logger.info("🚀 Starting CS Bot Khusus Basic/Premium...")
    application.run_polling(
        allowed_updates=Update.ALL_TYPES,
        drop_pending_updates=True,   # Buang update lama saat restart
        poll_interval=0.1,
        timeout=30,
    )

if __name__ == '__main__':
    main()
