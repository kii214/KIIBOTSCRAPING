# Panduan Instalasi KIIBOT di Ubuntu Server (22.04 / 24.04 LTS)

Panduan ini mencakup instalasi **semua bot KIIBOT** (4 bot Ketengan + Bot Basic/Premium + Bot CS) beserta engine hybrid gratis (`yt-dlp`, `gallery-dl`, `instaloader`, `twscrape`, `twikit`, `playwright`, `trafilatura`, `scrapling`), tools OSINT (`sherlock`, `maigret`, `holehe`), dan layanan opsional Docker (`SearXNG` + `RSS-Bridge`) dengan **database SQLite baru yang terisolasi** (tidak menyentuh DB lama).

---

## 1. Persiapan Server Ubuntu
Login ke VPS Ubuntu sebagai user dengan akses `sudo` (atau `root`), lalu clone repository:

```bash
cd ~
git clone https://github.com/kii214/KIIBOTSCRAPING.git kiibot
cd kiibot
```

---

## 2. Install Bot Ketengan (News, TikTok, Twitter, Instagram)

1. Jalankan installer otomatis:
   ```bash
   chmod +x install.sh
   bash install.sh
   ```
   Installer ini otomatis menginstall Python venv, paket scraping/OSINT, Playwright Chromium + system dependencies (`ffmpeg`, dll.), membuat folder `data/`, `logs/`, `output/`, dan menginisialisasi database SQLite baru `data/kiibot_ketengan.db`.

2. Isi file konfigurasi `.env` (token bot Telegram, API keys, dan `ADMIN_IDS`):
   ```bash
   nano ~/kiibot/.env
   ```
   Pastikan minimal terisi:
   - `BOT_TOKEN_NEWS`, `BOT_TOKEN_TIKTOK`, `BOT_TOKEN_TWITTER`, `BOT_TOKEN_INSTAGRAM`
   - `ADMIN_IDS` (pisahkan dengan koma, misal `5821157613,...,1271362249`)
   - `DB_URI=sqlite:///./data/kiibot_ketengan.db`
   - `SCRAPER_MODE=hybrid`

3. Pasang & jalankan 4 service systemd:
   ```bash
   sudo bash ~/kiibot/setup_services.sh
   sudo systemctl start bot-news bot-tiktok bot-twitter bot-instagram
   ```

4. Cek status & log:
   ```bash
   sudo systemctl status bot-news bot-tiktok bot-twitter bot-instagram
   sudo journalctl -u bot-news -f
   ```

---

## 3. Install Bot Basic/Premium & Bot CS

1. Masuk ke folder `bot-basic-premium` dan jalankan installer:
   ```bash
   cd ~/kiibot/bot-basic-premium
   chmod +x install.sh
   bash install.sh
   ```

2. Isi file konfigurasi `bot-basic-premium/.env`:
   ```bash
   nano ~/kiibot/bot-basic-premium/.env
   ```
   Pastikan minimal terisi:
   - `BOT_TOKEN_BASIC_PREMIUM`, `BOT_TOKEN_CS_PREMIUM`
   - `GEMINI_API_KEY_1` (dan cadangan `_2`, `_3`, `_CS`)
   - `ADMIN_IDS`, `ADMIN_USERNAME`, `ADMIN_GROUP_CHAT_ID`
   - `DB_URI=sqlite:///./data/kiibot_premium.db`
   - `SCRAPER_MODE=hybrid`

3. Pasang & jalankan service systemd (`bot-basic-premium` & `bot-cs`):
   ```bash
   sudo bash ~/kiibot/bot-basic-premium/setup_services.sh
   sudo systemctl start bot-basic-premium bot-cs
   ```

4. Cek status & log:
   ```bash
   sudo systemctl status bot-basic-premium bot-cs
   tail -f ~/kiibot/bot-basic-premium/logs/bot_main.log
   tail -f ~/kiibot/bot-basic-premium/logs/bot_cs.log
   ```

---

## 4. (Opsional) Aktifkan SearXNG & RSS-Bridge untuk Pencarian Bebas Akun
Jika ingin fallback pencarian X/IG/TikTok berjalan lokal lewat Docker tanpa akun:

```bash
# Install Docker jika belum ada
sudo apt install -y docker.io docker-compose-v2
sudo systemctl enable --now docker

# Jalankan container dari root folder kiibot
cd ~/kiibot
sudo docker compose up -d
```

- **SearXNG** berjalan di `http://127.0.0.1:8888`
- **RSS-Bridge** berjalan di `http://127.0.0.1:8080`

---

## 5. (Opsional) Tambah Cookies / Akun Cadangan untuk Scraping >50 Data
Anda bisa mengatur cookies langsung lewat Telegram (dari akun admin) tanpa login SSH:
1. Cek status seluruh modul & koneksi di Telegram:
   ```
   /scraper_status
   ```
2. Kirim atau reply file `cookies.txt` (Netscape format untuk `yt-dlp`/`gallery-dl`) atau `twitter_cookies.json` (untuk `twikit`) dengan perintah:
   ```
   /set_cookies
   ```
3. Atau isi di `.env` kedua folder:
   ```env
   TWSCRAPE_ACCOUNTS=user:pass:email:email_pass
   IG_USERNAME=username_ig
   IG_PASSWORD=password_ig
   PROXY_URL=http://user:pass@ip:port
   ```

---

## 6. Perintah Harian & Update Kode
- **Update dari GitHub & restart semua bot:**
  ```bash
  cd ~/kiibot && git pull origin main
  python3 build_bot.py
  sudo systemctl restart bot-news bot-tiktok bot-twitter bot-instagram bot-basic-premium bot-cs
  ```
- **Backup database manual:**
  ```bash
  bash ~/kiibot/backup.sh
  bash ~/kiibot/bot-basic-premium/backup.sh
  ```
