#!/bin/bash
# Setup 4 systemd service untuk KIIBOT (ketengan)
# Pastikan dijalankan dari dalam folder root KIIBOT:
#   cd ~/kiibot && sudo ./setup_services.sh

cd "$(dirname "$0")"

# Pastikan venv aktif
if [ -d "venv" ]; then
    source venv/bin/activate
fi

# Deteksi path absolut folder bot
BOT_DIR="$(pwd)"
PYTHON_BIN="$BOT_DIR/venv/bin/python3"

echo "📁 Bot directory   : $BOT_DIR"
echo "📁 database/       : $BOT_DIR/database"
echo ""

# Pastikan folder database/ ada di root KIIBOT
if [ ! -d "$BOT_DIR/database/database_ketengan" ]; then
    echo "❌ PERHATIAN: Folder $BOT_DIR/database/database_ketengan tidak ditemukan!"
    exit 1
fi

# Build bot.py dari file master
echo "⚙️ Membuat bot.py..."
python3 build_bot.py

SERVICES=("news" "tiktok" "twitter" "instagram")

for bot_type in "${SERVICES[@]}"; do
    SERVICE_FILE="/etc/systemd/system/bot-${bot_type}.service"
    echo "⚙️ Membuat service untuk bot: ${bot_type^^}"

    cat <<EOF | sudo tee $SERVICE_FILE > /dev/null
[Unit]
Description=KIIBOT Scraper Bot - ${bot_type^^}
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=root
WorkingDirectory=$BOT_DIR
ExecStart=$PYTHON_BIN $BOT_DIR/bot.py ${bot_type}
Restart=always
RestartSec=10
Environment="PYTHONUNBUFFERED=1"
Environment="PYTHONPATH=$BOT_DIR"

[Install]
WantedBy=multi-user.target
EOF

    sudo systemctl enable bot-${bot_type}.service
done

sudo systemctl daemon-reload
echo ""
echo "✅ 4 Service berhasil dibuat dan diaktifkan!"
echo "🚀 Untuk menjalankan semua bot:"
echo "   sudo systemctl start bot-news bot-tiktok bot-twitter bot-instagram"
echo "📊 Untuk cek status:"
echo "   sudo systemctl status bot-news bot-tiktok bot-twitter bot-instagram"
echo "📋 Untuk lihat log realtime:"
echo "   sudo journalctl -u bot-news -f"
