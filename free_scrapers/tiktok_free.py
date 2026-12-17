# -*- coding: utf-8 -*-
"""Scraper TikTok gratis (yt-dlp + gallery-dl + Playwright) tanpa batas 50 data."""

import json
import logging
import subprocess
import sys
from typing import Any
from urllib.parse import quote_plus

from free_scrapers.common import get_cookies_txt_path, get_proxy_url, run_coro_sync
from free_scrapers.discovery_free import search_searxng

logger = logging.getLogger("unified")


def _norm_from_ytdlp(entry: dict[str, Any], fallback_user: str = "") -> dict[str, Any]:
    vid = str(entry.get("id") or "").strip()
    user = (
        entry.get("uploader")
        or entry.get("channel")
        or fallback_user
        or entry.get("uploader_id")
        or ""
    )
    user = str(user).lstrip("@")
    web_url = str(entry.get("webpage_url") or entry.get("url") or "")
    if (not web_url or "tiktok.com" not in web_url) and vid and user:
        web_url = f"https://www.tiktok.com/@{user}/video/{vid}"

    artists = entry.get("artists")
    if isinstance(artists, list):
        music_author = ", ".join(str(a) for a in artists if a)
    else:
        music_author = str(entry.get("artist") or artists or "")

    return {
        "id": vid,
        "text": entry.get("description") or entry.get("title") or "",
        "diggCount": int(entry.get("like_count") or 0),
        "commentCount": int(entry.get("comment_count") or 0),
        "shareCount": int(entry.get("repost_count") or entry.get("share_count") or 0),
        "playCount": int(entry.get("view_count") or 0),
        "createTime": entry.get("timestamp") or entry.get("upload_date") or "",
        "webVideoUrl": web_url,
        "authorMeta": {"name": user, "id": str(entry.get("uploader_id") or entry.get("channel_id") or "")},
        "musicMeta": {
            "musicName": entry.get("track") or "",
            "musicAuthor": music_author,
        },
    }


def _norm_from_tiktok_api(item: dict[str, Any]) -> dict[str, Any]:
    """Normalisasi JSON item dari API internal web TikTok (search / challenge)."""
    vid = str(item.get("id") or "").strip()
    author = item.get("author") or {}
    if not isinstance(author, dict):
        author = {}
    user = str(author.get("uniqueId") or author.get("nickname") or "").lstrip("@")
    stats = item.get("stats") or {}
    if not isinstance(stats, dict):
        stats = {}
    music = item.get("music") or {}
    if not isinstance(music, dict):
        music = {}

    return {
        "id": vid,
        "text": item.get("desc") or "",
        "diggCount": int(stats.get("diggCount") or 0),
        "commentCount": int(stats.get("commentCount") or 0),
        "shareCount": int(stats.get("shareCount") or 0),
        "playCount": int(stats.get("playCount") or 0),
        "createTime": item.get("createTime") or "",
        "webVideoUrl": f"https://www.tiktok.com/@{user}/video/{vid}" if (vid and user) else "",
        "authorMeta": {"name": user, "id": str(author.get("id") or "")},
        "musicMeta": {
            "musicName": music.get("title") or "",
            "musicAuthor": music.get("authorName") or "",
        },
    }


def _scrape_profile_ytdlp(username: str, limit: int) -> list[dict[str, Any]]:
    from yt_dlp import YoutubeDL

    clean_user = username.strip().lstrip("@")
    if "tiktok.com/" in clean_user:
        url = clean_user
    else:
        url = f"https://www.tiktok.com/@{clean_user}"

    ydl_opts: dict[str, Any] = {
        "quiet": True,
        "no_warnings": True,
        "ignoreerrors": True,
        "skip_download": True,
        "extract_flat": "in_playlist",
        "playlistend": int(limit),
        "socket_timeout": 20,
        "retries": 2,
    }
    proxy = get_proxy_url()
    if proxy:
        ydl_opts["proxy"] = proxy
    cookies_txt = get_cookies_txt_path()
    if cookies_txt:
        ydl_opts["cookiefile"] = cookies_txt

    items: list[dict[str, Any]] = []
    with YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(url, download=False)
        if not info:
            return []
        entries = info.get("entries") if isinstance(info, dict) else None
        if entries is None:
            entries = [info]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            items.append(_norm_from_ytdlp(entry, fallback_user=clean_user))
            if len(items) >= limit:
                break
    return items


