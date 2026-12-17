# -*- coding: utf-8 -*-
"""Konfigurasi, utilitas, dan health-check untuk unified hybrid scraper & OSINT KIIBOT."""

import asyncio
import importlib.util
import os
from pathlib import Path
from typing import Any, Coroutine
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)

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
    """Proxy opsional (http/socks5) untuk yt-dlp, instaloader, twscrape, playwright, httpx."""
    return (os.getenv("PROXY_URL", "") or "").strip()


def get_cookies_txt_path() -> str:
    """Cari file Netscape cookies.txt jika ada (untuk yt-dlp & gallery-dl)."""
    env_p = (os.getenv("COOKIES_TXT_FILE", "") or "").strip()
    if env_p and Path(env_p).exists():
        return str(Path(env_p).resolve())
    for candidate in (DATA_DIR / "cookies.txt", PROJECT_ROOT / "cookies.txt"):
        if candidate.exists():
            return str(candidate.resolve())
    return ""


def get_twitter_cookies_path() -> str:
    """Cari file twitter_cookies.json (untuk twikit)."""
    env_p = (os.getenv("TWITTER_COOKIES_FILE", "") or "").strip()
    if env_p:
        return str(Path(env_p).resolve())
    return str((DATA_DIR / "twitter_cookies.json").resolve())


def get_searxng_url() -> str:
    """URL instance SearXNG lokal/self-hosted (mis. http://127.0.0.1:8888)."""
    return (os.getenv("SEARXNG_URL", "http://127.0.0.1:8888") or "").strip().rstrip("/")


def get_rss_bridge_url() -> str:
    """URL instance RSS-Bridge lokal/self-hosted (mis. http://127.0.0.1:8080)."""
    return (os.getenv("RSS_BRIDGE_URL", "http://127.0.0.1:8080") or "").strip().rstrip("/")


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

    import concurrent.futures

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


def _check_http_alive(url: str, timeout: float = 2.0) -> bool:
    if not url:
        return False
    try:
        import requests

        r = requests.get(url, timeout=timeout)
        return r.status_code < 500
    except Exception:
        return False


def get_engine_status() -> dict[str, Any]:
    """Kumpulkan status seluruh modul scraper, OSINT, cookie, dan service opsional."""
    pkgs = {}
    for mod in (
        "yt_dlp",
        "gallery_dl",
        "instaloader",
        "twscrape",
        "twikit",
        "playwright",
        "trafilatura",
        "scrapling",
        "sherlock_project",
        "maigret",
        "holehe",
        "curl_cffi",
    ):
        pkgs[mod] = importlib.util.find_spec(mod) is not None

    cookies_txt = get_cookies_txt_path()
    tw_cookies = get_twitter_cookies_path()
    ig_user = (os.getenv("IG_USERNAME", "") or "").strip()
    tw_accounts = (os.getenv("TWSCRAPE_ACCOUNTS", "") or "").strip()

    searx_url = get_searxng_url()
    rss_url = get_rss_bridge_url()

    return {
        "mode": get_scraper_mode(),
        "proxy_configured": bool(get_proxy_url()),
        "packages": pkgs,
        "cookies_txt": bool(cookies_txt),
        "cookies_txt_path": cookies_txt,
        "twitter_auth": bool(tw_accounts or Path(tw_cookies).exists() or os.getenv("TWITTER_USERNAME")),
        "ig_auth": bool(ig_user or (os.getenv("IG_SESSION_FILE", "") and Path(os.getenv("IG_SESSION_FILE", "")).exists())),
        "searxng_url": searx_url,
        "searxng_alive": _check_http_alive(searx_url),
        "rss_bridge_url": rss_url,
        "rss_bridge_alive": _check_http_alive(rss_url),
        "apify_tokens": {
            "tiktok": bool(os.getenv("APIFY_TOKEN_TT", "")),
            "instagram": bool(os.getenv("APIFY_TOKEN_IG", "")),
            "twitter": bool(os.getenv("APIFY_TOKEN_X", "")),
        },
    }
