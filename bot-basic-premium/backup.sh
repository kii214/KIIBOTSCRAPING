#!/bin/bash
# Script untuk membackup database MariaDB dan .env
# Anda dapat menambahkan script ini ke Cronjob berjalan tiap hari.

BACKUP_DIR="./backups"
TIMESTAMP=$(date +"%Y%m%d_%H%M%S")
DB_NAME="db_kiibot_premium"
SQLITE_DB="./data/kiibot_premium.db"
ENV_FILE=".env"

mkdir -p "$BACKUP_DIR"

if [ -f "$SQLITE_DB" ]; then
    echo "⏳ Memulai backup SQLite ($TIMESTAMP)..."
    cp "$SQLITE_DB" "$BACKUP_DIR/kiibot_premium_$TIMESTAMP.db"
    echo "✅ Database SQLite berhasil dibackup."
else
    echo "⏳ Memulai backup MariaDB ($TIMESTAMP)..."
    mysqldump -u root "$DB_NAME" > "$BACKUP_DIR/${DB_NAME}_$TIMESTAMP.sql"
    if [ $? -eq 0 ]; then
        echo "✅ Database berhasil dibackup."
    else
        echo "⚠️ Gagal backup database MariaDB."
    fi
fi

if [ -f "$ENV_FILE" ]; then
    cp "$ENV_FILE" "$BACKUP_DIR/env_backup_$TIMESTAMP.env"
    echo "✅ .env berhasil dibackup."
else
    echo "⚠️ File .env tidak ditemukan!"
fi

# Hapus backup yang lebih lama dari 7 hari
find "$BACKUP_DIR" -type f -mtime +7 -name "*.sql" -exec rm {} \;
find "$BACKUP_DIR" -type f -mtime +7 -name "*.env" -exec rm {} \;
echo "🧹 Backup lama (>7 hari) telah dibersihkan."
echo "✅ Backup selesai."
