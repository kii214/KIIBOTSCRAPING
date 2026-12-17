#!/bin/bash
echo "======================================"
echo "🚀 INSTALLER UNIFIED SCRAPER BOT VPS"
echo "======================================"

# Update dan Upgrade System
echo "1. Update dan Upgrade System Ubuntu..."
sudo apt update && sudo apt upgrade -y

# Install dependensi sistem dasar
echo "2. Install Python3, pip, ufw, fail2ban, mariadb-server..."
sudo apt install -y python3 python3-pip python3-venv mariadb-server libmariadb-dev ufw fail2ban

# Setup virtual environment
echo "3. Membuat Virtual Environment..."
python3 -m venv venv
source venv/bin/activate

# Install dependensi Python
echo "4. Menginstall dependensi Python (requirements.txt)..."
pip install --upgrade pip
pip install -r requirements.txt
echo "   Install Chromium untuk Playwright (hybrid scraper)..."
python3 -m playwright install chromium
sudo python3 -m playwright install-deps chromium || true

# Setup MariaDB
echo "5. Setup MariaDB..."
sudo systemctl start mariadb
sudo systemctl enable mariadb
# Buat database jika belum ada (opsional jika menggunakan MariaDB terpisah untuk KIIBOT)
sudo mysql -e "CREATE DATABASE IF NOT EXISTS db_kiibot CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
sudo mysql -e "GRANT ALL PRIVILEGES ON db_kiibot.* TO 'root'@'localhost' IDENTIFIED BY '' WITH GRANT OPTION;"
sudo mysql -e "FLUSH PRIVILEGES;"
echo "   ✅ Database db_kiibot siap!"

# Pastikan folder database/database_ketengan ada di dalam folder project ini
echo "6. Memeriksa folder database/database_ketengan..."
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -d "$SCRIPT_DIR/database/database_ketengan" ]; then
    echo "   ⚠️  Folder $SCRIPT_DIR/database/database_ketengan tidak ditemukan!"
else
    echo "   ✅ Folder database/database_ketengan ditemukan di $SCRIPT_DIR/database/"
fi

# Setup Firewall UFW
echo "7. Setup Firewall UFW..."
sudo ufw default deny incoming
sudo ufw default allow outgoing
sudo ufw allow ssh
sudo ufw --force enable

# Setup Direktori
echo "8. Membuat direktori logs & output..."
mkdir -p logs output

# Set Permissions
echo "9. Mengatur Permissions..."
chmod +x start.sh backup.sh setup_services.sh
chmod 600 .env

echo "======================================"
echo "✅ Instalasi Selesai!"
echo ""
echo "📌 LANGKAH SELANJUTNYA:"
echo "   1. Edit .env dengan password MariaDB Anda:"
echo "      nano .env"
echo "   2. Jika ada data lama dari SQLite, jalankan migrasi:"
echo "      python3 migrate_to_mariadb.py"
echo "   3. Buat dan aktifkan service:"
echo "      sudo ./setup_services.sh"
echo "      sudo systemctl start bot-news bot-tiktok bot-twitter bot-instagram"
echo "======================================"
