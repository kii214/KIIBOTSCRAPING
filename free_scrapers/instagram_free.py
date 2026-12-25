# -*- coding: utf-8 -*-
"""Scraper Instagram gratis (Instaloader + fallback Playwright) tanpa batas 50 data."""

import logging
import os
import time
from pathlib import Path
from typing import Any

from free_scrapers.common import DATA_DIR, get_proxy_url, run_coro_sync
from free_scrapers.discovery_free import search_searxng

logger = logging.getLogger("unified")


def _build_instaloader():
    import instaloader

    class _FastFailRateController(instaloader.RateController):
        """Hindari hang lama saat IG mengembalikan 429 pada mode anonim."""
        def sleep(self, secs: float):
            if secs > 5:
                raise RuntimeError(f"Instagram rate limit (429), diminta tunggu {int(secs)}s.")
            time.sleep(secs)

        def handle_429(self, query_type: str) -> None:
            raise RuntimeError("Instagram rate limit (429) — perlu login/session IG atau kuota Apify.")

    L = instaloader.Instaloader(
        download_pictures=False,
        download_videos=False,
        download_video_thumbnails=False,
        download_geotags=False,
        download_comments=False,
        save_metadata=False,
        compress_json=False,
        quiet=True,
        max_connection_attempts=1,
        request_timeout=15.0,
        rate_controller=lambda ctx: _FastFailRateController(ctx),
    )

    proxy = get_proxy_url()
    if proxy:
        L.context._session.proxies.update({"http": proxy, "https": proxy})

    ig_user = (os.getenv("IG_USERNAME", "") or "").strip()
    ig_pass = (os.getenv("IG_PASSWORD", "") or "").strip()
    session_file = (os.getenv("IG_SESSION_FILE", "") or "").strip()

    if session_file and Path(session_file).exists() and ig_user:
        try:
            L.load_session_from_file(ig_user, session_file)
            return L
        except Exception as e:
            logger.warning(f"[Instagram Free] Gagal load session file: {e}")

    if ig_user:
        default_session = DATA_DIR / f"ig_session_{ig_user}"
        if default_session.exists():
            try:
                L.load_session_from_file(ig_user, str(default_session))
                return L
            except Exception:
                pass
        if ig_pass:
            try:
                L.login(ig_user, ig_pass)
                L.save_session_to_file(str(default_session))
            except Exception as e:
                logger.warning(f"[Instagram Free] Login IG gagal ({ig_user}), lanjut mode anonim: {e}")

    return L


def _post_to_item(post: Any, fallback_user: str = "") -> dict[str, Any]:
    sc = getattr(post, "shortcode", "") or ""
    owner = getattr(post, "owner_username", "") or fallback_user or "unknown"
    ts = getattr(post, "date_utc", None)
    return {
        "shortCode": sc,
        "ownerUsername": owner,
        "caption": getattr(post, "caption", "") or "",
        "likesCount": int(getattr(post, "likes", 0) or 0),
        "commentsCount": int(getattr(post, "comments", 0) or 0),
        "timestamp": ts.isoformat() if ts else "",
        "url": f"https://www.instagram.com/p/{sc}/" if sc else "",
    }


