# -*- coding: utf-8 -*-
"""Scraper Twitter/X gratis (twscrape + twikit) tanpa batas 50 data."""

import logging
import os
from pathlib import Path
from typing import Any

from free_scrapers.common import DATA_DIR, get_proxy_url, get_twitter_cookies_path, run_coro_sync
from free_scrapers.discovery_free import search_searxng

logger = logging.getLogger("unified")


def _parse_twscrape_accounts_env(raw: str) -> list[dict[str, str]]:
    """
    Format per entri (pisah ';' atau baris baru):
      username:password:email:email_password[:cookies]
    """
    out = []
    for chunk in raw.replace("\n", ";").split(";"):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.split(":")
        if len(parts) < 4:
            continue
        out.append(
            {
                "username": parts[0].strip(),
                "password": parts[1].strip(),
                "email": parts[2].strip(),
                "email_password": parts[3].strip(),
                "cookies": parts[4].strip() if len(parts) > 4 else "",
            }
        )
    return out


def _twscrape_tweet_to_item(t: Any) -> dict[str, Any]:
    uname = getattr(getattr(t, "user", None), "username", "") or "unknown"
    tid = str(getattr(t, "id", "") or "")
    url = getattr(t, "url", "") or (f"https://x.com/{uname}/status/{tid}" if tid else "")
    dt = getattr(t, "date", None)
    return {
        "id": tid,
        "text": getattr(t, "rawContent", "") or "",
        "createdAt": dt.isoformat() if dt else "",
        "likeCount": int(getattr(t, "likeCount", 0) or 0),
        "retweetCount": int(getattr(t, "retweetCount", 0) or 0),
        "replyCount": int(getattr(t, "replyCount", 0) or 0),
        "quoteCount": int(getattr(t, "quoteCount", 0) or 0),
        "bookmarkCount": int(getattr(t, "bookmarkCount", 0) or 0),
        "viewCount": int(getattr(t, "viewCount", 0) or 0),
        "author": {"userName": uname},
        "permanentUrl": url,
    }


def _twikit_tweet_to_item(t: Any) -> dict[str, Any]:
    user = getattr(t, "user", None)
    uname = getattr(user, "screen_name", "") or "unknown"
    tid = str(getattr(t, "id", "") or "")
    return {
        "id": tid,
        "text": getattr(t, "full_text", None) or getattr(t, "text", "") or "",
        "createdAt": str(getattr(t, "created_at", "") or ""),
        "likeCount": int(getattr(t, "favorite_count", 0) or 0),
        "retweetCount": int(getattr(t, "retweet_count", 0) or 0),
        "replyCount": int(getattr(t, "reply_count", 0) or 0),
        "quoteCount": int(getattr(t, "quote_count", 0) or 0),
        "bookmarkCount": int(getattr(t, "bookmark_count", 0) or 0),
        "viewCount": int(getattr(t, "view_count", 0) or 0),
        "author": {"userName": uname},
        "permanentUrl": f"https://x.com/{uname}/status/{tid}" if tid else "",
    }


async def _search_via_twscrape(query: str, limit: int, search_type: str) -> tuple[bool, list[dict[str, Any]], str]:
    from twscrape import API, gather

    db_path = (os.getenv("TWSCRAPE_DB", "") or "").strip() or str(DATA_DIR / "twscrape_accounts.db")
    raw_accounts = (os.getenv("TWSCRAPE_ACCOUNTS", "") or "").strip()
    proxy = get_proxy_url() or None

    if not Path(db_path).exists() and not raw_accounts:
        return False, [], "NO_ACCOUNTS"

    api = API(db_path, proxy=proxy)
    if raw_accounts:
        existing = {acc.username for acc in await api.pool.accounts_info()}
        for acc in _parse_twscrape_accounts_env(raw_accounts):
            if acc["username"] not in existing:
                await api.pool.add_account(
                    acc["username"],
                    acc["password"],
                    acc["email"],
                    acc["email_password"],
                    cookies=acc["cookies"] or None,
                    proxy=proxy,
                )
        await api.pool.login_all()

    accounts = await api.pool.accounts_info()
    if not accounts:
        return False, [], "NO_ACCOUNTS"

    product = "Top" if str(search_type).lower() == "top" else "Latest"
    tweets = await gather(api.search(query, limit=int(limit), kv={"product": product}))
    items = [_twscrape_tweet_to_item(t) for t in tweets if getattr(t, "rawContent", None)]
    return bool(items), items[:limit], "" if items else "Tidak ada hasil dari twscrape."


