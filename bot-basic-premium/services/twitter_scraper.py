# -*- coding: utf-8 -*-
import os
import re
import time
import csv
import logging
import random
import pandas as pd
import pytz
from datetime import datetime, timedelta
from apify_client import ApifyClient
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config

logger = logging.getLogger("unified")
WIB = pytz.timezone(config.TZ)

def now_wib() -> datetime:
    return datetime.now(WIB)

def now_wib_str() -> str:
    return now_wib().strftime("%Y-%m-%d %H:%M:%S WIB")

def build_date_range(years_back=0):
    if years_back <= 0: return None, None, "Semua waktu"
    years_back  = min(int(years_back), config.MAX_YEARS_BACK if hasattr(config, "MAX_YEARS_BACK") else 5)
    until_date  = now_wib()
    since_date  = until_date - timedelta(days=years_back * 365)
    since_str   = since_date.strftime("%Y-%m-%d")
    until_str   = until_date.strftime("%Y-%m-%d")
    return since_str, until_str, f"{years_back} tahun terakhir (sejak {since_str})"

def _build_twitter_url(item: dict) -> str:
    for field in ["permanentUrl", "twitterUrl", "tweet_url"]:
        v = str(item.get(field, "") or "")
        if v.startswith("http") and ("x.com" in v or "twitter.com" in v) and "/status/" in v:
            return v.split("?")[0]
    tweet_id = str(item.get("id","") or item.get("id_str","") or item.get("tweetId","")).strip()
    author   = item.get("author") or {}
    username = (author.get("userName") or author.get("name") or
                item.get("screen_name") or item.get("userName") or "").strip()
    if tweet_id and username:
        return f"https://x.com/{username}/status/{tweet_id}"
    v = str(item.get("url","") or "")
    return v.split("?")[0] if v.startswith("http") else v

def parse_twitter_data(items, keyword=""):
    parsed = []
    seen_texts = set()
    for item in items:
        likes     = int(item.get("likeCount",     0) or item.get("favorites",      0) or
                        item.get("favorite_count", 0) or item.get("likes",          0) or 0)
        retweets  = int(item.get("retweetCount",  0) or item.get("retweets",        0) or
                        item.get("retweet_count",  0) or 0)
        replies   = int(item.get("replyCount",    0) or item.get("reply_count",     0) or 0)
        quotes    = int(item.get("quoteCount",    0) or item.get("quote_count",     0) or 0)
        bookmarks = int(item.get("bookmarkCount", 0) or item.get("bookmark_count",  0) or 0)
        views     = int(item.get("viewCount",     0) or item.get("views",           0) or 0)

        author   = item.get("author") or {}
        username = (author.get("userName") or author.get("name") or
                    item.get("screen_name") or item.get("userName") or
                    item.get("user", {}).get("screen_name", "") or "unknown")
        content  = (item.get("text") or item.get("full_text") or
                    item.get("twitterText") or item.get("tweet") or "")
        created  = (item.get("createdAt") or item.get("created_at") or
                    item.get("timestamp") or item.get("date") or "")
        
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

        parsed.append({
            "date":           date_val,
            "username":       str(username),
            "content":        str(content),
            "likes":          likes,
            "retweets":       retweets,
            "replies":        replies,
            "quotes":         quotes,
            "bookmarks":      bookmarks,
            "views":          views,
            "url":            url,
            "keyword_source": keyword,
        })
    return pd.DataFrame(parsed) if parsed else pd.DataFrame()

def _clean_df_twitter(df):
    if df.empty: return df
    df = df.copy()
    if "content" in df.columns:
        df["content"] = df["content"].astype(str).str.replace("\r","").str.replace("\n"," ").str.replace("\t"," ")
    if "date" in df.columns:
        df["date"] = df["date"].astype(str)
    return df

def _build_twitter_actor_input(search_query, limit, since_str=None, until_str=None, search_type="Latest"):
    actor_input = {
        "query":       search_query,
        "search_type": search_type,
        "country":     "Indonesia",
        "max_posts":   max(limit, 10),
    }
    if since_str: actor_input["since"] = since_str
    if until_str: actor_input["until"] = until_str
    return actor_input

