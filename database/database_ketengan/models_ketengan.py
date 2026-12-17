from sqlalchemy import Column, Integer, String, JSON, DateTime
from datetime import datetime
from database.database_ketengan.connection import Base


class UserKetengan(Base):
    __tablename__ = "kiibot_users_ketengan"

    uid = Column(String(50), primary_key=True, index=True)
    username = Column(String(100), nullable=True)
    role = Column(String(20), default="guest")
    package = Column(String(20), default="regular")

    # Kolom token dibuat native Integer agar bisa di-update secara atomic
    # (mencegah double-spending / race condition saat multi-bot berjalan)
    token_tiktok = Column(Integer, default=0)
    token_instagram = Column(Integer, default=0)
    token_twitter = Column(Integer, default=0)
    token_news = Column(Integer, default=0)

    # Metadata lainnya disimpan di JSON
    extra_data = Column(JSON, default=dict)

    def to_dict(self):
        d = self.extra_data.copy() if self.extra_data else {}
        d["user_id"] = self.uid
        d["username"] = self.username
        d["role"] = self.role
        d["package"] = self.package
        d["token_platforms"] = {
            "tiktok": self.token_tiktok,
            "instagram": self.token_instagram,
            "twitter": self.token_twitter,
            "news": self.token_news,
        }
        return d


class LogKetengan(Base):
    __tablename__ = "kiibot_logs_ketengan"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    log_type = Column(String(50), index=True)  # "start_logs" atau "scrape_logs"
    uid = Column(String(50), index=True)
    data = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)
