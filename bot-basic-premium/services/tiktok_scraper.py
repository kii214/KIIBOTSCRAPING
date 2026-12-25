# -*- coding: utf-8 -*-
import logging
import os
import random
import sys
import time
from datetime import datetime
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
from free_scrapers.common import get_scraper_mode  # noqa: E402
from free_scrapers.data_formatter import clean_and_structure_df, export_clean_csv  # noqa: E402
from free_scrapers.tiktok_free import scrape_tiktok_free  # noqa: E402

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
    vid = str(item.get("id", "") or "").strip()
    auth = item.get("authorMeta", {})
    user = (auth.get("name", "") or auth.get("id", "")) if isinstance(auth, dict) else str(auth)
    if vid and user:
        return f"https://www.tiktok.com/@{user.lstrip('@')}/video/{vid}"
    return web or ""


def _process_tiktok_data(raw_items, scrape_type, keyword):
    if not raw_items:
        return None
    df = pd.DataFrame(raw_items)
    rename_map = {
        "text": "content",
        "diggCount": "like_count",
        "commentCount": "comment_count",
        "shareCount": "share_count",
        "playCount": "play_count",
        "createTime": "date",
    }
    df = df.rename(columns={k: v for k, v in rename_map.items() if k in df.columns})
    if "authorMeta" in df.columns:
        df["username"] = df.apply(_extract_author, axis=1)
    df["video_url"] = df.apply(lambda r: _build_tiktok_video_url(r.to_dict()), axis=1)
    if "musicMeta" in df.columns:
        df["music_name"] = df.apply(_extract_music, axis=1)
    if "date" in df.columns:
        if pd.api.types.is_numeric_dtype(df["date"]):
            df["date"] = pd.to_datetime(df["date"], unit="s", errors="coerce").dt.date
        else:
            df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.date
    eng_cols = [c for c in ["like_count", "comment_count", "share_count"] if c in df.columns]
    if eng_cols:
        df["engagement"] = pd.to_numeric(df[eng_cols].fillna(0).sum(axis=1), errors="coerce").fillna(0).astype(int)
    if "content" in df.columns:
        df["content"] = (
            df["content"].astype(str).str.replace("\r", "").str.replace("\n", " ").str.replace("\t", " ")
        )
    for col in df.columns:
        if df[col].apply(lambda x: isinstance(x, (dict, list))).any():
            df[col] = df[col].astype(str)
    df["_scrape_type"] = scrape_type
    df["_keyword"] = keyword
    df["_scraped_at_wib"] = now_wib_str()
    return df


def _build_apify_tiktok_input(scrape_type: str, keyword: str, limit: int) -> dict | None:
    if scrape_type == "trending":
        return {
            "searchQueries": [keyword],
            "resultsPerPage": limit,
            "maxResults": limit,
            "shouldDownloadVideos": False,
            "shouldDownloadCovers": False,
        }
    if scrape_type == "hashtag":
        return {
            "hashtags": [keyword.lstrip("#")],
            "resultsPerPage": limit,
            "maxResults": limit,
            "shouldDownloadVideos": False,
            "shouldDownloadCovers": False,
        }
    if scrape_type == "profile":
        return {
            "profiles": [keyword.lstrip("@")],
            "resultsPerPage": limit,
            "maxResults": limit,
            "shouldDownloadVideos": False,
            "shouldDownloadCovers": False,
        }
    return None


def _apify_tiktok_fetch(scrape_type: str, keyword: str, limit: int, max_retry: int = 2) -> dict:
    actor_input = _build_apify_tiktok_input(scrape_type, keyword, limit)
    if actor_input is None:
        return {"success": False, "items": [], "source": "apify", "message": f"Jenis scrape tidak dikenal: {scrape_type}"}
    if not config.APIFY_TOKEN_TT:
        return {"success": False, "items": [], "source": "apify", "message": "Token Apify TikTok belum diset."}

    last_error = ""
    for attempt in range(1, max_retry + 1):
        try:
            print(f"   [TikTok Apify] Attempt {attempt}/{max_retry} — {scrape_type}: {keyword[:50]}")
            client = ApifyClient(config.APIFY_TOKEN_TT)
            run = client.actor(config.ACTOR_ID_TIKTOK).call(run_input=actor_input)
            raw_items = list(client.dataset(run["defaultDatasetId"]).iterate_items())
            if not raw_items:
                last_error = "Tidak ada data dari Apify (hasil kosong)."
                if attempt < max_retry:
                    time.sleep(random.uniform(2, 5) * attempt)
                continue
            if isinstance(raw_items[0], dict) and "error" in raw_items[0]:
                err_desc = raw_items[0].get("errorDescription", raw_items[0].get("error", "Unknown"))
                last_error = f"Apify actor error: {err_desc}"
                break
            return {"success": True, "items": raw_items, "source": "apify", "message": ""}
        except Exception as e:
            last_error = str(e)
            if "token" in last_error.lower() or "unauthorized" in last_error.lower():
                return {"success": False, "items": [], "source": "apify", "message": "Token Apify TikTok tidak valid atau habis kuota."}
            if attempt < max_retry:
                time.sleep(random.uniform(2, 5) * attempt)
    return {"success": False, "items": [], "source": "apify", "message": last_error or "Apify TikTok gagal."}