async def _scrape_ig_profile_playwright(username: str, limit: int) -> list[dict[str, Any]]:
    from playwright.async_api import async_playwright

    items: list[dict[str, Any]] = []
    seen_sc: set[str] = set()
    proxy = get_proxy_url()
    clean_user = username.strip().lstrip("@").rstrip("/").split("/")[-1]
    url = f"https://www.instagram.com/{clean_user}/"

    async with async_playwright() as p:
        launch_args: dict[str, Any] = {
            "headless": True,
            "args": ["--no-sandbox", "--disable-dev-shm-usage", "--disable-blink-features=AutomationControlled"],
        }
        if proxy:
            launch_args["proxy"] = {"server": proxy}

        browser = await p.chromium.launch(**launch_args)
        try:
            ctx = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                locale="id-ID",
            )
            page = await ctx.new_page()

            async def _on_resp(resp):
                if resp.status != 200:
                    return
                if not any(k in resp.url for k in ("web_profile_info", "/graphql/query", "/api/v1/feed/user")):
                    return
                try:
                    data = await resp.json()
                except Exception:
                    return
                # web_profile_info format
                edges = (
                    data.get("data", {})
                    .get("user", {})
                    .get("edge_owner_to_timeline_media", {})
                    .get("edges", [])
                )
                for edge in edges:
                    node = edge.get("node") or {}
                    sc = node.get("shortcode") or ""
                    if not sc or sc in seen_sc:
                        continue
                    seen_sc.add(sc)
                    cap_edges = (node.get("edge_media_to_caption") or {}).get("edges") or []
                    caption = (cap_edges[0].get("node") or {}).get("text", "") if cap_edges else ""
                    items.append(
                        {
                            "shortCode": sc,
                            "ownerUsername": clean_user,
                            "caption": caption,
                            "likesCount": int((node.get("edge_liked_by") or {}).get("count") or (node.get("edge_media_preview_like") or {}).get("count") or 0),
                            "commentsCount": int((node.get("edge_media_to_comment") or {}).get("count") or 0),
                            "timestamp": node.get("taken_at_timestamp") or "",
                            "url": f"https://www.instagram.com/p/{sc}/",
                        }
                    )

            page.on("response", _on_resp)
            await page.goto(url, wait_until="domcontentloaded", timeout=30000)
            await page.wait_for_timeout(3000)
            for _ in range(min(20, max(4, limit // 12))):
                if len(items) >= limit:
                    break
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(1500)
        finally:
            await browser.close()

    return items[:limit]


def scrape_instagram_free(jenis: str, nilai: str, limit: int) -> dict[str, Any]:
    """
    Scrape Instagram gratis tanpa batas 50 item memakai Instaloader (+ Playwright fallback untuk profile).
    Return: {"success": bool, "items": list[dict], "source": str, "message": str}
    """
    import instaloader

    clean_val = nilai.strip()
    if "instagram.com/" in clean_val:
        clean_val = clean_val.rstrip("/").split("/")[-1]
    clean_val = clean_val.lstrip("@#")

    try:
        L = _build_instaloader()
        items: list[dict[str, Any]] = []

        if jenis == "profile":
            profile = instaloader.Profile.from_username(L.context, clean_val)
            for idx, post in enumerate(profile.get_posts()):
                items.append(_post_to_item(post, fallback_user=clean_val))
                if len(items) >= limit:
                    break
                if idx > 0 and idx % 20 == 0:
                    time.sleep(1.0)
            if items:
                return {"success": True, "items": items, "source": "instaloader", "message": ""}
            return {"success": False, "items": [], "source": "instaloader", "message": f"Profil @{clean_val} tidak memiliki postingan publik."}

        if jenis == "hashtag":
            hashtag = instaloader.Hashtag.from_name(L.context, clean_val)
            for idx, post in enumerate(hashtag.get_posts()):
                items.append(_post_to_item(post))
                if len(items) >= limit:
                    break
                if idx > 0 and idx % 20 == 0:
                    time.sleep(1.0)
            if items:
                return {"success": True, "items": items, "source": "instaloader", "message": ""}
            return {"success": False, "items": [], "source": "instaloader", "message": f"Hashtag #{clean_val} kosong atau butuh login IG."}

        return {"success": False, "items": [], "source": "instaloader", "message": f"Tipe input IG tidak dikenal: {jenis}"}

    except Exception as e:
        err_msg = str(e)
        logger.warning(f"[Instagram Free] Instaloader error ({jenis} {clean_val}): {err_msg}")
        if jenis == "profile":
            try:
                pw_items = run_coro_sync(_scrape_ig_profile_playwright(clean_val, limit))
                if pw_items:
                    return {"success": True, "items": pw_items, "source": "playwright", "message": ""}
            except Exception as pw_e:
                logger.warning(f"[Instagram Free] Playwright fallback gagal: {pw_e}")
        # Fallback discovery publik via SearXNG (jika container aktif)
        sx_query = f"#{clean_val}" if jenis == "hashtag" else clean_val
        sx = search_searxng(sx_query, site_filter="instagram.com", limit=limit)
        if sx.get("success") and sx.get("results"):
            sx_items = [
                {
                    "shortCode": "",
                    "ownerUsername": clean_val if jenis == "profile" else "instagram",
                    "caption": r["content"] or r["title"],
                    "likesCount": 0,
                    "commentsCount": 0,
                    "timestamp": r.get("publishedDate") or "",
                    "url": r["url"],
                }
                for r in sx["results"]
            ]
            return {"success": True, "items": sx_items[:limit], "source": "searxng", "message": ""}
        return {"success": False, "items": [], "source": "instaloader", "message": err_msg}
