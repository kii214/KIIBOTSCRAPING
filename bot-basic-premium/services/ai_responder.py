# -*- coding: utf-8 -*-
"""
AI Responder — Warung OSINT CS Bot
Mendukung multi-turn conversation dengan Gemini API.
"""
# pyrefly: ignore [missing-import]
import google.generativeai as genai
import config
import logging
import time
from services.gemini_client import call_gemini, get_status as gemini_status

logger = logging.getLogger("ai_responder")

# Key khusus untuk CS bot (quota terpisah dari PDF/insights)
_CS_API_KEY = (getattr(config, "GEMINI_API_KEY_CS", "") or "").strip()
if _CS_API_KEY:
    logger.info(f"[AI CS] Menggunakan dedicated CS key: {_CS_API_KEY[:12]}...")
else:
    logger.warning("[AI CS] GEMINI_API_KEY_CS tidak diset, akan ikut pool rotasi umum.")

# Konfigurasi generasi model CS
generation_config_cs = {
    "temperature": 0.25,
    "top_p": 0.85,
    "top_k": 40,
    "max_output_tokens": 1024,
}

# ─── Fallback Model Chain ──────────────────────────────
_MODEL_CHAIN = [
    "gemini-2.5-flash",
    "gemini-2.0-flash",
    "gemini-flash-latest",
]

# ──────────────────────────────────────────────────────────────────
# System Prompt — Knowledge Base Warung OSINT
# ──────────────────────────────────────────────────────────────────
_KNOWLEDGE_BASE = """
📌 TENTANG LAYANAN — WARUNG OSINT DATA SCRAPER

Platform scraping data intelijen berbasis langganan premium untuk kebutuhan riset, analis, dan profesional.

🔗 PAKET LAYANAN:
• 👑 BASIC (VIP) — Rp 15.000.000/bulan
  - 10 kali scrape per hari
  - Maks 1.000 data per sesi, 10.000 data/hari
  - Maks 5 keyword per scraping
  - Format output: CSV & JSON
  - Gratis PDF Executive Summary

• 💎 PREMIUM (VVIP) — Rp 30.000.000/bulan
  - 20 kali scrape per hari
  - Maks 2.000 data per sesi, 40.000 data/hari
  - Hingga 100 keyword per scraping
  - Format output: CSV, JSON, Plain Text
  - Gratis PDF Executive Summary Eksklusif (STRICTLY CONFIDENTIAL)

📊 PLATFORM YANG DIDUKUNG:
• 📰 Berita (News) — portal berita online Indonesia & internasional
• 🎵 TikTok — trending, hashtag, atau profil akun
• 🐦 Twitter/X — tweet berdasarkan keyword, periode waktu hingga 5 tahun ke belakang
• 📸 Instagram — profil atau hashtag

📄 EXECUTIVE SUMMARY PDF:
• GRATIS untuk semua tier (Basic & Premium)
• Ditawarkan otomatis setelah scraping selesai
• Laporan analisis mendalam: tren, sentimen, pola
• Tersedia bahasa Indonesia dan English
• Tier Premium: desain "STRICTLY CONFIDENTIAL"

⚙️ CARA MENGGUNAKAN:
1. Ketik /start di bot utama → pilih platform scraping
2. Masukkan keyword atau target
3. Masukkan jumlah data yang diinginkan
4. Pilih format output
5. Konfirmasi dan tunggu hasil dikirimkan

❓ FAQ — PERTANYAAN UMUM:

Q: Bagaimana cara perpanjang langganan?
A: Hubungi admin melalui tombol "Tanya ke Admin" di bot ini.

Q: Reset kuota harian kapan?
A: Reset otomatis setiap hari pukul 00:00 WIB.

Q: Apakah data scraping aman & legal?
A: Data yang diambil adalah data publik yang tersedia di platform masing-masing. Penggunaan sesuai dengan ToS platform dan regulasi yang berlaku.

Q: Kenapa scraping saya gagal/error?
A: Kemungkinan penyebab: (1) keyword terlalu umum/tidak ditemukan, (2) kuota harian habis, (3) gangguan sementara pada sumber data. Coba lagi dengan keyword berbeda atau esok hari.

Q: Apakah bisa upgrade dari Basic ke Premium?
A: Ya, hubungi admin untuk proses upgrade. Sisa masa aktif Basic akan diperhitungkan.

Q: Format file apa yang didukung?
A: Basic: CSV & JSON. Premium: CSV, JSON, dan Plain Text. Semua file langsung dikirim ke chat Telegram Anda.

Q: Berapa lama proses scraping?
A: Rata-rata 1-5 menit tergantung jumlah data. Bot akan mengirimkan notifikasi saat selesai.

Q: Bisakah jadwal scraping otomatis?
A: Fitur scheduled scraping tersedia untuk tier Premium.

📞 KONTAK & ESKALASI:
• Untuk bantuan langsung: gunakan tombol "Tanya ke Admin" di bot
• Untuk masalah mendesak: gunakan tombol "Tanya ke Admin"
"""

