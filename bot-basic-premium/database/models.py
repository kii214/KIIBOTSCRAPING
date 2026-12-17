from typing import Optional
# pyrefly: ignore [missing-import]
from sqlalchemy import BigInteger, Integer, String, Enum, Boolean, DateTime, Date, Text, func
# pyrefly: ignore [missing-import]
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from datetime import datetime, date

class Base(DeclarativeBase):
    pass

class UserSubscription(Base):
    __tablename__ = 'kiibot_users_subscription'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uid: Mapped[int] = mapped_column(BigInteger(), unique=True, nullable=False)
    username: Mapped[Optional[str]] = mapped_column(String(100))
    tier: Mapped[str] = mapped_column(Enum('basic', 'premium', name='tier_enum'), nullable=False)
    tokens_remaining: Mapped[int] = mapped_column(default=0)
    subscription_start: Mapped[Optional[datetime]] = mapped_column(DateTime())
    subscription_end: Mapped[Optional[datetime]] = mapped_column(DateTime())
    is_active: Mapped[bool] = mapped_column(Boolean(), default=True)
    daily_scrape_count: Mapped[int] = mapped_column(default=0)
    daily_data_count: Mapped[int] = mapped_column(default=0)
    daily_reset_date: Mapped[Optional[date]] = mapped_column(Date())
    gdrive_folder_id: Mapped[Optional[str]] = mapped_column(String(200))
    api_key: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(), default=func.now(), onupdate=func.now())

class LogSubscription(Base):
    __tablename__ = 'kiibot_logs_subscription'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uid: Mapped[int] = mapped_column(BigInteger(), nullable=False)
    log_type: Mapped[Optional[str]] = mapped_column(String(30))  # scrape, subscribe, expire, renew, alert
    platform: Mapped[Optional[str]] = mapped_column(String(20))
    data_count: Mapped[int] = mapped_column(default=0)
    tokens_used: Mapped[int] = mapped_column(default=0)
    detail: Mapped[Optional[str]] = mapped_column(Text())
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=func.now())

class ScheduledJob(Base):
    __tablename__ = 'kiibot_scheduled_jobs'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    uid: Mapped[int] = mapped_column(BigInteger(), nullable=False)
    platform: Mapped[Optional[str]] = mapped_column(String(20))
    keyword: Mapped[Optional[str]] = mapped_column(String(200))
    schedule_hour: Mapped[Optional[int]] = mapped_column(Integer(), nullable=True)
    data_limit: Mapped[int] = mapped_column(default=500)
    is_active: Mapped[bool] = mapped_column(Boolean(), default=True)
    last_run: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=func.now())


class SupportTicket(Base):
    """Tabel untuk sistem tiket dukungan admin-user."""
    __tablename__ = 'kiibot_support_tickets'

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ticket_id: Mapped[str] = mapped_column(String(20), unique=True, nullable=False)  # TKT-YYYYMMDD-XXXX
    uid: Mapped[int] = mapped_column(BigInteger(), nullable=False)
    username: Mapped[Optional[str]] = mapped_column(String(100))
    tier: Mapped[Optional[str]] = mapped_column(String(20))
    subject: Mapped[Optional[str]] = mapped_column(String(200))      # ringkasan topik
    message: Mapped[str] = mapped_column(Text(), nullable=False)     # pesan pertama user
    status: Mapped[str] = mapped_column(
        Enum('open', 'replied', 'closed', name='ticket_status_enum'),
        default='open', nullable=False
    )
    admin_reply: Mapped[Optional[str]] = mapped_column(Text())
    admin_username: Mapped[Optional[str]] = mapped_column(String(100))
    # Thread percakapan multi-reply disimpan sebagai JSON list
    # Format: [{"role": "admin"|"user", "message": str, "timestamp": str, "sender": str}]
    conversation: Mapped[Optional[str]] = mapped_column(Text(), nullable=True)
    assigned_admin_id: Mapped[Optional[int]] = mapped_column(BigInteger(), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(), default=func.now())
    replied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)
    # Kolom untuk fitur inactivity timeout
    last_user_message_at: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)  # Timestamp pesan terakhir user
    closed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(), nullable=True)             # Timestamp tiket ditutup
    inactivity_warned: Mapped[bool] = mapped_column(Boolean(), default=False)                   # Flag warning 2.5 menit sudah dikirim
    
    # Fitur Ticketing Profesional
    category: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)                  # Triage/Kategori Masalah
    rating: Mapped[Optional[int]] = mapped_column(Integer(), nullable=True)                     # CSAT 1-5 Bintang
    feedback: Mapped[Optional[str]] = mapped_column(Text(), nullable=True)                      # Komentar CSAT

