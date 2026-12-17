# KIIBOT — Telegram Scraping & Subscription Bot Suite

Suite bot Telegram untuk scraping multi-platform (News, TikTok, Twitter/X, Instagram) beserta sistem manajemen token ketengan, langganan Basic/Premium, dan bot Customer Service (CS).

## Struktur Folder
- `bot.py` / `bot_all_in_one_fixed.py`: Bot Ketengan (News, TikTok, Twitter/X, Instagram)
- `database/database_ketengan/`: Modul database SQLAlchemy terisolasi (`data/kiibot_ketengan.db`)
- `bot-basic-premium/`: Bot langganan Basic/Premium (`bot_basic_premium.py`) & Bot CS (`bot_cs.py`) dengan database terisolasi (`bot-basic-premium/data/kiibot_premium.db`)

## Menjalankan
1. Salin `.env.example` ke `.env` (dan `bot-basic-premium/.env.example` ke `bot-basic-premium/.env`) lalu isi token Telegram & API.
2. Install dependensi: `pip install -r requirements.txt` (dan `bot-basic-premium/requirements.txt`).
3. Jalankan migrasi `bot-basic-premium`: `python bot-basic-premium/database/migration.py`.
4. Jalankan bot sesuai kebutuhan (`python bot.py all`, `python bot-basic-premium/bot_basic_premium.py`, `python bot-basic-premium/bot_cs.py`).
