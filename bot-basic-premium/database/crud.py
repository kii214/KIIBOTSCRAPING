import sys
import os
import random
import string
import json
from pathlib import Path
# pyrefly: ignore [missing-import]
from sqlalchemy import create_engine, event
# pyrefly: ignore [missing-import]
from sqlalchemy.orm import sessionmaker
import datetime

# Menambahkan parent directory agar dapat mengimport config
_bp_root = Path(__file__).resolve().parent.parent
sys.path.append(str(_bp_root))
import config  # noqa: E402
from database.models import Base, UserSubscription, LogSubscription, ScheduledJob, SupportTicket  # noqa: E402


def _resolve_db_uri(uri: str) -> str:
    """Resolve relative SQLite paths relative to bot-basic-premium root and ensure data dir exists."""
    if uri.startswith("sqlite:///") and not uri.startswith("sqlite:////"):
        rel_path = uri[len("sqlite:///"):]
        if rel_path != ":memory:":
            db_file = Path(rel_path)
            if not db_file.is_absolute():
                db_file = (_bp_root / db_file).resolve()
            if not db_file.parent.exists():
                db_file.parent.mkdir(parents=True, exist_ok=True)
            return f"sqlite:///{db_file.as_posix()}"
    return uri


_default_sqlite = f"sqlite:///{(_bp_root / 'data' / 'kiibot_premium.db').as_posix()}"
_db_uri = _resolve_db_uri(config.DB_URI or _default_sqlite)

if _db_uri.startswith("sqlite"):
    engine = create_engine(
        _db_uri,
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()
else:
    engine = create_engine(_db_uri, pool_recycle=3600, pool_pre_ping=True)

# expire_on_commit=False agar objek ORM tetap bisa diakses setelah session ditutup
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, expire_on_commit=False)

try:
    Base.metadata.create_all(bind=engine)
except Exception:
    pass


def get_user_subscription(uid: int):
    """Ambil data subscription user. Return None jika tidak ada."""
    with SessionLocal() as session:
        user = session.query(UserSubscription).filter(UserSubscription.uid == uid).first()
        if user:
            session.expunge(user)
        return user


def create_or_update_subscription(uid: int, username: str, tier: str, start_date, end_date, tokens: int):
    """Buat atau update subscription user. Reset counter harian saat update."""
    with SessionLocal() as session:
        user = session.query(UserSubscription).filter(UserSubscription.uid == uid).first()
        if user:
            user.username           = username
            user.tier               = tier
            user.subscription_start = start_date
            user.subscription_end   = end_date
            user.tokens_remaining   = tokens
            # Jangan overwrite is_active jika user sudah ada (menghindari auto-reactivation user yg di-ban)
        else:
            user = UserSubscription(
                uid=uid,
                username=username,
                tier=tier,
                subscription_start=start_date,
                subscription_end=end_date,
                tokens_remaining=tokens,
                is_active=True,
                daily_scrape_count=0,
                daily_data_count=0,
                daily_reset_date=datetime.date.today(),
            )
            session.add(user)
        session.commit()
        # Return fresh copy (detached)
        session.refresh(user)
        session.expunge(user)
        return user


def deactivate_subscription(uid: int):
    with SessionLocal() as session:
        user = session.query(UserSubscription).filter(UserSubscription.uid == uid).first()
        if user:
            user.is_active = False
            session.commit()


def activate_subscription(uid: int):
    with SessionLocal() as session:
        user = session.query(UserSubscription).filter(UserSubscription.uid == uid).first()
        if user:
            user.is_active = True
            session.commit()

def delete_subscription(uid: int):
    """Menghapus user subscription secara permanen dari database."""
    with SessionLocal() as session:
        user = session.query(UserSubscription).filter(UserSubscription.uid == uid).first()
        if user:
            session.delete(user)
            session.commit()
            return True
        return False


def reset_daily_counters(uid: int, current_date):
    """Reset scrape & data counter harian ke 0."""
    with SessionLocal() as session:
        user = session.query(UserSubscription).filter(UserSubscription.uid == uid).first()
        if user:
            user.daily_scrape_count = 0
            user.daily_data_count   = 0
            user.daily_reset_date   = current_date
            session.commit()


