#!/bin/bash
# ================================================================
# setup_services.sh — Setup systemd service untuk Bot Basic/Premium
# Pastikan dijalankan sebagai root dari folder bot-basic-premium:
#   cd /root/bot-basic-premium && sudo bash setup_services.sh
# ================================================================

cd "$(dirname "$0")"
BOT_DIR="$(pwd)"
PYTHON_BIN="$BOT_DIR/venv/bin/python3"

echo "================================================================"
echo "  Setup Systemd Service — Bot Basic/Premium"
echo "================================================================"
echo "  Bot Dir    : $BOT_DIR"
echo "  Python     : $PYTHON_BIN"
echo ""

# Pastikan python venv ada
if [ ! -f "$PYTHON_BIN" ]; then
    echo "❌ Python venv tidak ditemukan di: $PYTHON_BIN"
    echo "   Jalankan 'python3 -m venv venv && venv/bin/pip install -r requirements.txt' terlebih dahulu."
    exit 1
fi

# Pastikan schema DB sudah up-to-date
echo "🗄️  Membuat/memperbarui schema database..."
$PYTHON_BIN database/migration.py
echo ""

# Buat folder logs jika belum ada
mkdir -p "$BOT_DIR/logs"
chmod 755 "$BOT_DIR/logs"

# ── Install Service: bot-basic-premium ────────────────────────────
echo "⚙️  Install service: bot-basic-premium.service"
sed "s|/root/bot-basic-premium|$BOT_DIR|g" systemd/bot-basic-premium.service \
    | sudo tee /etc/systemd/system/bot-basic-premium.service > /dev/null

# ── Install Service: bot-cs ────────────────────────────────────────
echo "⚙️  Install service: bot-cs.service"
sed "s|/root/bot-basic-premium|$BOT_DIR|g" systemd/bot-cs.service \
    | sudo tee /etc/systemd/system/bot-cs.service > /dev/null

# ── Install Service: bot-bp-restart (Auto Restart) ────────────────
echo "⚙️  Install service: bot-bp-restart.timer"
sudo cp systemd/bot-bp-restart.service /etc/systemd/system/
sudo cp systemd/bot-bp-restart.timer /etc/systemd/system/

# ── Reload daemon ─────────────────────────────────────────────────
echo "🔄 Reload systemd daemon..."
sudo systemctl daemon-reload

# ── Enable services ───────────────────────────────────────────────
echo "✅ Mengaktifkan services..."
sudo systemctl enable bot-basic-premium.service
sudo systemctl enable bot-cs.service
sudo systemctl enable bot-bp-restart.timer
sudo systemctl start bot-bp-restart.timer

echo ""
echo "================================================================"
echo "  ✅ Setup selesai! Perintah berguna:"
echo "================================================================"
echo ""
echo "  🚀 Jalankan semua bot:"
echo "     sudo systemctl start bot-basic-premium bot-cs"
echo ""
echo "  🛑 Hentikan semua bot:"
echo "     sudo systemctl stop bot-basic-premium bot-cs"
echo ""
echo "  🔄 Restart bot utama:"
echo "     sudo systemctl restart bot-basic-premium"
echo ""
echo "  📊 Cek status:"
echo "     sudo systemctl status bot-basic-premium"
echo "     sudo systemctl status bot-cs"
echo ""
echo "  📋 Lihat log realtime bot utama:"
echo "     tail -f $BOT_DIR/logs/bot_main.log"
echo ""
echo "  📋 Lihat log realtime bot CS:"
echo "     tail -f $BOT_DIR/logs/bot_cs.log"
echo ""
