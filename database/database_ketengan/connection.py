from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, declarative_base
import os
from pathlib import Path
from dotenv import load_dotenv

# Load .env dari root project KIIBOT
_here = Path(__file__).resolve().parent
_project_root = _here.parent.parent
_env_path = _project_root / ".env"
if _env_path.exists():
    load_dotenv(_env_path)

_default_db_path = (_project_root / "data" / "kiibot_ketengan.db").as_posix()
_raw_db_uri = os.getenv("DB_URI", f"sqlite:///{_default_db_path}")


def _resolve_db_uri(uri: str) -> str:
    """Resolve relative SQLite paths relative to project root and ensure data dir exists."""
    if uri.startswith("sqlite:///") and not uri.startswith("sqlite:////"):
        rel_path = uri[len("sqlite:///"):]
        if rel_path != ":memory:":
            db_file = Path(rel_path)
            if not db_file.is_absolute():
                db_file = (_project_root / db_file).resolve()
            if not db_file.parent.exists():
                db_file.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{db_file.as_posix()}"
    return uri


DB_URI = _resolve_db_uri(_raw_db_uri)

if DB_URI.startswith("sqlite"):
    engine = create_engine(
        DB_URI,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()
else:
    engine = create_engine(DB_URI, pool_pre_ping=True, pool_recycle=3600)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()