def increment_usage(uid: int, data_amount: int, tokens_used: int):
    """
    Tambah usage counter harian dan catat token (legacy field).
    tokens_used diisi 0 di model subscription-based.
    """
    with SessionLocal() as session:
        user = session.query(UserSubscription).filter(UserSubscription.uid == uid).first()
        if user:
            user.daily_scrape_count += 1
            if data_amount > 0:
                user.daily_data_count   += data_amount
            # tokens_used positif = potong, negatif = kembalikan
            user.tokens_remaining -= tokens_used
            # Guard agar token tidak negatif
            if user.tokens_remaining < 0:
                user.tokens_remaining = 0
            session.commit()



def log_activity(uid: int, log_type: str, platform: str, data_count: int, tokens_used: int, detail: str = ""):
    """Catat aktivitas scraping ke tabel log."""
    with SessionLocal() as session:
        log = LogSubscription(
            uid=uid,
            log_type=log_type,
            platform=platform,
            data_count=data_count,
            tokens_used=tokens_used,
            detail=detail
        )
        session.add(log)
        session.commit()


def get_user_logs(uid: int, limit: int = 5):
    """Ambil log aktivitas terbaru milik user."""
    with SessionLocal() as session:
        logs = (
            session.query(LogSubscription)
            .filter(LogSubscription.uid == uid)
            .order_by(LogSubscription.id.desc())
            .limit(limit)
            .all()
        )
        session.expunge_all()
        return logs


def get_all_users():
    """Ambil semua user subscription."""
    with SessionLocal() as session:
        users = session.query(UserSubscription).all()
        session.expunge_all()
        return users


def get_active_users_by_tier(tier: str):
    """Ambil semua user aktif berdasarkan tier."""
    with SessionLocal() as session:
        users = session.query(UserSubscription).filter(
            UserSubscription.tier == tier,
            UserSubscription.is_active == True
        ).all()
        session.expunge_all()
        return users


def get_active_scheduled_jobs_count(uid: int) -> int:
    """Hitung jumlah scheduled jobs aktif milik user (untuk tampilan Premium /start)."""
    with SessionLocal() as session:
        count = session.query(ScheduledJob).filter(
            ScheduledJob.uid == uid,
            ScheduledJob.is_active == True
        ).count()
        return count


# ──────────────────────────────────────────────────────────────────
# Support Ticket Functions
# ──────────────────────────────────────────────────────────────────

def _generate_ticket_id() -> str:
    """Generate ticket ID unik format TKT-YYYYMMDD-XXXX."""
    date_str = datetime.datetime.now().strftime("%Y%m%d")
    suffix = ''.join(random.choices(string.ascii_uppercase + string.digits, k=4))
    return f"TKT-{date_str}-{suffix}"


def create_ticket(uid: int, username: str, tier: str, subject: str, message: str, category: str = None) -> str:
    """Buat tiket baru. Return ticket_id."""
    ticket_id = _generate_ticket_id()
    with SessionLocal() as session:
        ticket = SupportTicket(
            ticket_id=ticket_id,
            uid=uid,
            username=username,
            tier=tier,
            subject=subject,
            message=message,
            category=category,
            status='open',
        )
        session.add(ticket)
        session.commit()
    return ticket_id


def get_ticket(ticket_id: str):
    """Ambil tiket berdasarkan ticket_id. Return SupportTicket atau None."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(
            SupportTicket.ticket_id == ticket_id
        ).first()
        if ticket:
            session.expunge(ticket)
        return ticket


def reply_ticket(ticket_id: str, admin_reply: str, admin_username: str) -> bool:
    """Admin membalas tiket. Return True jika berhasil."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(
            SupportTicket.ticket_id == ticket_id
        ).first()
        if not ticket:
            return False
        ticket.admin_reply    = admin_reply
        ticket.admin_username = admin_username
        ticket.status         = 'replied'
        ticket.replied_at     = datetime.datetime.now()
        session.commit()
        return True


def close_ticket(ticket_id: str) -> bool:
    """Tutup tiket. Return True jika berhasil."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(
            SupportTicket.ticket_id == ticket_id
        ).first()
        if not ticket:
            return False
        ticket.status = 'closed'
        session.commit()
        return True


def get_open_tickets():
    """Ambil semua tiket yang masih open (untuk admin)."""
    with SessionLocal() as session:
        tickets = session.query(SupportTicket).filter(
            SupportTicket.status == 'open'
        ).order_by(SupportTicket.created_at.asc()).all()
        session.expunge_all()
        return tickets


def get_ticket_by_uid(uid: int):
    """Ambil tiket terbuka milik user tertentu."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(
            SupportTicket.uid == uid,
            SupportTicket.status.in_(['open', 'replied'])
        ).order_by(SupportTicket.created_at.desc()).first()
        if ticket:
            session.expunge(ticket)
        return ticket


