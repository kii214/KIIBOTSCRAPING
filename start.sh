#!/bin/bash
# Script untuk menjalankan bot secara manual atau untuk digunakan oleh Systemd
# Usage: ./start.sh [bot_type]   (news | tiktok | twitter | instagram | all)

# Berpindah ke direktori skrip berada
cd "$(dirname "$0")"

# Tentukan tipe bot (dari argument atau default "all")
BOT_TYPE="${1:-all}"

# Pastikan venv aktif
if [ -d "venv" ]; then
    source venv/bin/activate
fi

# Buat bot.py dari file master jika belum ada
if [ ! -f "bot.py" ]; then
    echo "⚙️ Membuat bot.py dari bot_all_in_one_fixed.py..."
    python3 build_bot.py
    if [ ! -f "bot.py" ]; then
        echo "❌ Gagal membuat bot.py!"
        exit 1
    fi
    echo "✅ bot.py berhasil dibuat!"
fi

# Jalankan bot dengan tipe yang ditentukan
echo "🚀 Memulai bot [$BOT_TYPE]..."
exec python3 bot.py "$BOT_TYPE"
