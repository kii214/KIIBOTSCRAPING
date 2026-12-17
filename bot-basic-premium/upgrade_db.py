from sqlalchemy import text
from database.crud import engine
from database.models import SupportTicket

_TABLE = SupportTicket.__tablename__

# Daftar kolom yang perlu ditambahkan: (nama_kolom, definisi_SQL)
COLUMNS_TO_ADD = [
    ("assigned_admin_id",    f"ALTER TABLE {_TABLE} ADD COLUMN assigned_admin_id BIGINT;"),
    ("last_user_message_at", f"ALTER TABLE {_TABLE} ADD COLUMN last_user_message_at DATETIME;"),
    ("closed_at",            f"ALTER TABLE {_TABLE} ADD COLUMN closed_at DATETIME;"),
    ("inactivity_warned",    f"ALTER TABLE {_TABLE} ADD COLUMN inactivity_warned TINYINT(1) DEFAULT 0;"),
]


def _safe_alter(conn, col_name: str, sql: str):
    """Jalankan ALTER TABLE dan abaikan error jika kolom sudah ada (idempotent)."""
    try:
        conn.execute(text(sql))
        print(f"✅ Kolom '{col_name}' berhasil ditambahkan.")
    except Exception as e:
        err = str(e).lower()
        if "duplicate column name" in err or "already exists" in err:
            print(f"  ✓ Kolom '{col_name}' sudah ada. Skip.")
        else:
            print(f"⚠️  Warning saat menambah kolom '{col_name}': {e}")


def upgrade():
    print("Mengecek dan mengupgrade struktur database...")
    try:
        with engine.connect() as conn:
            for col_name, sql in COLUMNS_TO_ADD:
                _safe_alter(conn, col_name, sql)
            conn.commit()
        print("\n🎉 Upgrade database selesai.")
    except Exception as e:
        print(f"❌ Gagal konek ke DB: {e}")


if __name__ == "__main__":
    upgrade()
