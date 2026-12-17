#!/bin/bash

# Pastikan script berhenti jika ada command yang gagal (error)
set -e

echo "===================================="
echo "🚀 Memulai Deployment Bot..."
echo "===================================="

# 1. Pull kode terbaru dari branch main
echo "➡️ Mengambil update dari GitHub..."
git pull origin main

# 2. Aktifkan virtual environment & install/update dependencies
echo "➡️ Mengupdate library / dependencies..."
source venv/bin/activate
pip install -r requirements.txt

# 3. Apply auto-migration database jika ada perubahan
echo "➡️ Menjalankan auto-migration database..."
python database/migration.py

# 4. Restart bot service (Systemd)
# Catatan: Perlu akses sudo tanpa password untuk perintah ini, atau dijalankan oleh root
echo "➡️ Me-restart service bot-basic-premium dan bot-cs..."
sudo systemctl restart bot-basic-premium
sudo systemctl restart bot-cs

echo "===================================="
echo "✅ Deployment Selesai & Berhasil!"
echo "===================================="
