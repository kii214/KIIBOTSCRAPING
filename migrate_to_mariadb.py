import sqlite3
import json
import sys
import os

# Tambahkan PROJEK SCARAPING/ ke sys.path agar bisa import database.database_ketengan
_project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from config import DB_PATH
from database.database_ketengan.crud_ketengan import db as mariadb


def migrate_users():
    print("Mulai migrasi Users dari SQLite ke MariaDB...")
    count = 0
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT uid, data FROM users")
            rows = cursor.fetchall()
            for uid, data_json in rows:
                try:
                    u_dict = json.loads(data_json)
                    mariadb.upsert(u_dict)
                    count += 1
                    print(f"[OK] User {uid} dimigrasi.")
                except Exception as e:
                    print(f"[ERROR] Gagal parse JSON user {uid}: {e}")
    except Exception as e:
        print(f"[ERROR] Gagal membaca SQLite users: {e}")
    print(f"Migrasi Users Selesai. Total: {count} user.\n")


def migrate_logs():
    print("Mulai migrasi Logs dari SQLite ke MariaDB...")
    count = 0
    try:
        with sqlite3.connect(DB_PATH) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT log_key, data FROM logs")
            rows = cursor.fetchall()
            for key, data_json in rows:
                try:
                    log_dict = json.loads(data_json)
                    mariadb.log_add(key, log_dict)
                    count += 1
                except Exception as e:
                    print(f"[ERROR] Gagal parse JSON log: {e}")
        print(f"[OK] {count} baris logs dimigrasi.")
    except Exception as e:
        print(f"[ERROR] Gagal membaca SQLite logs: {e}")
    print("Migrasi Logs Selesai.\n")


if __name__ == "__main__":
    print("=" * 50)
    print("  MIGRASI DATABASE SQLITE KE MARIADB")
    print("=" * 50)
    migrate_users()
    migrate_logs()
    print("Migrasi Total Selesai. Anda aman untuk berpindah ke sistem baru!")
