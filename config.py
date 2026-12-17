import os
import pathlib
from dotenv import load_dotenv

# Load environment variables explicitly from KIIBOT/.env
load_dotenv(dotenv_path=pathlib.Path(__file__).resolve().parent / ".env", override=False)

# ─── Telegram Bot Tokens ──────────────────────────────────────────────
TELEGRAM_BOT_TOKENS = [
    os.getenv("BOT_TOKEN_NEWS",      ""),
    os.getenv("BOT_TOKEN_TIKTOK",    ""),
    os.getenv("BOT_TOKEN_TWITTER",   ""),
    os.getenv("BOT_TOKEN_INSTAGRAM", ""),
]

BOT_LABELS = ["News", "TikTok", "Twitter", "Instagram"]
BOT_TYPES  = ["news", "tiktok", "twitter", "instagram"]

# ─── Token Apify TERPISAH per Platform ───────────────────────────────
APIFY_TOKEN_TT   = os.getenv("APIFY_TOKEN_TT",   "")
APIFY_TOKEN_IG   = os.getenv("APIFY_TOKEN_IG",   "")
APIFY_TOKEN_X    = os.getenv("APIFY_TOKEN_X",    "")
APIFY_TOKEN_NEWS = os.getenv("APIFY_TOKEN_NEWS", "")

# Alias
APIFY_TOKEN_TIKTOK    = APIFY_TOKEN_TT
APIFY_TOKEN_INSTAGRAM = APIFY_TOKEN_IG
APIFY_TOKEN_TWITTER   = APIFY_TOKEN_X
APIFY_API_TOKEN       = APIFY_TOKEN_TT

# ─── Apify Actor IDs ─────────────────────────────────────────
ACTOR_ID_TIKTOK     = os.getenv("ACTOR_ID_TIKTOK",     "OtzYfK1ndEGdwWFKQ")
ACTOR_ID_TARGET     = os.getenv("ACTOR_ID_TWITTER",    "ghSpYIW3L1RvT57NT")
ACTOR_ID            = os.getenv("ACTOR_ID_INSTAGRAM",  "RB9HEZitC8hIUXAha")

# ─── Admin ───────────────────────────────────────────────────
ADMIN_IDS      = [int(x) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()]
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin_username")

# ─── Konfigurasi Umum ─────────────────────────────────────────
OUTPUT_DIR              = os.getenv("OUTPUT_DIR",    "./output")
DB_PATH                 = os.getenv("DB_PATH",       "./data/kiibot_ketengan.db")
DB_URI                  = os.getenv("DB_URI",        "sqlite:///./data/kiibot_ketengan.db")
KEEP_ALIVE_PORT         = int(os.getenv("KEEP_ALIVE_PORT", "8081"))

PRICE_PER_TOKEN         = int(os.getenv("PRICE_PER_TOKEN",  "50000"))
DATA_PER_TOKEN          = int(os.getenv("DATA_PER_TOKEN",   "25"))
MAX_TOKEN_PER_ORDER     = int(os.getenv("MAX_TOKEN_PER_ORDER", "50"))
ADMIN_DEFAULT_TOKENS    = int(os.getenv("ADMIN_DEFAULT_TOKENS", "100000"))
EXEC_SUMMARY_TOKEN_COST = int(os.getenv("EXEC_SUMMARY_TOKEN_COST", "5"))
MAX_YEARS_BACK          = int(os.getenv("MAX_YEARS_BACK", "5"))
SEARCH_TYPE             = os.getenv("SEARCH_TYPE", "Latest")

# ─── Paket Token ─────────────────────────────────────────────
TOKEN_SATUAN = [
    {"tokens": 1,  "price":  50_000, "label": "Receh 1 Token",  "data": 25,  "tier": "receh"},
    {"tokens": 3,  "price": 150_000, "label": "Receh 3 Token",  "data": 75,  "tier": "receh"},
    {"tokens": 5,  "price": 250_000, "label": "Receh 5 Token",  "data": 125, "tier": "receh"},
    {"tokens": 10, "price": 500_000, "label": "Receh 10 Token", "data": 250, "tier": "receh"},
]
TOKEN_BASIC = [
    {"tokens": 1_200, "price": 15_000_000, "label": "Basic (1 Bulan)", "data": 30_000, "tier": "basic", "service": "VIP"},
]
TOKEN_PREMIUM = [
    {"tokens": 1_800, "price": 30_000_000, "label": "Premium (1 Bulan)", "data": 45_000, "tier": "premium", "service": "VVIP"},
]
TOKEN_PACKAGES = TOKEN_SATUAN + TOKEN_BASIC + TOKEN_PREMIUM
TRIAL_TOKENS = 3

# ─── Negara ───────────────────────────────────────────────────
COUNTRY_OPTIONS = {
    1: {"name": "Indonesia",  "token_cost": 1, "filter": "indonesia"},
    2: {"name": "USA",        "token_cost": 2, "filter": "usa"},
    3: {"name": "Malaysia",   "token_cost": 2, "filter": "malaysia"},
    4: {"name": "Australia",  "token_cost": 2, "filter": "australia"},
    5: {"name": "Rusia",      "token_cost": 2, "filter": "rusia"},
}

PLATFORM_KEYS = ["tiktok", "instagram", "twitter", "news"]
PLATFORM_LABELS = {
    "tiktok":    "TikTok 🎵",
    "instagram": "Instagram 📸",
    "twitter":   "Twitter/X 🐦",
    "news":      "Berita 📰",
}

# _BOT_DIR = folder tempat config.py berada (KIIBOT/)
_BOT_DIR = pathlib.Path(__file__).parent.resolve()

# Override OUTPUT_DIR ke path absolut jika masih relatif
if not pathlib.Path(OUTPUT_DIR).is_absolute():
    OUTPUT_DIR = str(_BOT_DIR / OUTPUT_DIR.lstrip("./"))

# Buat folder output jika belum ada
pathlib.Path(OUTPUT_DIR).mkdir(parents=True, exist_ok=True)
