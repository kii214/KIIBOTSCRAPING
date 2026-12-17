import os
# pyrefly: ignore [missing-import]
from dotenv import load_dotenv
import pathlib

# Load environment variables explicitly from bot-basic-premium/.env
load_dotenv(dotenv_path=pathlib.Path(__file__).resolve().parent / ".env", override=True)

# ─── Telegram Bot Tokens ──────────────────────────────────────────────
# WAJIB diset di .env — jangan hardcode di sini!
BOT_TOKEN_BASIC_PREMIUM = os.getenv("BOT_TOKEN_BASIC_PREMIUM", "")
BOT_TOKEN_CS_PREMIUM    = os.getenv("BOT_TOKEN_CS_PREMIUM", "")

# ─── Token Apify TERPISAH per Platform ───────────────────────────────
# WAJIB diset di .env
APIFY_TOKEN_TT   = os.getenv("APIFY_TOKEN_TT",   "")
APIFY_TOKEN_IG   = os.getenv("APIFY_TOKEN_IG",   "")
APIFY_TOKEN_X    = os.getenv("APIFY_TOKEN_X",    "")
APIFY_TOKEN_NEWS = os.getenv("APIFY_TOKEN_NEWS", "")

# ─── Optional AI Engine — Gemini API Key Rotation ──────────────────────────────
# Dukung hingga 5 API key. Sistem akan otomatis rotasi jika satu kena rate limit.
# Minimal 1 key yang harus diset.
GEMINI_API_KEY   = os.getenv("GEMINI_API_KEY",   "")   # Fallback / key tunggal (legacy)
GEMINI_API_KEY_1 = os.getenv("GEMINI_API_KEY_1", "") or GEMINI_API_KEY  # Key utama rotasi PDF
GEMINI_API_KEY_2 = os.getenv("GEMINI_API_KEY_2", "")   # Key cadangan #2
GEMINI_API_KEY_3 = os.getenv("GEMINI_API_KEY_3", "")   # Key cadangan #3
GEMINI_API_KEY_4 = os.getenv("GEMINI_API_KEY_4", "")   # Key cadangan #4
GEMINI_API_KEY_5 = os.getenv("GEMINI_API_KEY_5", "")   # Key cadangan #5
# Key khusus untuk bot CS (quota terpisah, tidak ikut rotasi PDF)
# Jika kosong, CS akan ikut pool rotasi key biasa
GEMINI_API_KEY_CS = os.getenv("GEMINI_API_KEY_CS", "") or GEMINI_API_KEY_1


# ─── Apify Actor IDs ─────────────────────────────────────────
ACTOR_ID_TIKTOK     = os.getenv("ACTOR_ID_TIKTOK",     "OtzYfK1ndEGdwWFKQ")
ACTOR_ID_TWITTER    = os.getenv("ACTOR_ID_TWITTER",    "ghSpYIW3L1RvT57NT")
ACTOR_ID_INSTAGRAM  = os.getenv("ACTOR_ID_INSTAGRAM",  "RB9HEZitC8hIUXAha")

# ─── Admin ───────────────────────────────────────────────────
ADMIN_IDS_STR  = os.getenv("ADMIN_IDS", "")
ADMIN_IDS      = [int(x) for x in ADMIN_IDS_STR.split(",") if x.strip().isdigit()]
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "")
CS_BOT_USERNAME = os.getenv("CS_BOT_USERNAME", "")  # Username bot CS (tanpa @)
ADMIN_GROUP_CHAT_ID = os.getenv("ADMIN_GROUP_CHAT_ID", "")
if ADMIN_GROUP_CHAT_ID:
    ADMIN_GROUP_CHAT_ID = int(ADMIN_GROUP_CHAT_ID)
else:
    ADMIN_GROUP_CHAT_ID = None

# Mapping ID Admin ke Nama Samaran (Agent-1, Agent-2, dst) untuk privasi
AGENT_ALIASES = {}
for idx, admin_id in enumerate(ADMIN_IDS, start=1):
    AGENT_ALIASES[admin_id] = f"Agent-{idx}"

# ─── Konfigurasi Umum ─────────────────────────────────────────
OUTPUT_DIR              = os.getenv("OUTPUT_DIR",    "./output")
# DB_URI: diset di .env (default ke SQLite terisolasi di ./data/kiibot_premium.db)
DB_URI                  = os.getenv("DB_URI", "sqlite:///./data/kiibot_premium.db")
DB_PATH                 = os.getenv("DB_PATH", "./data/kiibot_premium.db")
TZ                      = os.getenv("TZ",            "Asia/Jakarta")

KEEP_ALIVE_PORT         = int(os.getenv("KEEP_ALIVE_PORT", "8083"))
DASHBOARD_PORT          = int(os.getenv("DASHBOARD_PORT", "8084"))
API_SERVER_PORT         = int(os.getenv("API_SERVER_PORT", "8085"))

REDIS_URL               = os.getenv("REDIS_URL", "redis://127.0.0.1:6379/1")

# ─── Batasan & Paket ─────────────────────────────────────────
SUBSCRIPTION_DAYS            = int(os.getenv("SUBSCRIPTION_DAYS", "30"))
BASIC_TOKENS                 = int(os.getenv("BASIC_TOKENS", "1200"))
PREMIUM_TOKENS               = int(os.getenv("PREMIUM_TOKENS", "1800"))
TRIAL_TOKENS                 = int(os.getenv("TRIAL_TOKENS", "100"))

# ─── Konfigurasi Timeout Tiket ────────────────────────────────
# Berapa menit tiket unclaimed sebelum admin di-ping ulang di grup
TICKET_UNCLAIMED_PING_MINUTES   = int(os.getenv("TICKET_UNCLAIMED_PING_MINUTES", "10"))
# Berapa menit user tidak respon sebelum peringatan dikirim
TICKET_INACTIVITY_WARN_MINUTES  = float(os.getenv("TICKET_INACTIVITY_WARN_MINUTES", "2.5"))
# Berapa menit user tidak respon sebelum tiket auto-close
TICKET_INACTIVITY_CLOSE_MINUTES = float(os.getenv("TICKET_INACTIVITY_CLOSE_MINUTES", "5"))


LIMITS = {
    "basic": {
        "max_scrapes": 10,
        "max_data_per_day": 10000,
        "max_data_per_scrape": 1000,
        "max_keywords": 5
    },
    "premium": {
        "max_scrapes": 20,
        "max_data_per_day": 40000,
        "max_data_per_scrape": 2000,
        "max_keywords": 100 # Effectively unlimited
    }
}

# ─── Konfigurasi Direktori ────────────────────────────────────
_BOT_DIR = pathlib.Path(__file__).parent.resolve()

# Override OUTPUT_DIR ke path absolut jika masih relatif
if not pathlib.Path(OUTPUT_DIR).is_absolute():
    OUTPUT_DIR = str(_BOT_DIR / OUTPUT_DIR.lstrip("./"))

# Buat folder output jika belum ada
pathlib.Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