def _scrape_with_gallery_dl(url: str, limit: int) -> list[dict[str, Any]]:
    cmd = [
        sys.executable,
        "-m",
        "gallery_dl",
        "--dump-json",
        "--range",
        f"1-{int(limit)}",
    ]
    proxy = get_proxy_url()
    if proxy:
        cmd.extend(["--proxy", proxy])
    cookies_txt = get_cookies_txt_path()
    if cookies_txt:
        cmd.extend(["--cookies", cookies_txt])
    cmd.append(url)

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=90,
            encoding="utf-8",
            errors="replace",
        )
    except Exception as e:
        logger.warning(f"[TikTok gallery-dl] Gagal menjalankan subprocess: {e}")
        return []

    if not proc.stdout:
        return []

    raw_objs: list[Any] = []
    try:
        parsed = json.loads(proc.stdout)
        if isinstance(parsed, list):
            raw_objs = parsed
    except json.JSONDecodeError:
        for line in proc.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                raw_objs.append(json.loads(line))
            except json.JSONDecodeError:
                continue

    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for obj in raw_objs:
        # gallery-dl --dump-json emits [2, url, metadata_dict] or [3, metadata_dict]
        meta = None
        if isinstance(obj, list) and len(obj) >= 2:
            for part in reversed(obj):
                if isinstance(part, dict):
                    meta = part
                    break
        elif isinstance(obj, dict):
            meta = obj
        if not meta or not (meta.get("id") or meta.get("desc") or meta.get("stats")):
            continue
        norm = _norm_from_tiktok_api(meta) if "stats" in meta or "desc" in meta else _norm_from_ytdlp(meta)
        vid = norm.get("id") or norm.get("webVideoUrl")
        if vid and vid in seen_ids:
            continue
        if vid:
            seen_ids.add(vid)
        items.append(norm)
        if len(items) >= limit:
            break
    return items


