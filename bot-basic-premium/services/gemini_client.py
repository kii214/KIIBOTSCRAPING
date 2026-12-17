# -*- coding: utf-8 -*-
"""
gemini_client.py — Warung OSINT
================================
Modul terpusat untuk manajemen Gemini API Key Rotation.

Mendukung hingga 5 API key (GEMINI_API_KEY_1 s/d GEMINI_API_KEY_5).
Sistem ini secara otomatis:
  - Mencoba API key satu per satu secara berurutan
  - Berpindah ke key berikutnya jika key aktif kena rate limit (429/QUOTA_EXCEEDED)
  - Berpindah ke key berikutnya jika terjadi error autentikasi
  - Menyimpan index key aktif saat ini agar tidak selalu mulai dari awal
  - Mereset ke key pertama jika semua key sudah dicoba

Cara pakai:
    from services.gemini_client import call_gemini

    result = call_gemini(
        prompt="Buat ringkasan...",
        model_name="gemini-2.5-flash",
        generation_config={"temperature": 0.4, "max_output_tokens": 4096},
    )
    # result -> string (teks output dari Gemini) atau None jika semua key gagal
"""
import logging
import time
import threading

# pyrefly: ignore [missing-import]
import google.generativeai as genai
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

logger = logging.getLogger("gemini_client")

# ──────────────────────────────────────────────────────────────────────────────
# Load semua API key dari config (urutan: GEMINI_API_KEY_1 -> ... -> _5)
# Juga mendukung GEMINI_API_KEY tunggal sebagai fallback
# ──────────────────────────────────────────────────────────────────────────────
def _load_all_keys() -> list[str]:
    """
    Load semua API key yang valid dari config.
    Skip key yang kosong atau duplikat.
    Bekerja dengan 1, 2, 3, 4, atau 5 key.
    """
    keys = []
    seen = set()
    # Cek GEMINI_API_KEY_1 s/d GEMINI_API_KEY_5
    for i in range(1, 6):
        k = (getattr(config, f"GEMINI_API_KEY_{i}", None) or "").strip()
        if k and k not in seen:
            keys.append(k)
            seen.add(k)
    # Fallback ke GEMINI_API_KEY tunggal (legacy) jika tidak ada yang bernomor
    if not keys:
        k = (getattr(config, "GEMINI_API_KEY", None) or "").strip()
        if k and k not in seen:
            keys.append(k)
    total = len(keys)
    if total == 0:
        logger.warning("[GeminiClient] Tidak ada GEMINI_API_KEY yang diset di .env!")
    else:
        logger.info(f"[GeminiClient] {total} API key terdaftar dan siap digunakan.")
    return keys

ALL_API_KEYS: list[str] = _load_all_keys()

# State internal — protected dengan threading lock
_lock = threading.Lock()
# Pastikan index awal tidak out-of-range
_current_key_index = 0 if ALL_API_KEYS else -1
_failed_keys: set[int] = set()  # index key yang sudah pasti gagal (auth error)


def _get_key_count() -> int:
    return len(ALL_API_KEYS)


def _key_label(index: int) -> str:
    return f"API Key #{index + 1}"


def _get_next_key_index(after: int) -> int | None:
    """Ambil index key berikutnya yang masih valid (bukan auth-failed)."""
    total = _get_key_count()
    if total == 0:
        return None
    for offset in range(1, total + 1):
        idx = (after + offset) % total
        if idx not in _failed_keys:
            return idx
    return None  # Semua key sudah di-blacklist


