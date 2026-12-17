# -*- coding: utf-8 -*-
import os
import time
import csv
import logging
import random
import pandas as pd
import pytz
from datetime import datetime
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

def _extract_author(row):
    am = row.get("authorMeta", {})
    return am.get("name", am.get("id", "")) if isinstance(am, dict) else str(am)

def _extract_music(row):
    mm = row.get("musicMeta", {})
    return mm.get("musicName", mm.get("musicAuthor", "")) if isinstance(mm, dict) else str(mm)

def _build_tiktok_video_url(item: dict) -> str:
    web = str(item.get("webVideoUrl", "") or "")
    if web and "tiktok.com" in web and "/video/" in web:
        return web.split("?")[0]
    vid  = str(item.get("id", "") or "").strip()
    auth = item.get("authorMeta", {})
    user = (auth.get("name","") or auth.get("id","")) if isinstance(auth,dict) else str(auth)
    if vid and user:
        return f"https://www.tiktok.com/@{user.lstrip('@')}/video/{vid}"
    return web or ""

def _process_tiktok_data(raw_items, scrape_type, keyword):
    if not raw_items: return None
    df = pd.DataFrame(raw_items)
    rename_map = {
        "text": "content", "diggCount": "like_count", "commentCount": "comment_count",
        "shareCount": "share_count", "playCount": "play_count", "createTime": "date",
    }
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})
    if "authorMeta" in df.columns: df["username"] = df.apply(_extract_author, axis=1)
    df["video_url"] = df.apply(lambda r: _build_tiktok_video_url(r.to_dict()), axis=1)
    if "musicMeta"  in df.columns: df["music_name"] = df.apply(_extract_music,  axis=1)
    if "date" in df.columns:
        if pd.api.types.is_numeric_dtype(df["date"]):
            df["date"] = pd.to_datetime(df["date"], unit="s", errors="coerce").dt.date
        else:
            df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.date
    eng_cols = [c for c in ["like_count", "comment_count", "share_count"] if c in df.columns]
    if eng_cols: df["engagement"] = df[eng_cols].fillna(0).astype(int).sum(axis=1)
    if "content" in df.columns:
        df["content"] = df["content"].astype(str).str.replace("\r","").str.replace("\n"," ").str.replace("\t"," ")
    for col in df.columns:
        if df[col].apply(lambda x: isinstance(x, (dict, list))).any():
            df[col] = df[col].astype(str)
    df["_scrape_type"] = scrape_type; df["_keyword"] = keyword; df["_scraped_at_wib"] = now_wib_str()
    return df

