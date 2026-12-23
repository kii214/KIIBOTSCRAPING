"""
Shared Telegram response safety, layout chunking, and input sanitization helpers.
Prevents:
  - Telegram 4096-character BadRequest overflows
  - Markdown entity parsing crashes (automatic plain-text fallback)
  - Harmless 'Message is not modified' crashes on inline keyboard edits
  - Path traversal via untrusted uploaded filenames or scraped keywords
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import Any

from telegram.error import BadRequest, NetworkError, RetryAfter, TimedOut

logger = logging.getLogger("kiibot.tg")

TG_SAFE_LIMIT = 4000


def sanitize_filename(name: Any, default: str = "file", max_len: int = 64) -> str:
    """Sanitize untrusted filename/keyword into a safe single path component."""
    raw = os.path.basename(str(name or "").replace("\\", "/")).strip()
    raw = raw.replace("..", "")
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", raw).strip("._-")
    if not cleaned:
        cleaned = default
    return cleaned[:max_len]


def split_telegram_message(text: str, max_len: int = TG_SAFE_LIMIT) -> list[str]:
    """Split a long Telegram message into chunks <= max_len, preferring line breaks."""
    s = str(text or "")
    if not s:
        return [""]
    if len(s) <= max_len:
        return [s]

    chunks: list[str] = []
    cur: list[str] = []
    cur_len = 0

    for line in s.splitlines(keepends=True):
        if len(line) > max_len:
            if cur:
                chunks.append("".join(cur).rstrip())
                cur, cur_len = [], 0
            for i in range(0, len(line), max_len):
                part = line[i : i + max_len]
                if part:
                    chunks.append(part.rstrip("\n"))
            continue

        if cur_len + len(line) > max_len and cur:
            chunks.append("".join(cur).rstrip())
            cur, cur_len = [line], len(line)
        else:
            cur.append(line)
            cur_len += len(line)

    if cur:
        tail = "".join(cur).rstrip()
        if tail:
            chunks.append(tail)

    return chunks or [s[:max_len]]


def _is_parse_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return (
        "parse entities" in msg
        or "can't find end of the entity" in msg
        or "entity" in msg and "byte offset" in msg
    )


def _is_not_modified(exc: Exception) -> bool:
    return "message is not modified" in str(exc).lower()


async def send_safe_md(
    bot,
    chat_id: int,
    text: str,
    parse_mode: str | None = "Markdown",
    reply_markup: Any = None,
    disable_web_page_preview: bool = False,
    **kwargs,
):
    """Send message safely with automatic >4000-char chunking and Markdown fallback."""
    chunks = split_telegram_message(text, TG_SAFE_LIMIT)
    last_msg = None
    for idx, chunk in enumerate(chunks):
        rm = reply_markup if idx == len(chunks) - 1 else None
        try:
            last_msg = await bot.send_message(
                chat_id=chat_id,
                text=chunk,
                parse_mode=parse_mode,
                reply_markup=rm,
                disable_web_page_preview=disable_web_page_preview,
                **kwargs,
            )
        except BadRequest as exc:
            if parse_mode and _is_parse_error(exc):
                last_msg = await bot.send_message(
                    chat_id=chat_id,
                    text=chunk,
                    parse_mode=None,
                    reply_markup=rm,
                    disable_web_page_preview=disable_web_page_preview,
                    **kwargs,
                )
            else:
                raise
    return last_msg


async def reply_safe_md(
    message,
    text: str,
    parse_mode: str | None = "Markdown",
    reply_markup: Any = None,
    disable_web_page_preview: bool = False,
    **kwargs,
):
    """Reply to a Telegram Message with automatic chunking and Markdown fallback."""
    chunks = split_telegram_message(text, TG_SAFE_LIMIT)
    last_msg = None
    for idx, chunk in enumerate(chunks):
        rm = reply_markup if idx == len(chunks) - 1 else None
        try:
            last_msg = await message.reply_text(
                chunk,
                parse_mode=parse_mode,
                reply_markup=rm,
                disable_web_page_preview=disable_web_page_preview,
                **kwargs,
            )
        except BadRequest as exc:
            if parse_mode and _is_parse_error(exc):
                last_msg = await message.reply_text(
                    chunk,
                    parse_mode=None,
                    reply_markup=rm,
                    disable_web_page_preview=disable_web_page_preview,
                    **kwargs,
                )
            else:
                raise
    return last_msg


async def edit_safe_md(
    target,
    text: str,
    parse_mode: str | None = "Markdown",
    reply_markup: Any = None,
    disable_web_page_preview: bool = False,
):
    """
    Edit a CallbackQuery message or regular Message safely.
    - Ignores 'Message is not modified'
    - Falls back to plain text if Markdown entity parsing fails
    - Splits overflow beyond 4000 chars into follow-up messages
    """
    chunks = split_telegram_message(text, TG_SAFE_LIMIT)
    first = chunks[0]
    first_rm = reply_markup if len(chunks) == 1 else None

    edit_fn = target.edit_message_text if hasattr(target, "edit_message_text") else target.edit_text
    base_msg = target.message if hasattr(target, "message") and hasattr(target, "edit_message_text") else target

    result = None
    try:
        result = await edit_fn(
            first,
            parse_mode=parse_mode,
            reply_markup=first_rm,
            disable_web_page_preview=disable_web_page_preview,
        )
    except BadRequest as exc:
        if _is_not_modified(exc):
            return base_msg
        if parse_mode and _is_parse_error(exc):
            try:
                result = await edit_fn(
                    first,
                    parse_mode=None,
                    reply_markup=first_rm,
                    disable_web_page_preview=disable_web_page_preview,
                )
            except BadRequest as exc2:
                if _is_not_modified(exc2):
                    return base_msg
                raise
        else:
            raise

    if len(chunks) > 1 and base_msg is not None:
        for idx, extra_chunk in enumerate(chunks[1:], start=1):
            rm = reply_markup if idx == len(chunks) - 1 else None
            await reply_safe_md(
                base_msg,
                extra_chunk,
                parse_mode=parse_mode,
                reply_markup=rm,
                disable_web_page_preview=disable_web_page_preview,
            )
    return result


async def handle_telegram_error(update: Any, context: Any, label: str = "bot") -> None:
    """Global PTB error handler: absorbs transient network blips and avoids raw tracebacks to users."""
    error = getattr(context, "error", None)
    if isinstance(error, (NetworkError, TimedOut)):
        logger.warning(f"[{label}] Transient network error: {error}")
        return
    if isinstance(error, RetryAfter):
        logger.warning(f"[{label}] Rate limited by Telegram, retry after {error.retry_after}s")
        return

    logger.error(f"[{label}] Unhandled exception during update:", exc_info=error)
    if update and getattr(update, "effective_message", None):
        try:
            await update.effective_message.reply_text(
                "⚠️ Terjadi gangguan internal sementara saat memproses permintaan. Silakan coba lagi atau hubungi admin."
            )
        except Exception:
            pass


# ── Anti-double-click, anti-spam, notification cooldown, and single-instance locks ──

_GUARD_LOCK = threading.Lock()
_CALLBACK_SEEN: dict[tuple[Any, ...], float] = {}
_RATE_SEEN: dict[tuple[str, Any], float] = {}
_ACTIVE_JOBS: dict[tuple[str, int], float] = {}
_LOCK_HANDLES: list[Any] = []


def _prune_dict(store: dict[Any, float], now: float, max_size: int = 4096) -> None:
    if len(store) < max_size:
        return
    expired = [k for k, exp in store.items() if exp <= now]
    for k in expired:
        store.pop(k, None)


def claim_callback(query: Any, scope: str = "cb", ttl: float = 3.0) -> bool:
    """
    Prevent double-execution from double clicks or Telegram callback retries.
    Returns True only once per (scope, uid, chat_id, message_id, data) within `ttl` seconds.
    """
    if query is None:
        return False
    uid = getattr(getattr(query, "from_user", None), "id", 0)
    msg = getattr(query, "message", None)
    chat_id = getattr(getattr(msg, "chat", None), "id", 0)
    msg_id = getattr(msg, "message_id", 0)
    data = getattr(query, "data", "") or ""
    qid = getattr(query, "id", "") or ""
    now = time.monotonic()

    msg_key = (scope, "msg", uid, chat_id, msg_id, data)
    qid_key = (scope, "qid", qid) if qid else None

    with _GUARD_LOCK:
        _prune_dict(_CALLBACK_SEEN, now)
        if qid_key and _CALLBACK_SEEN.get(qid_key, 0.0) > now:
            return False
        if _CALLBACK_SEEN.get(msg_key, 0.0) > now:
            return False
        _CALLBACK_SEEN[msg_key] = now + ttl
        if qid_key:
            _CALLBACK_SEEN[qid_key] = now + max(ttl, 60.0)
        return True


def check_rate_limit(bucket: str, uid: int, cooldown: float = 1.5) -> bool:
    """Return True if user action is allowed, False if clicked/sent faster than `cooldown`."""
    now = time.monotonic()
    key = (bucket, uid)
    with _GUARD_LOCK:
        _prune_dict(_RATE_SEEN, now)
        if _RATE_SEEN.get(key, 0.0) > now:
            return False
        _RATE_SEEN[key] = now + cooldown
        return True


def should_notify_cooldown(bucket: str, key: Any, cooldown: float = 1800.0) -> bool:
    """Return True at most once per `cooldown` seconds for a given notification key."""
    return check_rate_limit(f"notif:{bucket}", key, cooldown=cooldown)


def try_acquire_user_job(scope: str, uid: int, ttl: float = 600.0) -> bool:
    """Prevent the same user from launching duplicate heavy jobs concurrently."""
    now = time.monotonic()
    key = (scope, int(uid))
    with _GUARD_LOCK:
        exp = _ACTIVE_JOBS.get(key, 0.0)
        if exp > now:
            return False
        _ACTIVE_JOBS[key] = now + ttl
        return True


def release_user_job(scope: str, uid: int) -> None:
    """Release an active per-user job guard."""
    with _GUARD_LOCK:
        _ACTIVE_JOBS.pop((scope, int(uid)), None)


def acquire_instance_lock(lock_name: str, lock_dir: str = "./data") -> bool:
    """
    Acquire an exclusive non-blocking OS lockfile so only one process per bot runs.
    Returns True if lock acquired, False if another process already holds it.
    """
    try:
        os.makedirs(lock_dir, exist_ok=True)
        lock_path = os.path.join(lock_dir, f"{sanitize_filename(lock_name, 'bot')}.lock")
        fh = open(lock_path, "a+", encoding="utf-8")
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            try:
                msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                fh.close()
                return False
        else:
            import fcntl

            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fh.close()
                return False

        fh.seek(0)
        fh.truncate()
        fh.write(str(os.getpid()))
        fh.flush()
        _LOCK_HANDLES.append(fh)
        return True
    except Exception as exc:
        logger.warning(f"[lock:{lock_name}] Gagal membuat lockfile (lanjut): {exc}")
        return True