async def _search_via_twikit(query: str, limit: int, search_type: str) -> tuple[bool, list[dict[str, Any]], str]:
    from twikit import Client

    cookies_file = get_twitter_cookies_path()
    tw_user = (os.getenv("TWITTER_USERNAME", "") or "").strip()
    tw_email = (os.getenv("TWITTER_EMAIL", "") or "").strip()
    tw_pass = (os.getenv("TWITTER_PASSWORD", "") or "").strip()
    proxy = get_proxy_url() or None

    has_cookies = Path(cookies_file).exists()
    has_creds = bool(tw_user and tw_pass)
    if not has_cookies and not has_creds:
        return False, [], "NO_ACCOUNTS"

    client = Client("id-ID", proxy=proxy)
    if has_cookies:
        client.load_cookies(cookies_file)
    else:
        await client.login(
            auth_info_1=tw_user,
            auth_info_2=tw_email or tw_user,
            password=tw_pass,
        )
        Path(cookies_file).parent.mkdir(parents=True, exist_ok=True)
        client.save_cookies(cookies_file)

    product = "Top" if str(search_type).lower() == "top" else "Latest"
    items: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    batch = await client.search_tweet(query, product)
    while batch and len(items) < limit:
        for t in batch:
            it = _twikit_tweet_to_item(t)
            tid = it.get("id") or it.get("text", "")[:80]
            if tid in seen_ids or not it.get("text"):
                continue
            seen_ids.add(tid)
            items.append(it)
            if len(items) >= limit:
                break
        if len(items) >= limit:
            break
        try:
            batch = await batch.next()
        except Exception:
            break

    return bool(items), items[:limit], "" if items else "Tidak ada hasil dari twikit."


def scrape_twitter_free(
    query_strategies: list[str],
    limit: int,
    search_type: str = "Latest",
) -> dict[str, Any]:
    """
    Scrape Twitter/X gratis (twscrape -> twikit) mengikuti daftar query_strategies.
    Return: {"success": bool, "items": list[dict], "source": str, "needs_auth": bool, "strategy": int, "query": str, "message": str}
    """
    async def _run():
        saw_no_accounts = True
        last_err = ""
        for idx, q in enumerate(query_strategies, 1):
            for engine_name, fn in (("twscrape", _search_via_twscrape), ("twikit", _search_via_twikit)):
                try:
                    ok, items, msg = await fn(q, limit, search_type)
                    if msg != "NO_ACCOUNTS":
                        saw_no_accounts = False
                    if ok and items:
                        return {
                            "success": True,
                            "items": items,
                            "source": engine_name,
                            "needs_auth": False,
                            "strategy": idx,
                            "query": q,
                            "message": "",
                        }
                    if msg and msg != "NO_ACCOUNTS":
                        last_err = msg
                except Exception as e:
                    saw_no_accounts = False
                    last_err = str(e)
                    logger.warning(f"[Twitter Free - {engine_name}] Error strategi {idx}: {e}")

        if saw_no_accounts:
            # Fallback terakhir bebas akun via SearXNG jika container aktif
            base_q = query_strategies[-1] if query_strategies else ""
            sx = search_searxng(base_q, site_filter="x.com", limit=limit)
            if sx.get("success") and sx.get("results"):
                sx_items = [
                    {
                        "id": "",
                        "text": r["content"] or r["title"],
                        "createdAt": r.get("publishedDate") or "",
                        "likeCount": 0,
                        "retweetCount": 0,
                        "replyCount": 0,
                        "quoteCount": 0,
                        "bookmarkCount": 0,
                        "viewCount": 0,
                        "author": {"userName": "x_web"},
                        "permanentUrl": r["url"],
                    }
                    for r in sx["results"]
                ]
                return {
                    "success": True,
                    "items": sx_items[:limit],
                    "source": "searxng",
                    "needs_auth": False,
                    "strategy": len(query_strategies),
                    "query": base_q,
                    "message": "",
                }
            return {
                "success": False,
                "items": [],
                "source": "free",
                "needs_auth": True,
                "strategy": 0,
                "query": base_q,
                "message": "Belum ada akun/cookies X (TWSCRAPE_ACCOUNTS atau TWITTER_COOKIES_FILE) untuk engine gratis.",
            }
        return {
            "success": False,
            "items": [],
            "source": "free",
            "needs_auth": False,
            "strategy": 0,
            "query": query_strategies[-1] if query_strategies else "",
            "message": last_err or "Tidak ada tweet ditemukan dari engine gratis.",
        }

    return run_coro_sync(_run())
