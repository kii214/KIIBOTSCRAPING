# -*- coding: utf-8 -*-
import os
import re
import time
import csv
import logging
import random
import pandas as pd
import pytz
from datetime import datetime
# pyrefly: ignore [missing-import]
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

def detect_input_type(target: str):
    target = target.strip()
    if target.startswith("#"):        return "hashtag", target.lstrip("#")
    if target.startswith("@"):        return "profile",  target.lstrip("@")
    if "instagram.com" in target or target.startswith("http"):
        if not target.startswith("http"): target = "https://" + target
        return "profile", target.rstrip("/")
    # Heuristic: jika tidak ada spasi dan terlihat seperti username (hanya alfanumerik/titik/underscore)
    # → anggap sebagai profile. Jika ada spasi atau karakter lain → anggap hashtag/keyword.
    import re as _re
    if _re.match(r'^[a-zA-Z0-9._]{1,30}$', target):
        return "profile", target
    # Default: anggap hashtag untuk keyword umum
    return "hashtag", target

def build_actor_input_ig(jenis, nilai, limit):
    if jenis == "profile":
        if not nilai.startswith("http"):
            nilai = f"https://www.instagram.com/{nilai.lstrip('@')}/"
        return {"directUrls": [nilai], "resultsType": "posts", "resultsLimit": limit, "addParentData": False}
    tag = nilai.lstrip("#").strip()
    hashtag_url = f"https://www.instagram.com/explore/tags/{tag}/"
    return {"directUrls": [hashtag_url], "resultsType": "posts", "resultsLimit": limit, "addParentData": False}

def _build_ig_post_url(item: dict) -> str:
    sc = item.get("shortCode") or item.get("shortcode") or item.get("short_code", "")
    if sc and len(str(sc)) > 3:
        return f"https://www.instagram.com/p/{sc}/"
    for f in ["url", "postUrl", "post_url", "permalink"]:
        v = str(item.get(f, ""))
        if "instagram.com" in v and "/p/" in v:
            return v.split("?")[0].rstrip("/") + "/"
    pid = str(item.get("id", ""))
    if pid and pid.isdigit():
        return f"https://www.instagram.com/p/{pid}/"
    return ""

def parse_instagram_data(items, topic=""):
    parsed = []
    for item in items:
        raw_date = item.get("timestamp")
        try:
            if raw_date:
                parsed_date = pd.to_datetime(int(raw_date), unit="s", errors="coerce").date() if str(raw_date).isdigit() else pd.to_datetime(raw_date, errors="coerce").date()
            else: parsed_date = None
        except Exception: parsed_date = None
        like_count    = int(item.get("likesCount", 0) or 0)
        comment_count = int(item.get("commentsCount", 0) or 0)
        parsed.append({
            "date": parsed_date, "username": item.get("ownerUsername", "unknown"),
            "caption": item.get("caption", ""), "like_count": like_count,
            "comment_count": comment_count, "engagement": like_count + comment_count,
            "post_url": _build_ig_post_url(item), "topic": topic, "_scraped_at_wib": now_wib_str(),
        })
    return pd.DataFrame(parsed)

def _clean_df_ig(df):
    df = df.copy()
    if "caption" in df.columns:
        df["caption"] = df["caption"].astype(str).str.replace("\r", "").str.replace("\n", " ").str.replace("\t", " ")
    if "date" in df.columns: df["date"] = df["date"].astype(str)
    return df

def _scrape_ig_single(target, limit, max_retry=1):
    jenis, nilai = detect_input_type(target)
    actor_input  = build_actor_input_ig(jenis, nilai, limit)
    label        = f"{'#' if jenis == 'hashtag' else ''}{nilai}"
    last_error   = ""
    for attempt in range(1, max_retry + 1):
        try:
            client = ApifyClient(config.APIFY_TOKEN_IG)
            run    = client.actor(config.ACTOR_ID_INSTAGRAM).call(run_input=actor_input)
            items  = list(client.dataset(run["defaultDatasetId"]).iterate_items())
            if items:
                if isinstance(items[0], dict) and "error" in items[0]:
                    return {"success": False, "items": [], "message": items[0].get("errorDescription", "Unknown"), "jenis": jenis, "label": label}
                return {"success": True, "items": items, "message": "", "jenis": jenis, "label": label}
            return {"success": False, "items": [], "message": f"Tidak ada data: {label}", "jenis": jenis, "label": label}
        except Exception as e:
            last_error = str(e)
            if attempt < max_retry: time.sleep(random.uniform(1, 2))
    return {"success": False, "items": [], "message": f"Gagal {max_retry}x: {last_error}", "jenis": jenis, "label": label}

def scrape_instagram(target, limit, uid=""):
    result = _scrape_ig_single(target, limit)
    if not result["success"]: return {"success": False, "message": result["message"]}
    items = result["items"][:limit]
    df    = _clean_df_ig(parse_instagram_data(items, topic=result["label"]))
    ts    = now_wib().strftime("%Y%m%d_%H%M%S")
    safe  = re.sub(r"[^a-zA-Z0-9_]", "_", result["label"])[:40]
    path  = os.path.join(config.OUTPUT_DIR, f"ig_{safe}_{ts}_{uid}.csv")
    df.to_csv(path, index=False, sep=";", encoding="utf-8-sig", quoting=csv.QUOTE_ALL, escapechar="\\")
    return {"success": True, "csv_path": path, "count": len(df), "label": result["label"], "jenis": result["jenis"], "df": df}

def scrape_instagram_multi(targets, total_limit, uid=""):
    targets = targets[:3]; n = len(targets)
    limits  = [total_limit // n + (1 if i < total_limit % n else 0) for i in range(n)]
    all_dfs = []
    labels = []
    for tgt, lim in zip(targets, limits):
        result = _scrape_ig_single(tgt, lim)
        if not result["success"]: return {"success": False, "message": f"Target '{tgt}': {result['message']}"}
        all_dfs.append(_clean_df_ig(parse_instagram_data(result["items"][:lim], topic=result["label"])))
        labels.append(result["label"])
    df_merged = pd.concat(all_dfs, ignore_index=True)
    ts = now_wib().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(config.OUTPUT_DIR, f"ig_multi_{ts}_{uid}.csv")
    df_merged.to_csv(path, index=False, sep=";", encoding="utf-8-sig", quoting=csv.QUOTE_ALL, escapechar="\\")
    return {"success": True, "csv_path": path, "count": len(df_merged), "labels": labels, "df": df_merged}