def append_conversation(ticket_id: str, sender: str, message: str):
    """Tambah log percakapan ke field conversation JSON."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(SupportTicket.ticket_id == ticket_id).first()
        if not ticket:
            return False
        
        conv_list = []
        if ticket.conversation:
            try:
                conv_list = json.loads(ticket.conversation)
            except json.JSONDecodeError:
                conv_list = []
        
        now_str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conv_list.append({
            "sender": sender,
            "message": message,
            "timestamp": now_str
        })
        
        ticket.conversation = json.dumps(conv_list)
        session.commit()
        return True


def assign_ticket(ticket_id: str, admin_id: int) -> bool:
    """Assign tiket ke admin spesifik (Ticket Claiming)."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(SupportTicket.ticket_id == ticket_id).first()
        if not ticket:
            return False
        
        # Jangan assign jika tiket sudah ditutup
        if ticket.status == 'closed':
            return False
            
        ticket.assigned_admin_id = admin_id
        session.commit()
        return True


def close_ticket_with_report(ticket_id: str, admin_username: str, title: str, proof: str):
    """Tutup tiket dan simpan laporan (judul dan bukti) dari admin."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(SupportTicket.ticket_id == ticket_id).first()
        if not ticket:
            return False
        
        ticket.status = 'closed'
        ticket.admin_username = admin_username
        
        # Simpan judul dan bukti ke admin_reply atau conversation (kita format di admin_reply)
        report_text = f"Judul: {title}\nBukti: {proof}"
        ticket.admin_reply = report_text
        
        session.commit()
        return True

def get_closed_tickets(limit: int = 10, uid: int = None):
    """Ambil tiket yang sudah ditutup (closed) untuk history."""
    with SessionLocal() as session:
        query = session.query(SupportTicket).filter(SupportTicket.status == 'closed')
        if uid is not None:
            query = query.filter(SupportTicket.uid == uid)
            
        tickets = query.order_by(SupportTicket.created_at.desc()).limit(limit).all()
        session.expunge_all()
        return tickets


def update_last_user_message(ticket_id: str) -> bool:
    """Update timestamp pesan terakhir user dan reset flag inactivity_warned ke False."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(SupportTicket.ticket_id == ticket_id).first()
        if not ticket:
            return False
        ticket.last_user_message_at = datetime.datetime.now()
        ticket.inactivity_warned = False  # Reset warning flag karena user sudah balas
        ticket.status = 'open'  # FIX: Kembalikan status ke open agar tidak terkena auto-close admin
        session.commit()
        return True


def get_tickets_by_admin(admin_id: int) -> list:
    """Ambil semua tiket aktif (open/replied) yang di-assign ke admin tertentu."""
    with SessionLocal() as session:
        tickets = session.query(SupportTicket).filter(
            SupportTicket.assigned_admin_id == admin_id,
            SupportTicket.status.in_(['open', 'replied'])
        ).order_by(SupportTicket.created_at.desc()).all()
        session.expunge_all()
        return tickets


def get_unclaimed_tickets_older_than(minutes: int) -> list:
    """Ambil tiket yang belum di-assign (unclaimed) dan sudah lebih tua dari X menit."""
    threshold = datetime.datetime.now() - datetime.timedelta(minutes=minutes)
    with SessionLocal() as session:
        tickets = session.query(SupportTicket).filter(
            SupportTicket.status == 'open',
            SupportTicket.assigned_admin_id == None,
            SupportTicket.created_at <= threshold
        ).order_by(SupportTicket.created_at.asc()).all()
        session.expunge_all()
        return tickets