def _scrape_twitter_single_kw(keyword, limit, since_str=None, until_str=None, max_retry=1):
    _search_type = getattr(config, "SEARCH_TYPE", "Latest")
    if not isinstance(_search_type, str):
        _search_type = "Latest"
    elif _search_type.lower() not in ["top", "latest", "media", "people", "lists"]:
        _search_type = "Latest"
    else:
        _search_type = _search_type.capitalize()

    date_suffix = ""
    if since_str: date_suffix += f" since:{since_str}"
    if until_str: date_suffix += f" until:{until_str}"

    query_strategies = [
        f"{keyword} lang:id{date_suffix}",
        f"{keyword} (indonesia OR indo OR wib){date_suffix}",
        f"{keyword}{date_suffix}",
    ]

    last_error = ""
    for strategy_idx, search_query in enumerate(query_strategies, 1):
        actor_input = _build_twitter_actor_input(search_query, limit, since_str, until_str, _search_type)
        for attempt in range(1, max_retry + 1):
            try:
                print(f"   [Strategi {strategy_idx}/3] Attempt {attempt}/{max_retry} — {search_query[:70]}...")
                client = ApifyClient(config.APIFY_TOKEN_X)
                run    = client.actor(config.ACTOR_ID_TWITTER).call(run_input=actor_input)
                items  = list(client.dataset(run["defaultDatasetId"]).iterate_items())

                if not items:
                    print(f"   ⚠️  Strategi {strategy_idx}: Tidak ada hasil, coba strategi berikutnya...")
                    break

                if isinstance(items[0], dict):
                    if "error" in items[0] and not items[0].get("text"):
                        err_msg = items[0].get("errorDescription", items[0].get("error", "Unknown"))
                        print(f"   ❌ Apify error strategi {strategy_idx}: {err_msg}")
                        break

                valid_items = [it for it in items if it.get("text") or it.get("full_text") or it.get("twitterText")]
                if not valid_items:
                    print(f"   ⚠️  Strategi {strategy_idx}: Items ada tapi field teks kosong, coba strategi berikutnya...")
                    break

                print(f"   ✅ Strategi {strategy_idx} berhasil: {len(valid_items)} tweet valid dari {len(items)} items (diminta: {limit})")
                return {"success": True, "items": valid_items, "message": f"Dapat {len(valid_items)} dari {limit} yang diminta", "query": search_query, "strategy": strategy_idx}

            except Exception as e:
                last_error = str(e)
                print(f"   ❌ Exception attempt {attempt}: {last_error[:100]}")
                if "token" in last_error.lower() or "unauthorized" in last_error.lower() or "forbidden" in last_error.lower():
                    print("   ⛔ Token Apify X tidak valid/habis. Hentikan retry.")
                    break
                if attempt < max_retry:
                    wait_sec = random.uniform(3, 6) * attempt
                    print(f"   ⏳ Tunggu {wait_sec:.1f}s sebelum retry...")
                    time.sleep(wait_sec)

    return {
        "success": False,
        "items":   [],
        "message": ("Token Apify Twitter tidak valid/habis kuota — hubungi admin." if last_error and ("token" in last_error.lower() or "unauthorized" in last_error.lower()) else f"Semua strategi gagal. Kemungkinan: kuota Apify habis atau actor sedang down. Error: {last_error}"),
        "query":   query_strategies[-1],
        "strategy": 0
    }

def scrape_twitter(keyword, limit, years_back=0, uid=""):
    since_str, until_str, date_label = build_date_range(years_back)
    result = _scrape_twitter_single_kw(keyword, limit, since_str, until_str)
    if not result["success"]: return {"success": False, "message": result["message"]}
    items   = result["items"][:limit]
    df      = _clean_df_twitter(parse_twitter_data(items, keyword=keyword))
    if df.empty: return {"success": False, "message": "Data berhasil diambil tapi gagal diparsing."}
    ts      = now_wib().strftime("%Y%m%d_%H%M%S")
    safe_kw = re.sub(r"[^a-zA-Z0-9_]", "_", keyword)
    year_tag = f"_{years_back}y" if years_back > 0 else ""
    path    = os.path.join(config.OUTPUT_DIR, f"result_{safe_kw}{year_tag}_{ts}_{uid}.csv")
    df.to_csv(path, index=False, sep=";", encoding="utf-8-sig", quoting=csv.QUOTE_ALL, escapechar="\\")
    strat   = result.get("strategy", 1)
    strat_label = ["", "lang:id", "kata indo", "tanpa filter"][strat] if strat <= 3 else ""
    return {
        "success": True, "csv_path": path, "count": len(df),
        "keyword": keyword, "date_label": date_label, "since_str": since_str,
        "strategy_used": strat_label,
        "requested": limit,
        "note": f"Dapat {len(df)} dari {limit} yang diminta" if len(df) < limit else "",
        "df": df
    }

def scrape_twitter_multi(keywords, total_limit, years_back=0, uid=""):
    keywords  = keywords[:3]; n = len(keywords)
    since_str, until_str, date_label = build_date_range(years_back)
    limits    = [total_limit // n + (1 if i < total_limit % n else 0) for i in range(n)]
    all_dfs   = []
    for kw, lim in zip(keywords, limits):
        result = _scrape_twitter_single_kw(kw, lim, since_str, until_str)
        if not result["success"]:
            return {"success": False, "message": f"Keyword '{kw}': {result['message']}"}
        df_kw = parse_twitter_data(result["items"][:lim], keyword=kw)
        if df_kw.empty:
            return {"success": False, "message": f"Keyword '{kw}': data kosong setelah parsing."}
        all_dfs.append(df_kw)
    final_df  = _clean_df_twitter(pd.concat(all_dfs, ignore_index=True))
    final_df  = final_df.drop_duplicates(subset=["content"], keep="first")
    ts        = now_wib().strftime("%Y%m%d_%H%M%S")
    safe_kws  = "_".join(re.sub(r"[^a-zA-Z0-9]", "", kw)[:8] for kw in keywords)
    year_tag  = f"_{years_back}y" if years_back > 0 else ""
    path      = os.path.join(config.OUTPUT_DIR, f"result_{safe_kws}{year_tag}_{ts}_{uid}.csv")
    final_df.to_csv(path, index=False, sep=";", encoding="utf-8-sig", quoting=csv.QUOTE_ALL, escapechar="\\")
    return {"success": True, "csv_path": path, "count": len(final_df), "keywords": keywords, "date_label": date_label, "since_str": since_str, "df": final_df}
