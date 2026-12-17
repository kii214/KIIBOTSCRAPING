#!/bin/bash
# ================================================================
# start.sh — Menjalankan bot Basic/Premium & CS
# Konsep Baru: 2 bot terpisah (bot_basic_premium.py & bot_cs.py)
# Usage: ./start.sh [main|cs|all]
# Default: all (jalankan keduanya)
# ================================================================

cd "$(dirname "$0")"

BOT_MODE="${1:-all}"

# Aktifkan venv
if [ -d "venv" ] && [ -f "venv/bin/activate" ]; then
    source venv/bin/activate
    echo "✅ venv aktif"
else
    echo "⚠️  venv tidak ditemukan, menggunakan python3 sistem"
fi

# Pastikan tabel DB sudah ada
echo "🗄️  Memastikan schema database..."
python3 database/migration.py

# Buat folder output jika belum ada
mkdir -p output logs

case "$BOT_MODE" in
    main)
        echo "🚀 Menjalankan bot_basic_premium.py..."
        exec python3 bot_basic_premium.py
        ;;
    cs)
        echo "🎧 Menjalankan bot_cs.py..."
        exec python3 bot_cs.py
        ;;
    all|*)
        echo "🚀 Menjalankan SEMUA bot (main + CS)..."
        python3 bot_basic_premium.py &
        BOT_MAIN_PID=$!
        echo "   bot_basic_premium.py PID: $BOT_MAIN_PID"

        python3 bot_cs.py &
        BOT_CS_PID=$!
        echo "   bot_cs.py         PID: $BOT_CS_PID"

        echo "📌 Tekan Ctrl+C untuk menghentikan semua bot"
        trap "kill $BOT_MAIN_PID $BOT_CS_PID 2>/dev/null; echo 'Bot dihentikan.'; exit 0" SIGINT SIGTERM
        wait
        ;;
esac
