import datetime
import pytz
import sys
import os

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from database import crud
import config

tz_wib = pytz.timezone(config.TZ)


def ensure_admin_subscription(uid: int):
    """Pastikan UID admin yang terdaftar di ADMIN_IDS selalu aktif sebagai PREMIUM."""
    if uid not in config.ADMIN_IDS:
        return None
    now = datetime.datetime.now(tz_wib).replace(tzinfo=None)
    user = crud.get_user_subscription(uid)
    if (
        not user
        or not user.is_active
        or user.tier != "premium"
        or not user.subscription_end
        or now > user.subscription_end
    ):
        end = now + datetime.timedelta(days=3650)
        uname = user.username if (user and user.username) else f"admin_{uid}"
        crud.create_or_update_subscription(
            uid=uid,
            username=uname,
            tier="premium",
            start_date=now,
            end_date=end,
            tokens=config.PREMIUM_TOKENS,
        )
        user = crud.get_user_subscription(uid)
    return user


def ensure_all_admins():
    """Sinkronkan seluruh ADMIN_IDS ke tabel langganan sebagai PREMIUM aktif."""
    for admin_uid in config.ADMIN_IDS:
        ensure_admin_subscription(admin_uid)


def check_subscription(uid: int):
    """
    Cek apakah user memiliki subscription aktif dan belum expire.
    Return: (True, tier) jika aktif, (False, pesan_error) jika tidak.
    """
    if uid in config.ADMIN_IDS:
        user = ensure_admin_subscription(uid)
        if user:
            return True, user.tier

    user = crud.get_user_subscription(uid)
    if not user or not user.is_active:
        return False, "Tidak ada langganan (subscription) aktif."

    # Guard: subscription_end bisa None jika data corrupt
    if not user.subscription_end:
        crud.deactivate_subscription(uid)
        return False, "Data langganan tidak valid. Hubungi admin."

    now = datetime.datetime.now(tz_wib).replace(tzinfo=None)
    if now > user.subscription_end:
        crud.deactivate_subscription(uid)
        return False, "Masa aktif langganan Anda telah habis."

    return True, user.tier


def check_daily_limits(uid: int, tier: str, requested_data: int):
    """
    Cek apakah user masih dalam batas limit harian.
    Otomatis reset counter jika sudah hari baru.
    Return: (True, "OK") atau (False, pesan_error).
    """
    if uid in config.ADMIN_IDS:
        return True, "OK"

    limits = config.LIMITS.get(tier)
    if not limits:
        return False, "Tier tidak valid."

    # Reload user dari DB (fresh data)
    user = crud.get_user_subscription(uid)
    if not user:
        return False, "User tidak ditemukan."

    today = datetime.datetime.now(tz_wib).date()

    # Reset counter harian jika belum reset hari ini
    if user.daily_reset_date is None or user.daily_reset_date != today:
        crud.reset_daily_counters(uid, today)
        # Reload ulang setelah reset
        user = crud.get_user_subscription(uid)

    if user.daily_scrape_count >= limits["max_scrapes"]:
        return False, (
            f"Batas scraping harian Anda telah tercapai "
            f"({user.daily_scrape_count}/{limits['max_scrapes']} sesi). "
            "Reset otomatis pukul 00:00 WIB."
        )

    if user.daily_data_count + requested_data > limits["max_data_per_day"]:
        sisa = limits["max_data_per_day"] - user.daily_data_count
        return False, (
            f"Batas total data harian hampir tercapai. "
            f"Sisa kuota hari ini: {sisa:,} data."
        )

    if requested_data > limits["max_data_per_scrape"]:
        return False, (
            f"Jumlah data melebihi batas per sesi untuk tier {tier.upper()} "
            f"(maks {limits['max_data_per_scrape']:,} data/sesi)."
        )

    return True, "OK"