def _hybrid_tiktok_fetch(scrape_type: str, keyword: str, limit: int) -> dict:
    mode = get_scraper_mode()
    has_token = bool(config.APIFY_TOKEN_TT)
    # yt-dlp sangat akurat & cepat untuk TikTok profile (>100 item).
    # Untuk hashtag & trending, Apify jauh lebih akurat dan tidak terkena captcha TikTok.
    if mode == "free":
        prefer_free = True
    elif mode == "apify":
        prefer_free = False
    elif not has_token:
        prefer_free = True
    elif scrape_type == "profile":
        prefer_free = True
    else:
        prefer_free = False

    if prefer_free:
        res = scrape_tiktok_free(scrape_type, keyword, limit)
        if res.get("success") and res.get("items"):
            return res
        if mode != "free" and has_token:
            logger.info(f"[TikTok Hybrid] Free engine gagal ({res.get('message')}), fallback ke Apify...")
            ap_res = _apify_tiktok_fetch(scrape_type, keyword, limit)
            if ap_res.get("success"):
                return ap_res
            return {"success": False, "items": [], "source": "hybrid", "message": f"Free: {res.get('message')} | Apify: {ap_res.get('message')}"}
        return res

    ap_res = _apify_tiktok_fetch(scrape_type, keyword, limit)
    if ap_res.get("success") and ap_res.get("items"):
        return ap_res
    if mode != "apify":
        logger.info(f"[TikTok Hybrid] Apify gagal ({ap_res.get('message')}), fallback ke Free engine...")
        fr_res = scrape_tiktok_free(scrape_type, keyword, limit)
        if fr_res.get("success"):
            return fr_res
        return {"success": False, "items": [], "source": "hybrid", "message": f"Apify: {ap_res.get('message')} | Free: {fr_res.get('message')}"}
    return ap_res


def scrape_tiktok(scrape_type, keyword, limit, uid=""):
    if scrape_type not in ("trending", "hashtag", "profile"):
        return {"success": False, "message": f"Jenis scrape tidak dikenal: {scrape_type}"}

    res = _hybrid_tiktok_fetch(scrape_type, keyword, int(limit))
    if not res.get("success") or not res.get("items"):
        return {"success": False, "message": res.get("message", "Gagal mengambil data TikTok.")}

    df = _process_tiktok_data(res["items"][: int(limit)], scrape_type, keyword)
    df = clean_and_structure_df(df, "tiktok")
    if df is None or df.empty:
        return {"success": False, "message": "Data kosong setelah diproses."}

    ts = now_wib().strftime("%Y%m%d_%H%M%S")
    safe_kw = keyword.replace(" ", "_").replace("/", "_").replace("#", "").replace("@", "")[:30]
    filename = f"tiktok_{scrape_type}_{safe_kw}_{ts}_{uid}.csv"
    path = os.path.join(config.OUTPUT_DIR, filename)
    export_clean_csv(df, path)
    print(f"   ✅ TikTok berhasil [{res.get('source')}]: {len(df)} item")
    return {
        "success": True,
        "count": len(df),
        "csv_path": path,
        "filename": filename,
        "scrape_type": scrape_type,
        "keyword": keyword,
        "source": res.get("source", "hybrid"),
        "df": df,
    }


def scrape_tiktok_multi(keywords, scrape_type, limit, uid=""):
    try:
        all_items = []
        per_kw = max(1, int(limit) // max(1, len(keywords)))
        sources = set()
        for kw in keywords:
            clean_kw = kw.strip()
            if not clean_kw:
                continue
            res = _hybrid_tiktok_fetch(scrape_type, clean_kw, per_kw)
            if res.get("success") and res.get("items"):
                sources.add(res.get("source", "hybrid"))
                for item in res["items"][:per_kw]:
                    item["_keyword"] = clean_kw
                all_items.extend(res["items"][:per_kw])

        if not all_items:
            return {"success": False, "message": "Tidak ada data dari semua keyword."}
        df = _process_tiktok_data(all_items, scrape_type, ",".join(keywords))
        df = clean_and_structure_df(df, "tiktok")
        if df is None or df.empty:
            return {"success": False, "message": "Data kosong setelah diproses."}

        ts = now_wib().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(config.OUTPUT_DIR, f"tiktok_multi_{scrape_type}_{ts}_{uid}.csv")
        export_clean_csv(df, path)
        return {
            "success": True,
            "count": len(df),
            "csv_path": path,
            "scrape_type": scrape_type,
            "keyword": ",".join(keywords),
            "source": "+".join(sorted(sources)) or "hybrid",
            "df": df,
        }
    except Exception as e:
        return {"success": False, "message": str(e)}