async def _scrape_playwright_tiktok(url: str, limit: int) -> list[dict[str, Any]]:
    from playwright.async_api import async_playwright

    items_by_id: dict[str, dict[str, Any]] = {}
    proxy = get_proxy_url()

    async with async_playwright() as p:
        launch_args: dict[str, Any] = {
            "headless": True,
            "args": [
                "--no-sandbox",
                "--disable-setuid-sandbox",
                "--disable-dev-shm-usage",
                "--disable-blink-features=AutomationControlled",
            ],
        }
        if proxy:
            launch_args["proxy"] = {"server": proxy}

        browser = await p.chromium.launch(**launch_args)
        try:
            context = await browser.new_context(
                user_agent=(
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/131.0.0.0 Safari/537.36"
                ),
                locale="id-ID",
                timezone_id="Asia/Jakarta",
                viewport={"width": 1280, "height": 900},
            )
            await context.add_init_script(
                "Object.defineProperty(navigator, 'webdriver', {get: () => undefined});"
            )
            page = await context.new_page()

            async def _on_response(resp):
                rurl = resp.url
                if not any(
                    ep in rurl
                    for ep in (
                        "/api/search/",
                        "/api/challenge/item_list",
                        "/api/post/item_list",
                    )
                ):
                    return
                if resp.status != 200:
                    return
                try:
                    payload = await resp.json()
                except Exception:
                    return
                candidates = []
                if isinstance(payload.get("itemList"), list):
                    candidates.extend(payload["itemList"])
                if isinstance(payload.get("item_list"), list):
                    candidates.extend(payload["item_list"])
                if isinstance(payload.get("data"), list):
                    for d in payload["data"]:
                        if isinstance(d, dict) and isinstance(d.get("item"), dict):
                            candidates.append(d["item"])
                for raw_it in candidates:
                    if not isinstance(raw_it, dict):
                        continue
                    norm = _norm_from_tiktok_api(raw_it)
                    key = norm.get("id") or norm.get("webVideoUrl")
                    if key and key not in items_by_id:
                        items_by_id[key] = norm

            page.on("response", _on_response)
            await page.goto(url, wait_until="domcontentloaded", timeout=35000)
            await page.wait_for_timeout(3500)

            max_scrolls = min(45, max(8, (limit // 8) + 4))
            stagnant = 0
            last_count = 0
            for _ in range(max_scrolls):
                if len(items_by_id) >= limit:
                    break
                await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                await page.wait_for_timeout(1800)
                if len(items_by_id) == last_count:
                    stagnant += 1
                    if stagnant >= 4:
                        break
                else:
                    stagnant = 0
                    last_count = len(items_by_id)

            # Fallback DOM link extraction jika API JSON diblokir/captcha
            if not items_by_id:
                dom_cards = await page.evaluate(
                    """() => {
                        const out = [];
                        const anchors = document.querySelectorAll('a[href*="/video/"]');
                        for (const a of anchors) {
                            const href = a.href || '';
                            const m = href.match(/\\/@([^/]+)\\/video\\/(\\d+)/);
                            if (!m) continue;
                            const card = a.closest('[data-e2e]') || a.parentElement;
                            const txt = (a.innerText || (card ? card.innerText : '') || '').trim();
                            out.push({user: m[1], id: m[2], url: href.split('?')[0], text: txt});
                        }
                        return out;
                    }"""
                )
                for c in dom_cards or []:
                    vid = str(c.get("id") or "")
                    if vid and vid not in items_by_id:
                        items_by_id[vid] = {
                            "id": vid,
                            "text": (c.get("text") or "").replace("\n", " "),
                            "diggCount": 0,
                            "commentCount": 0,
                            "shareCount": 0,
                            "playCount": 0,
                            "createTime": "",
                            "webVideoUrl": c.get("url") or "",
                            "authorMeta": {"name": c.get("user") or "", "id": ""},
                            "musicMeta": {"musicName": "", "musicAuthor": ""},
                        }
        finally:
            await browser.close()

    return list(items_by_id.values())[:limit]


def scrape_tiktok_free(scrape_type: str, keyword: str, limit: int) -> dict[str, Any]:
    """
    Scrape TikTok gratis tanpa batas 50 item.
    Return: {"success": bool, "items": list[dict], "source": str, "message": str}
    """
    kw = keyword.strip()
    try:
        if scrape_type == "profile":
            items = _scrape_profile_ytdlp(kw, limit)
            if items:
                return {"success": True, "items": items[:limit], "source": "yt-dlp", "message": ""}
            clean_user = kw.lstrip("@")
            items = run_coro_sync(_scrape_playwright_tiktok(f"https://www.tiktok.com/@{clean_user}", limit))
            if items:
                return {"success": True, "items": items[:limit], "source": "playwright", "message": ""}
            return {"success": False, "items": [], "source": "yt-dlp", "message": f"Tidak ada video ditemukan untuk @{clean_user}."}

        if scrape_type == "hashtag":
            clean_tag = kw.lstrip("#")
            tag_url = f"https://www.tiktok.com/tag/{quote_plus(clean_tag)}"
            items = _scrape_with_gallery_dl(tag_url, limit)
            if items:
                return {"success": True, "items": items[:limit], "source": "gallery-dl", "message": ""}
            items = run_coro_sync(_scrape_playwright_tiktok(tag_url, limit))
            if items:
                return {"success": True, "items": items[:limit], "source": "playwright", "message": ""}
            sx = search_searxng(f"#{clean_tag}", site_filter="tiktok.com", limit=limit)
            if sx.get("success") and sx.get("results"):
                sx_items = [
                    {
                        "id": "",
                        "text": r["content"] or r["title"],
                        "diggCount": 0,
                        "commentCount": 0,
                        "shareCount": 0,
                        "playCount": 0,
                        "createTime": r.get("publishedDate") or "",
                        "webVideoUrl": r["url"],
                        "authorMeta": {"name": "tiktok", "id": ""},
                        "musicMeta": {"musicName": "", "musicAuthor": ""},
                    }
                    for r in sx["results"]
                ]
                return {"success": True, "items": sx_items[:limit], "source": "searxng", "message": ""}
            return {"success": False, "items": [], "source": "playwright", "message": f"Tidak ada data hashtag #{clean_tag}."}

        if scrape_type == "trending":
            search_url = f"https://www.tiktok.com/search/video?q={quote_plus(kw)}"
            items = run_coro_sync(_scrape_playwright_tiktok(search_url, limit))
            if items:
                return {"success": True, "items": items[:limit], "source": "playwright", "message": ""}
            sx = search_searxng(kw, site_filter="tiktok.com", limit=limit)
            if sx.get("success") and sx.get("results"):
                sx_items = [
                    {
                        "id": "",
                        "text": r["content"] or r["title"],
                        "diggCount": 0,
                        "commentCount": 0,
                        "shareCount": 0,
                        "playCount": 0,
                        "createTime": r.get("publishedDate") or "",
                        "webVideoUrl": r["url"],
                        "authorMeta": {"name": "tiktok", "id": ""},
                        "musicMeta": {"musicName": "", "musicAuthor": ""},
                    }
                    for r in sx["results"]
                ]
                return {"success": True, "items": sx_items[:limit], "source": "searxng", "message": ""}
            return {"success": False, "items": [], "source": "playwright", "message": f"Pencarian TikTok '{kw}' tidak mengembalikan data (kemungkinan verifikasi/captcha TikTok)."}

        return {"success": False, "items": [], "source": "free", "message": f"Jenis scrape tidak dikenal: {scrape_type}"}
    except Exception as e:
        logger.warning(f"[TikTok Free] Error ({scrape_type} - {kw}): {e}")
        return {"success": False, "items": [], "source": "free", "message": str(e)}