# ──────────────────────────────────────────────────────────────────────────────
# Fungsi utama: call_gemini
# ──────────────────────────────────────────────────────────────────────────────
def call_gemini(
    prompt: str,
    model_name: str = "gemini-2.5-flash",
    generation_config: dict = None,
    system_instruction: str = None,
    history: list = None,
    max_key_attempts: int = None,
) -> str | None:
    """
    Panggil Gemini API dengan rotasi key otomatis.

    Args:
        prompt          : Teks prompt yang akan dikirim ke Gemini.
        model_name      : Nama model Gemini (default: gemini-2.5-flash).
        generation_config: Dict konfigurasi generasi (temperature, dll).
        system_instruction: System prompt opsional (untuk chat).
        history         : Riwayat percakapan untuk multi-turn chat.
        max_key_attempts: Berapa key max dicoba. Default = semua key.

    Returns:
        String output dari Gemini, atau None jika semua key gagal.
    """
    global _current_key_index

    if not ALL_API_KEYS:
        logger.error("[GeminiClient] Tidak ada API key yang tersedia. Set GEMINI_API_KEY_1 di .env!")
        return None

    if generation_config is None:
        generation_config = {"temperature": 0.4, "top_p": 0.9, "max_output_tokens": 4096}

    total_keys = len(ALL_API_KEYS)

    # Pastikan max_key_attempts tidak melebihi jumlah key yang ada
    if max_key_attempts is None:
        max_key_attempts = total_keys
    else:
        max_key_attempts = min(max_key_attempts, total_keys)

    with _lock:
        # Clamp index ke range valid (jika key berkurang sejak startup)
        start_index = _current_key_index % total_keys

    tried_indices = set()
    current_idx = start_index

    for attempt_num in range(max_key_attempts):
        if current_idx in _failed_keys:
            # Lewati key yang sudah blacklist karena auth error
            next_idx = _get_next_key_index(current_idx)
            if next_idx is None or next_idx in tried_indices:
                logger.error("[GeminiClient] Semua key sudah dicoba/blacklisted. Abort.")
                return None
            current_idx = next_idx
            continue

        api_key = ALL_API_KEYS[current_idx]
        tried_indices.add(current_idx)
        label = _key_label(current_idx)

        try:
            logger.info(f"[GeminiClient] Menggunakan {label} — model: {model_name} — attempt {attempt_num + 1}/{max_key_attempts}")

            # Konfigurasi genai dengan key saat ini
            genai.configure(api_key=api_key)

            kwargs = {}
            if system_instruction:
                kwargs["system_instruction"] = system_instruction

            model = genai.GenerativeModel(
                model_name=model_name,
                generation_config=generation_config,
                **kwargs
            )

            # Multi-turn chat atau single prompt
            if history is not None:
                chat = model.start_chat(history=history)
                response = chat.send_message(prompt)
            else:
                response = model.generate_content(prompt)

            result = response.text.strip()
            logger.info(f"[GeminiClient] Sukses dengan {label} ({len(result)} chars).")

            # Simpan key yang berhasil sebagai key aktif
            with _lock:
                _current_key_index = current_idx

            return result

        except Exception as e:
            err_str = str(e).lower()
            is_quota  = any(x in err_str for x in ["quota", "429", "resource_exhausted", "rate_limit", "too many"])
            is_auth   = any(x in err_str for x in ["api key", "401", "invalid_argument", "api_key_invalid", "permission_denied"])

            if is_auth:
                logger.warning(f"[GeminiClient] {label} AUTH ERROR — key diblacklist. Error: {e}")
                with _lock:
                    _failed_keys.add(current_idx)
            elif is_quota:
                logger.warning(f"[GeminiClient] {label} RATE LIMIT / QUOTA — pindah ke key berikutnya. Error: {e}")
            else:
                logger.warning(f"[GeminiClient] {label} ERROR ({type(e).__name__}): {e} — pindah ke key berikutnya.")

            # Ambil key berikutnya
            next_idx = _get_next_key_index(current_idx)
            if next_idx is None or next_idx in tried_indices:
                logger.error(f"[GeminiClient] Tidak ada key lain yang tersisa. Semua sudah dicoba.")
                break

            logger.info(f"[GeminiClient] Rotasi ke {_key_label(next_idx)}...")
            with _lock:
                _current_key_index = next_idx
            current_idx = next_idx
            time.sleep(1)  # Jeda kecil sebelum coba key berikutnya

    logger.error(f"[GeminiClient] Semua {max_key_attempts} key dicoba, semua gagal.")
    return None


# ──────────────────────────────────────────────────────────────────────────────
# Status info — untuk logging / diagnostik
# ──────────────────────────────────────────────────────────────────────────────
def get_status() -> dict:
    """Return status saat ini dari key rotation pool."""
    with _lock:
        current = _current_key_index
        failed  = set(_failed_keys)
    total = _get_key_count()
    available = [i for i in range(total) if i not in failed]
    return {
        "total_keys"   : total,
        "current_key"  : current + 1,  # 1-indexed untuk user-friendly
        "available_keys": [i + 1 for i in available],
        "blacklisted"  : [i + 1 for i in failed],
    }


def reset_failed_keys():
    """Reset semua key yang di-blacklist (berguna untuk restart manual)."""
    global _failed_keys
    with _lock:
        _failed_keys = set()
    logger.info("[GeminiClient] Semua blacklisted key telah direset.")