def scrape_tiktok(scrape_type, keyword, limit, uid=""):
    if scrape_type == "trending":
        actor_input = {"searchQueries": [keyword], "resultsPerPage": limit, "maxResults": limit, "shouldDownloadVideos": False, "shouldDownloadCovers": False}
    elif scrape_type == "hashtag":
        clean_tag = keyword.lstrip("#")
        actor_input = {"hashtags": [clean_tag], "resultsPerPage": limit, "maxResults": limit, "shouldDownloadVideos": False, "shouldDownloadCovers": False}
    elif scrape_type == "profile":
        clean_user = keyword.lstrip("@")
        actor_input = {"profiles": [clean_user], "resultsPerPage": limit, "maxResults": limit, "shouldDownloadVideos": False, "shouldDownloadCovers": False}
    else:
        return {"success": False, "message": f"Jenis scrape tidak dikenal: {scrape_type}"}

    max_retry = 2
    last_error = ""
    for attempt in range(1, max_retry + 1):
        try:
            print(f"   [TikTok] Attempt {attempt}/{max_retry} — {scrape_type}: {keyword[:50]}")
            client    = ApifyClient(config.APIFY_TOKEN_TT)
            run       = client.actor(config.ACTOR_ID_TIKTOK).call(run_input=actor_input)
            raw_items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
            if not raw_items:
                last_error = "Tidak ada data dari Apify (hasil kosong)."
                print(f"   ⚠️  Attempt {attempt}: kosong, coba lagi...")
                if attempt < max_retry:
                    time.sleep(random.uniform(3, 7) * attempt)
                continue
            if isinstance(raw_items[0], dict) and "error" in raw_items[0]:
                err_desc = raw_items[0].get("errorDescription", raw_items[0].get("error", "Unknown"))
                last_error = f"Apify actor error: {err_desc}"
                break
            df = _process_tiktok_data(raw_items, scrape_type, keyword)
            if df is None or df.empty:
                last_error = "Data kosong setelah diproses."
                if attempt < max_retry:
                    time.sleep(random.uniform(3, 7) * attempt)
                continue
            ts       = now_wib().strftime("%Y%m%d_%H%M%S")
            safe_kw  = keyword.replace(" ","_").replace("/","_").replace("#","").replace("@","")[:30]
            filename = f"tiktok_{scrape_type}_{safe_kw}_{ts}_{uid}.csv"
            path     = os.path.join(config.OUTPUT_DIR, filename)
            df.to_csv(path, index=False, sep=";", encoding="utf-8-sig", quoting=csv.QUOTE_ALL, escapechar="\\")
            print(f"   ✅ TikTok berhasil: {len(df)} item (attempt {attempt})")
            return {"success": True, "count": len(df), "csv_path": path, "filename": filename, "scrape_type": scrape_type, "keyword": keyword, "df": df}
        except Exception as e:
            last_error = str(e)
            print(f"   ❌ Exception attempt {attempt}: {last_error[:100]}")
            if "token" in last_error.lower() or "unauthorized" in last_error.lower():
                return {"success": False, "message": "Token Apify TikTok tidak valid atau habis kuota. Hubungi admin."}
            if attempt < max_retry:
                time.sleep(random.uniform(3, 7) * attempt)
    return {"success": False, "message": f"Gagal setelah {max_retry}x percobaan. Error: {last_error}"}

def scrape_tiktok_multi(keywords, scrape_type, limit, uid=""):
    try:
        client = ApifyClient(config.APIFY_TOKEN_TT); all_items = []; per_kw = max(1, limit // len(keywords))
        for kw in keywords:
            clean_kw = kw.strip().lstrip("#@")
            if scrape_type == "trending":   actor_input = {"searchQueries": [clean_kw], "resultsPerPage": per_kw, "maxResults": per_kw, "shouldDownloadVideos": False, "shouldDownloadCovers": False}
            elif scrape_type == "hashtag":  actor_input = {"hashtags":      [clean_kw], "resultsPerPage": per_kw, "maxResults": per_kw, "shouldDownloadVideos": False, "shouldDownloadCovers": False}
            elif scrape_type == "profile":  actor_input = {"profiles":      [clean_kw], "resultsPerPage": per_kw, "maxResults": per_kw, "shouldDownloadVideos": False, "shouldDownloadCovers": False}
            else: continue
            run = client.actor(config.ACTOR_ID_TIKTOK).call(run_input=actor_input)
            raw = list(client.dataset(run["defaultDatasetId"]).iterate_items())
            for item in raw: item["_keyword"] = kw.strip()
            all_items.extend(raw)
        if not all_items: return {"success": False, "message": "Tidak ada data dari semua keyword."}
        df = _process_tiktok_data(all_items, scrape_type, ",".join(keywords))
        if df is None or df.empty: return {"success": False, "message": "Data kosong setelah diproses."}
        ts = now_wib().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(config.OUTPUT_DIR, f"tiktok_multi_{scrape_type}_{ts}_{uid}.csv")
        df.to_csv(path, index=False, sep=";", encoding="utf-8-sig", quoting=csv.QUOTE_ALL, escapechar="\\")
        return {"success": True, "count": len(df), "csv_path": path, "scrape_type": scrape_type, "keyword": ",".join(keywords), "df": df}
    except Exception as e:
        return {"success": False, "message": str(e)}
