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
# Buat database jika belum ada (opsional jika menggunakan MariaDB terpisah)
sudo mysql -e "CREATE DATABASE IF NOT EXISTS db_kiibot_premium CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;"
sudo mysql -e "GRANT ALL PRIVILEGES ON db_kiibot_premium.* TO 'root'@'localhost' IDENTIFIED BY '' WITH GRANT OPTION;"
sudo mysql -e "FLUSH PRIVILEGES;"
echo "   ✅ Database db_kiibot_premium siap!"

# Pastikan folder database ada di dalam bot-basic-premium
echo "6. Memeriksa folder database..."
if [ ! -d "database" ]; then
    echo "   ⚠️  Folder 'database' tidak ditemukan!"
else
    echo "   ✅ Folder database ditemukan."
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
echo "   2. Jalankan migrasi database awal:"
echo "      venv/bin/python database/migration.py"
echo "   3. Buat dan aktifkan service:"
echo "      sudo bash setup_services.sh"
echo "      sudo systemctl start bot-basic-premium bot-cs"
echo "======================================"
