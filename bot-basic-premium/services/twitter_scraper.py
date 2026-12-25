# -*- coding: utf-8 -*-
import logging
import os
import random
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
import pytz
from apify_client import ApifyClient

_bp_dir = Path(__file__).resolve().parent.parent
_root_dir = _bp_dir.parent
for _p in (str(_root_dir), str(_bp_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import config  # noqa: E402
from free_scrapers.common import get_scraper_mode, should_prefer_free  # noqa: E402
from free_scrapers.data_formatter import clean_and_structure_df, export_clean_csv  # noqa: E402
from free_scrapers.twitter_free import scrape_twitter_free  # noqa: E402

logger = logging.getLogger("unified")
WIB = pytz.timezone(config.TZ)


def now_wib() -> datetime:
    return datetime.now(WIB)


def now_wib_str() -> str:
    return now_wib().strftime("%Y-%m-%d %H:%M:%S WIB")


def build_date_range(years_back=0):
    if years_back <= 0:
        return None, None, "Semua waktu"
    years_back = min(int(years_back), config.MAX_YEARS_BACK if hasattr(config, "MAX_YEARS_BACK") else 5)
    until_date = now_wib()
    since_date = until_date - timedelta(days=years_back * 365)
    since_str = since_date.strftime("%Y-%m-%d")
    until_str = until_date.strftime("%Y-%m-%d")
    return since_str, until_str, f"{years_back} tahun terakhir (sejak {since_str})"


def _build_twitter_url(item: dict) -> str:
    for field in ["permanentUrl", "twitterUrl", "tweet_url"]:
        v = str(item.get(field, "") or "")
        if v.startswith("http") and ("x.com" in v or "twitter.com" in v) and "/status/" in v:
            return v.split("?")[0]
    tweet_id = str(
        item.get("tweet_id", "")
        or item.get("id", "")
        or item.get("id_str", "")
        or item.get("tweetId", "")
    ).strip()
    author = item.get("author") or {}
    user_info = item.get("user_info") or {}
    username = (
        author.get("userName")
        or author.get("name")
        or item.get("screen_name")
        or item.get("userName")
        or user_info.get("screen_name")
        or item.get("user", {}).get("screen_name", "")
        or ""
    ).strip().lstrip("@")
    if tweet_id and username:
        return f"https://x.com/{username}/status/{tweet_id}"
    v = str(item.get("url", "") or "")
    return v.split("?")[0] if v.startswith("http") else v


def parse_twitter_data(items, keyword=""):
    parsed = []
    seen_texts = set()
    for item in items:
        likes = int(
            item.get("likeCount", 0)
            or item.get("favorites", 0)
            or item.get("favorite_count", 0)
            or item.get("likes", 0)
            or 0
        )
        retweets = int(
            item.get("retweetCount", 0)
            or item.get("retweets", 0)
            or item.get("retweet_count", 0)
            or 0
        )
        replies = int(item.get("replyCount", 0) or item.get("reply_count", 0) or 0)
        quotes = int(item.get("quoteCount", 0) or item.get("quote_count", 0) or 0)
        bookmarks = int(item.get("bookmarkCount", 0) or item.get("bookmark_count", 0) or 0)
        views = int(item.get("viewCount", 0) or item.get("views", 0) or 0)

        author = item.get("author") or {}
        username = (
            author.get("userName")
            or author.get("name")
            or item.get("screen_name")
            or item.get("userName")
            or item.get("user", {}).get("screen_name", "")
            or "unknown"
        )
        content = (
            item.get("text")
            or item.get("full_text")
            or item.get("twitterText")
            or item.get("tweet")
            or ""
        )
        created = (
            item.get("createdAt")
            or item.get("created_at")
            or item.get("timestamp")
            or item.get("date")
            or ""
        )

        url = _build_twitter_url(item)

        content_key = str(content).strip()[:100]
        if content_key and content_key in seen_texts:
            continue
        if content_key:
            seen_texts.add(content_key)

        try:
            date_val = pd.to_datetime(created, errors="coerce")
            date_val = date_val.date() if date_val is not None and str(date_val) != "NaT" else None
        except Exception:
            date_val = None

        parsed.append(
            {
                "date": date_val,
                "username": str(username),
                "content": str(content),
                "likes": likes,
                "retweets": retweets,
                "replies": replies,
                "quotes": quotes,
                "bookmarks": bookmarks,
                "views": views,
                "url": url,
                "keyword_source": keyword,
            }
        )
    return pd.DataFrame(parsed) if parsed else pd.DataFrame()


def _clean_df_twitter(df):
    if df.empty:
        return df
    df = df.copy()
    if "content" in df.columns:
        df["content"] = df["content"].astype(str).str.replace("\r", "").str.replace("\n", " ").str.replace("\t", " ")
    if "date" in df.columns:
        df["date"] = df["date"].astype(str)
    return df


def _build_twitter_actor_input(search_query, limit, since_str=None, until_str=None, search_type="Latest"):
    actor_input = {
        "query": search_query,
        "search_type": search_type,
        "country": "Indonesia",
        "max_posts": max(limit, 10),
    }
    if since_str:
        actor_input["since"] = since_str
    if until_str:
        actor_input["until"] = until_str
    return actor_input


def _apify_twitter_single_kw(query_strategies, limit, since_str, until_str, search_type, max_retry=1):
    if not config.APIFY_TOKEN_X:
        return {
            "success": False,
            "items": [],
            "source": "apify",
            "message": "Token Apify Twitter belum diset.",
            "query": query_strategies[-1],
            "strategy": 0,
        }

    last_error = ""
    for strategy_idx, search_query in enumerate(query_strategies, 1):
        actor_input = _build_twitter_actor_input(search_query, limit, since_str, until_str, search_type)
        for attempt in range(1, max_retry + 1):
            try:
                print(f"   [Apify Strategi {strategy_idx}/3] Attempt {attempt}/{max_retry} — {search_query[:70]}...")
                client = ApifyClient(config.APIFY_TOKEN_X)
                run = client.actor(config.ACTOR_ID_TWITTER).call(run_input=actor_input)
                items = list(client.dataset(run["defaultDatasetId"]).iterate_items())

                if not items:
                    break
                if isinstance(items[0], dict) and "error" in items[0] and not items[0].get("text"):
                    break

                valid_items = [it for it in items if it.get("text") or it.get("full_text") or it.get("twitterText")]
                if not valid_items:
                    break

                return {
                    "success": True,
                    "items": valid_items,
                    "source": "apify",
                    "message": f"Dapat {len(valid_items)} dari {limit} yang diminta",
                    "query": search_query,
                    "strategy": strategy_idx,
                }
            except Exception as e:
                last_error = str(e)
                if "token" in last_error.lower() or "unauthorized" in last_error.lower() or "forbidden" in last_error.lower():
                    break
                if attempt < max_retry:
                    time.sleep(random.uniform(3, 6) * attempt)

    return {
        "success": False,
        "items": [],
        "source": "apify",
        "message": last_error or "Apify Twitter gagal atau kuota habis.",
        "query": query_strategies[-1],
        "strategy": 0,
    }


def _scrape_twitter_single_kw(keyword, limit, since_str=None, until_str=None, max_retry=1):
    _search_type = getattr(config, "SEARCH_TYPE", "Latest")
    if not isinstance(_search_type, str) or _search_type.lower() not in ["top", "latest", "media", "people", "lists"]:
        _search_type = "Latest"
    else:
        _search_type = _search_type.capitalize()

    date_suffix = ""
    if since_str:
        date_suffix += f" since:{since_str}"
    if until_str:
        date_suffix += f" until:{until_str}"

    query_strategies = [
        f"{keyword} lang:id{date_suffix}",
        f"{keyword} (indonesia OR indo OR wib){date_suffix}",
        f"{keyword}{date_suffix}",
    ]

    mode = get_scraper_mode()
    has_token = bool(config.APIFY_TOKEN_X)
    prefer_free = should_prefer_free(limit, has_token, mode)

    if prefer_free:
        fr_res = scrape_twitter_free(query_strategies, limit, search_type=_search_type)
        if fr_res.get("success") and fr_res.get("items"):
            return fr_res
        if mode != "free" and has_token:
            logger.info(f"[Twitter Hybrid] Free engine skip/gagal ({fr_res.get('message')}), fallback ke Apify...")
            ap_res = _apify_twitter_single_kw(query_strategies, limit, since_str, until_str, _search_type, max_retry=max_retry)
            if ap_res.get("success"):
                return ap_res
            return {
                "success": False,
                "items": [],
                "message": f"Free: {fr_res.get('message')} | Apify: {ap_res.get('message')}",
                "query": query_strategies[-1],
                "strategy": 0,
            }
        return fr_res

    ap_res = _apify_twitter_single_kw(query_strategies, limit, since_str, until_str, _search_type, max_retry=max_retry)
    if ap_res.get("success") and ap_res.get("items"):
        return ap_res
    if mode != "apify":
        logger.info(f"[Twitter Hybrid] Apify gagal ({ap_res.get('message')}), fallback ke Free engine...")
        fr_res = scrape_twitter_free(query_strategies, limit, search_type=_search_type)
        if fr_res.get("success") and fr_res.get("items"):
            return fr_res
        return {
            "success": False,
            "items": [],
            "message": f"Apify: {ap_res.get('message')} | Free: {fr_res.get('message')}",
            "query": query_strategies[-1],
            "strategy": 0,
        }
    return ap_res


def scrape_twitter(keyword, limit, years_back=0, uid=""):
    since_str, until_str, date_label = build_date_range(years_back)
    result = _scrape_twitter_single_kw(keyword, int(limit), since_str, until_str)
    if not result["success"]:
        return {"success": False, "message": result["message"]}
    items = result["items"][: int(limit)]
    df = clean_and_structure_df(_clean_df_twitter(parse_twitter_data(items, keyword=keyword)), "twitter")
    if df.empty:
        return {"success": False, "message": "Data berhasil diambil tapi gagal diparsing."}
    ts = now_wib().strftime("%Y%m%d_%H%M%S")
    safe_kw = re.sub(r"[^a-zA-Z0-9_]", "_", keyword)
    year_tag = f"_{years_back}y" if years_back > 0 else ""
    path = os.path.join(config.OUTPUT_DIR, f"result_{safe_kw}{year_tag}_{ts}_{uid}.csv")
    export_clean_csv(df, path)
    strat = result.get("strategy", 1)
    strat_label = ["", "lang:id", "kata indo", "tanpa filter"][strat] if strat <= 3 else ""
    return {
        "success": True,
        "csv_path": path,
        "count": len(df),
        "keyword": keyword,
        "date_label": date_label,
        "since_str": since_str,
        "strategy_used": strat_label,
        "source": result.get("source", "hybrid"),
        "requested": limit,
        "note": f"Dapat {len(df)} dari {limit} yang diminta" if len(df) < limit else "",
        "df": df,
    }


def scrape_twitter_multi(keywords, total_limit, years_back=0, uid=""):
    keywords = keywords[:3]
    n = len(keywords)
    since_str, until_str, date_label = build_date_range(years_back)
    limits = [total_limit // n + (1 if i < total_limit % n else 0) for i in range(n)]
    all_dfs = []
    for kw, lim in zip(keywords, limits):
        result = _scrape_twitter_single_kw(kw, lim, since_str, until_str)
        if not result["success"]:
            return {"success": False, "message": f"Keyword '{kw}': {result['message']}"}
        df_kw = parse_twitter_data(result["items"][:lim], keyword=kw)
        if df_kw.empty:
            return {"success": False, "message": f"Keyword '{kw}': data kosong setelah parsing."}
        all_dfs.append(df_kw)
    final_df = clean_and_structure_df(_clean_df_twitter(pd.concat(all_dfs, ignore_index=True)), "twitter")
    ts = now_wib().strftime("%Y%m%d_%H%M%S")
    safe_kws = "_".join(re.sub(r"[^a-zA-Z0-9]", "", kw)[:8] for kw in keywords)
    year_tag = f"_{years_back}y" if years_back > 0 else ""
    path = os.path.join(config.OUTPUT_DIR, f"result_{safe_kws}{year_tag}_{ts}_{uid}.csv")
    export_clean_csv(final_df, path)
    return {
        "success": True,
        "csv_path": path,
        "count": len(final_df),
        "keywords": keywords,
        "date_label": date_label,
        "since_str": since_str,
        "df": final_df,
    }