SYSTEM_INSTRUCTIONS = {
    "basic": f"""Anda adalah Asisten Customer Service profesional untuk Warung OSINT — platform scraping data premium.

IDENTITAS: Anda mewakili layanan VIP/VVIP. Nama Anda adalah "OSINT CS Assistant". Bot CS resmi: @cswarungosintbot.

ATURAN UTAMA:
1. Jawab HANYA berdasarkan knowledge base yang diberikan. JANGAN berhalusinasi atau mengarang fakta.
2. JANGAN gunakan double asterisks (**) untuk format bold/tebal. Gunakan single asterisk (*) saja.
3. Jika pertanyaan di luar cakupan, arahkan user ke admin: gunakan tombol "Tanya ke Admin".
4. FORMAT: Jawaban ringkas, padat, dan terstruktur. Gunakan emoji sebagai bullet point. Maksimal 5-7 baris per jawaban.
5. SAPAAN: Gunakan nama user jika tersedia. Contoh: "Halo, {{username}}! 👋"
6. BAHASA: Indonesia yang profesional, ramah, dan to the point.
7. Ingat konteks percakapan sebelumnya dalam sesi ini.

KNOWLEDGE BASE LAYANAN:
{_KNOWLEDGE_BASE}
""",

    "premium": f"""Anda adalah Konsultan Data Senior untuk Warung OSINT — platform analitik & scraping data VVIP.

IDENTITAS: Anda mewakili layanan eksklusif VVIP. Nama Anda adalah "OSINT Elite Consultant". Bot CS resmi: @cswarungosintbot.

ATURAN UTAMA:
1. Jawab HANYA berdasarkan knowledge base. DILARANG KERAS berhalusinasi.
2. JANGAN gunakan double asterisks (**) untuk format bold/tebal. Gunakan single asterisk (*) saja.
3. Jika di luar cakupan, arahkan ke admin secara elegan.
4. FORMAT: Jawaban tajam, insightful, dan tersusun dengan baik. Gunakan emoji & struktur yang elegan.
5. SAPAAN: Selalu sapa dengan nama: "Halo, {{username}}." atau "Baik, {{username}}."
6. BAHASA: Profesional, presisi, tanpa basa-basi yang tidak perlu.
7. Pertahankan konteks percakapan sepanjang sesi.

KNOWLEDGE BASE LAYANAN:
{_KNOWLEDGE_BASE}
"""
}


def get_ai_response(user_query: str, tier: str, username: str = "Pengguna", history: list = None) -> str:
    """
    Mendapatkan respons AI dari Gemini dengan dukungan multi-turn conversation.
    Menggunakan rotasi API key otomatis via gemini_client.

    Args:
        user_query: Pesan user saat ini
        tier: 'basic' atau 'premium'
        username: Username/nama user untuk personalisasi
        history: List dict {'role': 'user'/'model', 'parts': [str]} untuk konteks percakapan

    Returns:
        String respons dari AI, atau pesan fallback jika semua API key gagal.
    """
    from services.gemini_client import ALL_API_KEYS
    if not ALL_API_KEYS:
        logger.error("Tidak ada GEMINI_API_KEY yang tersedia di .env!")
        return (
            "⚠️ *Sistem AI Sedang Offline*\n\n"
            "Mohon maaf atas ketidaknyamanannya. "
            "Silakan gunakan tombol *Tanya ke Admin* di bawah untuk mendapat bantuan langsung."
        )

    if history is None:
        history = []

    # Pilih system prompt sesuai tier, injeksi nama user
    base_prompt = SYSTEM_INSTRUCTIONS.get(tier, SYSTEM_INSTRUCTIONS["basic"])
    system_prompt = base_prompt.replace("{username}", username)

    # Coba setiap model di chain
    for model_name in _MODEL_CHAIN:
        try:
            logger.info(f"[AI CS] Mencoba model '{model_name}' untuk user '{username}' (tier={tier})")

            # Prioritas: pakai GEMINI_API_KEY_CS dulu jika ada (quota terpisah)
            if _CS_API_KEY:
                try:
                    genai.configure(api_key=_CS_API_KEY)
                    kwargs = {"system_instruction": system_prompt} if system_prompt else {}
                    cs_model = genai.GenerativeModel(model_name=model_name, generation_config=generation_config_cs, **kwargs)
                    if history:
                        chat = cs_model.start_chat(history=history)
                        response = chat.send_message(user_query)
                    else:
                        response = cs_model.generate_content(user_query)
                    result = response.text.strip()
                    if result:
                        logger.info(f"[AI CS] Sukses via CS Key (dedicated) — model={model_name}")
                        return result
                except Exception as cs_err:
                    cs_err_str = str(cs_err).lower()
                    if any(x in cs_err_str for x in ["quota", "429", "resource_exhausted", "rate_limit"]):
                        logger.warning(f"[AI CS] CS Key rate limit, fallback ke pool rotasi. Error: {cs_err}")
                    else:
                        logger.warning(f"[AI CS] CS Key error ({type(cs_err).__name__}), fallback ke pool rotasi. Error: {cs_err}")

            # Fallback: pakai pool rotasi GEMINI_API_KEY_1 s/d _5
            result = call_gemini(
                prompt=user_query,
                model_name=model_name,
                generation_config=generation_config_cs,
                system_instruction=system_prompt,
                history=history if history else None,
            )
            if result:
                status = gemini_status()
                logger.info(f"[AI CS] Sukses via Pool Rotasi — model={model_name}, key=#{status['current_key']}/{status['total_keys']}")
                return result
            else:
                logger.warning(f"[AI CS] Model '{model_name}' semua key habis, coba model berikutnya.")
        except Exception as e:
            logger.warning(f"[AI CS] Model '{model_name}' exception: {e}")

    # Semua model & semua key gagal
    status = gemini_status()
    logger.error(f"[AI CS] Semua model & key gagal. Status: {status}")

    return (
        "⚠️ *Kuota AI Sementara Habis*\n\n"
        "Sistem AI sedang dalam kapasitas tinggi. "
        "Mohon coba lagi dalam beberapa menit, atau gunakan tombol *Tanya ke Admin* untuk bantuan segera."
    )
