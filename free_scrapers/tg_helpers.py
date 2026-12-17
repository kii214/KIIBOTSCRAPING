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
