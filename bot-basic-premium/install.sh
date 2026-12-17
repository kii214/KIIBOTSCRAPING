#!/bin/bash
set -e

echo "======================================"
echo "🚀 KIIBOT BASIC/PREMIUM & CS INSTALLER"
echo "======================================"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "1. Update apt & install paket sistem Ubuntu..."
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-pip python3-venv ffmpeg ufw fail2ban curl git

echo "2. Membuat Virtual Environment..."
python3 -m venv venv
source venv/bin/activate

echo "3. Install dependensi Python (requirements.txt)..."
pip install --upgrade pip
pip install -r requirements.txt

echo "4. Install browser Playwright Chromium & system dependencies..."
python3 -m playwright install chromium
sudo "$SCRIPT_DIR/venv/bin/python3" -m playwright install-deps chromium || true

echo "5. Membuat direktori kerja & menyiapkan .env..."
mkdir -p logs output data
if [ ! -f ".env" ] && [ -f ".env.example" ]; then
    cp .env.example .env
    echo "   ⚠️  .env dibuat dari .env.example — wajib isi token Anda via: nano .env"
fi
[ -f ".env" ] && chmod 600 .env

echo "6. Inisialisasi schema database lokal (data/kiibot_premium.db)..."
python3 database/migration.py
python3 upgrade_db.py

chmod +x start.sh backup.sh setup_services.sh deploy.sh

echo "======================================"
echo "✅ Instalasi Bot Basic/Premium & CS Selesai!"
echo ""
echo "📌 LANGKAH SELANJUTNYA:"
echo "   1. Pastikan token Telegram, Gemini key & config sudah diisi di .env:"
echo "      nano $SCRIPT_DIR/.env"
echo "   2. Pasang dan jalankan systemd services:"
echo "      sudo bash $SCRIPT_DIR/setup_services.sh"
echo "      sudo systemctl start bot-basic-premium bot-cs"
echo "======================================"
