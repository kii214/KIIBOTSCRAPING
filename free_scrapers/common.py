# -*- coding: utf-8 -*-
"""Konfigurasi & utilitas bersama untuk hybrid/free scraper engine KIIBOT."""

import asyncio
import os
from pathlib import Path
from typing import Any, Coroutine
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

# Load root .env jika variabel belum dimuat
_root_env = PROJECT_ROOT / ".env"
if _root_env.exists():
    load_dotenv(_root_env, override=False)


def get_scraper_mode() -> str:
    """Ambil mode scraper: 'hybrid' (default), 'free', atau 'apify'."""
    mode = (os.getenv("SCRAPER_MODE", "hybrid") or "hybrid").strip().lower()
    if mode not in ("hybrid", "free", "apify"):
        return "hybrid"
    return mode


def get_proxy_url() -> str:
    """Proxy opsional (http/socks5) untuk yt-dlp, instaloader, twscrape, playwright."""
    return (os.getenv("PROXY_URL", "") or "").strip()


def should_prefer_free(limit: int, has_apify_token: bool, mode: str | None = None) -> bool:
    """
    Tentukan apakah engine gratis dijalankan lebih dulu:
    - mode == 'free'  -> selalu pakai free engine dulu
    - mode == 'apify' -> selalu pakai apify dulu
    - mode == 'hybrid':
        * jika token Apify kosong -> free engine
        * jika limit > 50        -> free engine dulu (karena Apify dibatasi ~50 data)
        * selain itu             -> Apify dulu (cepat), fallback ke free engine jika gagal
    """
    m = mode or get_scraper_mode()
    if m == "free":
        return True
    if m == "apify":
        return False
    if not has_apify_token:
        return True
    return int(limit) > 50


def run_coro_sync(coro: Coroutine[Any, Any, Any]) -> Any:
    """Jalankan coroutine secara aman dari thread sinkron (run_in_executor)."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    # Jika dipanggil dari thread yang kebetulan punya running loop, jalankan di thread baru
    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()