def get_forgotten_tickets(minutes: int) -> list:
    """Ambil tiket yang sudah di-assign tapi admin tidak membalas selama lebih dari X menit."""
    threshold = datetime.datetime.now() - datetime.timedelta(minutes=minutes)
    with SessionLocal() as session:
        tickets = session.query(SupportTicket).filter(
            SupportTicket.status == 'open',
            SupportTicket.assigned_admin_id != None,
            SupportTicket.last_user_message_at == None, # Belum pernah dibalas admin (kalau sdh balas, minimal replied_at yg ada, tapi last_user_message_at update pas user balas)
            SupportTicket.created_at <= threshold
        ).order_by(SupportTicket.created_at.asc()).all()
        
        # Filter kedua: Jika admin sudah pernah balas (status='replied'), lalu user balas lagi (status='open' + last_user_message_at terupdate),
        # maka cek last_user_message_at <= threshold.
        tickets_susulan = session.query(SupportTicket).filter(
            SupportTicket.status == 'open',
            SupportTicket.assigned_admin_id != None,
            SupportTicket.last_user_message_at != None,
            SupportTicket.last_user_message_at <= threshold
        ).order_by(SupportTicket.last_user_message_at.asc()).all()
        
        all_forgotten = tickets + tickets_susulan
        # Dedup berdasarkan ticket_id untuk menghindari duplikasi dari overlap query
        seen_ids = set()
        deduped = []
        for t in all_forgotten:
            if t.ticket_id not in seen_ids:
                seen_ids.add(t.ticket_id)
                deduped.append(t)
        session.expunge_all()
        return deduped


def get_inactive_user_tickets(min_minutes: float, max_minutes: float = None, warned: bool = None) -> list:
    """
    Ambil tiket aktif (replied/open dengan assigned admin) di mana user tidak respon.
    
    Referensi waktu = last_user_message_at jika ada, fallback ke replied_at.
    
    Args:
        min_minutes: Minimum menit user tidak respon.
        max_minutes: Maximum menit (opsional, untuk rentang tertentu).
        warned: Filter berdasarkan status inactivity_warned (True/False/None = semua).
    """
    now = datetime.datetime.now()
    
    with SessionLocal() as session:
        query = session.query(SupportTicket).filter(
            SupportTicket.status == 'replied',
            SupportTicket.assigned_admin_id != None,
        )
        
        if warned is not None:
            query = query.filter(SupportTicket.inactivity_warned == warned)
        
        tickets = query.all()
        
        # Filter manual karena kita perlu fallback last_user_message_at → replied_at
        result = []
        for ticket in tickets:
            ref_time = ticket.last_user_message_at or ticket.replied_at
            if ref_time is None:
                continue
            
            inactivity_duration = now - ref_time
            inactivity_minutes = inactivity_duration.total_seconds() / 60.0
            
            if inactivity_minutes >= min_minutes:
                if max_minutes is None or inactivity_minutes < max_minutes:
                    result.append(ticket)
        
        session.expunge_all()
        return result


def set_inactivity_warned(ticket_id: str) -> bool:
    """Tandai bahwa peringatan inactivity sudah dikirim ke user."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(SupportTicket.ticket_id == ticket_id).first()
        if not ticket:
            return False
        ticket.inactivity_warned = True
        session.commit()
        return True


def auto_close_ticket(ticket_id: str) -> bool:
    """Tutup tiket secara otomatis karena inactivity user. Catat closed_at."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(SupportTicket.ticket_id == ticket_id).first()
        if not ticket or ticket.status == 'closed':
            return False
        ticket.status = 'closed'
        ticket.closed_at = datetime.datetime.now()
        ticket.admin_reply = (ticket.admin_reply or "") + "\n[AUTO-CLOSED: User tidak respon]"
        session.commit()
        return True


def update_ticket_rating(ticket_id: str, rating: int, feedback: str = None) -> bool:
    """Update rating (CSAT) dan feedback user untuk tiket yang sudah ditutup."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(SupportTicket.ticket_id == ticket_id).first()
        if not ticket:
            return False
        ticket.rating = rating
        if feedback:
            ticket.feedback = feedback
        session.commit()
        return True


def reopen_ticket(ticket_id: str) -> bool:
    """Re-open tiket yang sudah ditutup. Kembalikan status ke 'open' dan hapus closed_at."""
    with SessionLocal() as session:
        ticket = session.query(SupportTicket).filter(SupportTicket.ticket_id == ticket_id).first()
        if not ticket or ticket.status != 'closed':
            return False
        ticket.status = 'open'
        ticket.closed_at = None
        # Tambahkan indikator re-open di admin_reply atau conversation
        ticket.admin_reply = (ticket.admin_reply or "") + "\n[RE-OPENED BY USER]"
        session.commit()
        return True

