from database.database_ketengan.connection import SessionLocal, engine, Base
from database.database_ketengan.models_ketengan import UserKetengan, LogKetengan
from sqlalchemy import update
import logging

logger = logging.getLogger(__name__)

# Buat tabel jika belum ada
try:
    Base.metadata.create_all(bind=engine)
except Exception as e:
    logger.warning(f"Gagal inisialisasi tabel: {e}")


class DBKetengan:
    def user(self, uid, username=""):
        uid = str(uid)
        with SessionLocal() as session:
            u = session.query(UserKetengan).filter(UserKetengan.uid == uid).first()
            if not u:
                u = UserKetengan(uid=uid, username=username)
                session.add(u)
                session.commit()
                session.refresh(u)
            return u.to_dict()

    def upsert(self, u_dict):
        uid = str(u_dict.get("user_id"))
        with SessionLocal() as session:
            u = session.query(UserKetengan).filter(UserKetengan.uid == uid).first()
            if not u:
                u = UserKetengan(uid=uid)
                session.add(u)

            u.username = u_dict.get("username", u.username)
            u.role = u_dict.get("role", u.role)
            u.package = u_dict.get("package", u.package)

            tp = u_dict.get("token_platforms", {})
            u.token_tiktok = tp.get("tiktok", u.token_tiktok)
            u.token_instagram = tp.get("instagram", u.token_instagram)
            u.token_twitter = tp.get("twitter", u.token_twitter)
            u.token_news = tp.get("news", u.token_news)

            # Sisanya masukkan ke extra_data
            extra = u_dict.copy()
            for k in ["user_id", "username", "role", "package", "token_platforms"]:
                extra.pop(k, None)
            u.extra_data = extra

            session.commit()

    def users(self):
        with SessionLocal() as session:
            users = session.query(UserKetengan).all()
            return {u.uid: u.to_dict() for u in users}

    def load(self):
        return {
            "users": self.users(),
            "start_logs": self.logs("start_logs"),
            "scrape_logs": self.logs("scrape_logs"),
        }

    def save(self, d):
        if "users" in d:
            for uid, udata in d["users"].items():
                self.upsert(udata)

    def remove(self, uid):
        uid = str(uid)
        with SessionLocal() as session:
            u = session.query(UserKetengan).filter(UserKetengan.uid == uid).first()
            if u:
                session.delete(u)
                session.commit()
                return True
            return False

    def log_add(self, key, row):
        with SessionLocal() as session:
            log = LogKetengan(log_type=key, data=row, uid=str(row.get("user_id", "")))
            session.add(log)
            session.commit()

    def logs(self, key):
        with SessionLocal() as session:
            logs = (
                session.query(LogKetengan)
                .filter(LogKetengan.log_type == key)
                .order_by(LogKetengan.id.desc())
                .all()
            )
            return [l.data for l in logs]

    def logs_clear(self, key):
        with SessionLocal() as session:
            session.query(LogKetengan).filter(LogKetengan.log_type == key).delete()
            session.commit()

    # --- ATOMIC OPERATIONS (Solusi Race Condition) ---
    def deduct_token_atomic(self, uid, platform, amount):
        uid = str(uid)
        col_map = {
            "tiktok": UserKetengan.token_tiktok,
            "instagram": UserKetengan.token_instagram,
            "twitter": UserKetengan.token_twitter,
            "news": UserKetengan.token_news,
        }
        col = col_map.get(platform)
        if col is None:
            return False, "Platform tidak valid"

        with SessionLocal() as session:
            stmt = update(UserKetengan).where(
                UserKetengan.uid == uid,
                col >= amount
            ).values({col: col - amount})

            result = session.execute(stmt)
            session.commit()

            if result.rowcount > 0:
                return True, "Sukses"
            return False, f"Token {platform} tidak mencukupi atau user tidak ditemukan."


db = DBKetengan()
