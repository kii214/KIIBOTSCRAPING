# -*- coding: utf-8 -*-
"""
Unified Data Formatter, Excel Workbook Exporter & Intelligence Brief Generator
untuk seluruh bot KIIBOT (Ketengan & Basic/Premium).
"""

import csv
import datetime as dt
import os
import re
from pathlib import Path
from typing import Any

import pandas as pd
import pytz

WIB = pytz.timezone(os.getenv("TZ", "Asia/Jakarta") or "Asia/Jakarta")

_INVALID_TEXTS = {"", "none", "nan", "nat", "null", "<na>"}


def esc_md(text: Any) -> str:
    """Escape karakter khusus Telegram Markdown v1 agar tidak memicu BadRequest."""
    if text is None:
        return "-"
    s = str(text)
    if not s.strip():
        return "-"
    for ch in ("_", "*", "`", "["):
        s = s.replace(ch, f"\\{ch}")
    return s


def friendly_error(err: Any, platform: str = "") -> str:
    """Ubah pesan error teknis menjadi pesan profesional yang jelas bagi user."""
    raw = str(err or "").strip()
    low = raw.lower()

    if not raw:
        return "Terjadi kendala saat mengambil data. Silakan coba beberapa saat lagi."
    if "token" in low and ("valid" in low or "kuota" in low or "unauthorized" in low or "forbidden" in low):
        return (
            f"Kuota API {platform.upper() or 'scraper'} sedang habis atau tidak valid. "
            "Silakan hubungi admin atau gunakan jumlah >50 data agar dialihkan ke engine lokal."
        )
    if "belum ada akun" in low or "cookies" in low or "no_accounts" in low or "login" in low:
        return (
            f"Akses {platform.upper() or 'platform'} memerlukan sesi/cookies akun atau kuota Apify aktif. "
            "Hubungi admin untuk melengkapi kredensial scraper."
        )
    if "429" in low or "rate limit" in low or "too many" in low or "wait a few minutes" in low:
        return "Platform membatasi kecepatan request sementara (rate limit). Silakan coba lagi 2–5 menit lagi."
    if "timeout" in low or "timed out" in low:
        return "Koneksi ke sumber data timeout. Coba perkecil jumlah data atau ulangi beberapa saat lagi."
    if "404" in low or "not found" in low or "tidak ada video" in low or "tidak ada data" in low or "kosong" in low:
        return "Target tidak ditemukan, bersifat privat, atau tidak memiliki konten publik untuk kata kunci tersebut."
    return raw[:240]


def _clean_str(val: Any, fallback: str = "-") -> str:
    if val is None:
        return fallback
    s = re.sub(r"[\r\n\t]+", " ", str(val))
    s = re.sub(r"\s{2,}", " ", s).strip()
    if s.lower() in _INVALID_TEXTS:
        return fallback
    return s


def _clean_int(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0).clip(lower=0).astype(int)


def clean_and_structure_df(df: pd.DataFrame, platform: str) -> pd.DataFrame:
    """
    Normalisasi, deduplikasi, rapikan kolom, dan urutkan DataFrame hasil scraping
    berdasarkan platform ('news' | 'tiktok' | 'instagram' | 'twitter').
    """
    if df is None or df.empty:
        return pd.DataFrame()

    df = df.copy()
    plat = (platform or "").lower().strip()

    if plat == "news":
        out = pd.DataFrame()
        out["judul"] = df.get("judul", df.get("Judul Berita", "-")).apply(lambda x: _clean_str(x))
        out["sumber"] = df.get("sumber", df.get("Sumber", "-")).apply(lambda x: _clean_str(x))
        out["tanggal"] = df.get("tanggal", df.get("Tanggal", "-")).apply(lambda x: _clean_str(x))
        out["ringkasan"] = df.get("ringkasan", df.get("Ringkasan Eksklusif", "-")).apply(lambda x: _clean_str(x))
        out["link"] = df.get("link", df.get("Link", "-")).apply(lambda x: _clean_str(x))
        out["_dedup_key"] = out["judul"].str.lower().str[:90]
        out = out[out["judul"] != "-"].drop_duplicates(subset=["_dedup_key"], keep="first").drop(columns=["_dedup_key"])
        return out.reset_index(drop=True)

    if plat == "tiktok":
        out = pd.DataFrame()
        out["date"] = df["date"].apply(lambda x: _clean_str(x)) if "date" in df.columns else "-"
        out["username"] = df["username"].apply(lambda x: _clean_str(x, "unknown").lstrip("@")) if "username" in df.columns else "unknown"
        out["content"] = df["content"].apply(lambda x: _clean_str(x)) if "content" in df.columns else "-"
        out["like_count"] = _clean_int(df["like_count"]) if "like_count" in df.columns else 0
        out["comment_count"] = _clean_int(df["comment_count"]) if "comment_count" in df.columns else 0
        out["share_count"] = _clean_int(df["share_count"]) if "share_count" in df.columns else 0
        out["play_count"] = _clean_int(df["play_count"]) if "play_count" in df.columns else 0
        out["engagement"] = out["like_count"] + out["comment_count"] + out["share_count"]
        out["music_name"] = df["music_name"].apply(lambda x: _clean_str(x)) if "music_name" in df.columns else "-"
        out["video_url"] = df["video_url"].apply(lambda x: _clean_str(x)) if "video_url" in df.columns else "-"
        out["keyword"] = df["_keyword"].apply(lambda x: _clean_str(x)) if "_keyword" in df.columns else "-"
        out["_dedup_key"] = out.apply(
            lambda r: r["video_url"] if r["video_url"] != "-" else f"{r['username']}:{r['content'][:80]}",
            axis=1,
        )
        out = out.drop_duplicates(subset=["_dedup_key"], keep="first").drop(columns=["_dedup_key"])
        out = out.sort_values(["engagement", "play_count"], ascending=[False, False]).reset_index(drop=True)
        return out

    if plat == "instagram":
        out = pd.DataFrame()
        out["date"] = df["date"].apply(lambda x: _clean_str(x)) if "date" in df.columns else "-"
        out["username"] = df["username"].apply(lambda x: _clean_str(x, "unknown").lstrip("@")) if "username" in df.columns else "unknown"
        out["caption"] = df["caption"].apply(lambda x: _clean_str(x)) if "caption" in df.columns else "-"
        out["like_count"] = _clean_int(df["like_count"]) if "like_count" in df.columns else 0
        out["comment_count"] = _clean_int(df["comment_count"]) if "comment_count" in df.columns else 0
        out["engagement"] = out["like_count"] + out["comment_count"]
        out["post_url"] = df["post_url"].apply(lambda x: _clean_str(x)) if "post_url" in df.columns else "-"
        out["topic"] = df["topic"].apply(lambda x: _clean_str(x)) if "topic" in df.columns else "-"
        out["_dedup_key"] = out.apply(
            lambda r: r["post_url"] if r["post_url"] != "-" else f"{r['username']}:{r['caption'][:80]}",
            axis=1,
        )
        out = out.drop_duplicates(subset=["_dedup_key"], keep="first").drop(columns=["_dedup_key"])
        out = out.sort_values("engagement", ascending=False).reset_index(drop=True)
        return out

    if plat == "twitter":
        out = pd.DataFrame()
        out["date"] = df["date"].apply(lambda x: _clean_str(x)) if "date" in df.columns else "-"
        out["username"] = df["username"].apply(lambda x: _clean_str(x, "unknown").lstrip("@")) if "username" in df.columns else "unknown"
        out["content"] = df["content"].apply(lambda x: _clean_str(x)) if "content" in df.columns else "-"
        out["likes"] = _clean_int(df["likes"]) if "likes" in df.columns else 0
        out["retweets"] = _clean_int(df["retweets"]) if "retweets" in df.columns else 0
        out["replies"] = _clean_int(df["replies"]) if "replies" in df.columns else 0
        out["quotes"] = _clean_int(df["quotes"]) if "quotes" in df.columns else 0
        out["bookmarks"] = _clean_int(df["bookmarks"]) if "bookmarks" in df.columns else 0
        out["views"] = _clean_int(df["views"]) if "views" in df.columns else 0
        out["engagement"] = out["likes"] + out["retweets"] + out["replies"] + out["quotes"]
        out["url"] = df["url"].apply(lambda x: _clean_str(x)) if "url" in df.columns else "-"
        out["keyword_source"] = df["keyword_source"].apply(lambda x: _clean_str(x)) if "keyword_source" in df.columns else "-"
        out["_dedup_key"] = out.apply(
            lambda r: r["url"] if r["url"] != "-" else r["content"][:100],
            axis=1,
        )
        out = out.drop_duplicates(subset=["_dedup_key"], keep="first").drop(columns=["_dedup_key"])
        out = out.sort_values(["engagement", "views"], ascending=[False, False]).reset_index(drop=True)
        return out

    return df.reset_index(drop=True)


_XLSX_HEADERS: dict[str, dict[str, str]] = {
    "news": {
        "judul": "Judul Berita",
        "sumber": "Sumber",
        "tanggal": "Tanggal",
        "ringkasan": "Ringkasan Eksklusif",
        "link": "Link",
    },
    "tiktok": {
        "date": "Tanggal",
        "username": "Username",
        "content": "Caption / Konten",
        "like_count": "Likes",
        "comment_count": "Komentar",
        "share_count": "Share",
        "play_count": "Views",
        "engagement": "Total Engagement",
        "music_name": "Musik",
        "video_url": "URL Video",
        "keyword": "Keyword",
    },
    "instagram": {
        "date": "Tanggal",
        "username": "Username",
        "caption": "Caption",
        "like_count": "Likes",
        "comment_count": "Komentar",
        "engagement": "Total Engagement",
        "post_url": "URL Post",
        "topic": "Target / Topik",
    },
    "twitter": {
        "date": "Tanggal",
        "username": "Username",
        "content": "Tweet",
        "likes": "Likes",
        "retweets": "Retweet",
        "replies": "Balasan",
        "quotes": "Quote",
        "bookmarks": "Bookmark",
        "views": "Views",
        "engagement": "Total Engagement",
        "url": "URL Tweet",
        "keyword_source": "Keyword",
    },
}

_COL_WIDTHS: dict[str, int] = {
    "No": 6,
    "Tanggal": 16,
    "Username": 20,
    "Sumber": 22,
    "Judul Berita": 52,
    "Ringkasan Eksklusif": 72,
    "Caption / Konten": 62,
    "Caption": 62,
    "Tweet": 62,
    "Likes": 12,
    "Komentar": 12,
    "Share": 12,
    "Retweet": 12,
    "Balasan": 12,
    "Quote": 10,
    "Bookmark": 12,
    "Views": 14,
    "Total Engagement": 17,
    "Musik": 26,
    "Link": 44,
    "URL Video": 44,
    "URL Post": 42,
    "URL Tweet": 44,
    "Keyword": 22,
    "Target / Topik": 22,
}


_FORMULA_FUNC_RE = re.compile(r"^@[A-Za-z0-9_]+\s*\(")
_NUM_SIGNED_RE = re.compile(r"^[+-]\d+(?:[.,]\d+)?$")


def sanitize_csv_cell(val: Any) -> Any:
    """Neutralize spreadsheet formula triggers in CSV cells while keeping numbers and @handles intact."""
    if not isinstance(val, str) or not val:
        return val
    stripped = val.lstrip(" ")
    if not stripped or stripped == "-":
        return val
    if _NUM_SIGNED_RE.match(stripped):
        return val
    first = stripped[0]
    if first in ("=", "\t", "\r", "+", "-") or _FORMULA_FUNC_RE.match(stripped):
        return "'" + val
    return val


def export_clean_csv(df: pd.DataFrame, csv_path: str) -> str:
    """Simpan DataFrame terstruktur ke CSV UTF-8-SIG (`;`-delimited untuk Excel)."""
    Path(csv_path).parent.mkdir(parents=True, exist_ok=True)
    safe_df = df.copy()
    for col in safe_df.columns:
        if safe_df[col].dtype == object:
            safe_df[col] = safe_df[col].map(sanitize_csv_cell)
    safe_df.to_csv(csv_path, index=False, sep=";", encoding="utf-8-sig", quoting=csv.QUOTE_ALL, escapechar="\\")
    return csv_path


def _compute_stats(df: pd.DataFrame, platform: str) -> dict[str, Any]:
    plat = (platform or "").lower().strip()
    total = len(df)
    author_col = "sumber" if plat == "news" else ("username" if "username" in df.columns else "")
    unique_authors = 0
    top_authors: list[tuple[str, int]] = []
    if author_col and author_col in df.columns and total > 0:
        valid_auth = df[df[author_col].astype(str).str.strip().ne("-") & df[author_col].astype(str).str.strip().ne("unknown")]
        unique_authors = int(valid_auth[author_col].nunique())
        vc = valid_auth[author_col].value_counts().head(5)
        top_authors = [(str(k), int(v)) for k, v in vc.items()]

    date_col = "tanggal" if "tanggal" in df.columns else ("date" if "date" in df.columns else "")
    date_min, date_max = "-", "-"
    if date_col and total > 0:
        dates = sorted(
            str(d)[:10]
            for d in df[date_col].tolist()
            if str(d).strip() not in ("", "-", "None", "NaT", "nan") and len(str(d).strip()) >= 8
        )
        if dates:
            date_min, date_max = dates[0], dates[-1]

    metrics: dict[str, int] = {}
    if plat == "tiktok":
        for c, lbl in [("play_count", "Total Views"), ("like_count", "Total Likes"), ("comment_count", "Total Komentar"), ("share_count", "Total Share"), ("engagement", "Total Engagement")]:
            if c in df.columns:
                metrics[lbl] = int(_clean_int(df[c]).sum())
    elif plat == "instagram":
        for c, lbl in [("like_count", "Total Likes"), ("comment_count", "Total Komentar"), ("engagement", "Total Engagement")]:
            if c in df.columns:
                metrics[lbl] = int(_clean_int(df[c]).sum())
    elif plat == "twitter":
        for c, lbl in [("views", "Total Views"), ("likes", "Total Likes"), ("retweets", "Total Retweet"), ("replies", "Total Balasan"), ("engagement", "Total Engagement")]:
            if c in df.columns:
                metrics[lbl] = int(_clean_int(df[c]).sum())

    return {
        "total": total,
        "unique_authors": unique_authors,
        "top_authors": top_authors,
        "date_min": date_min,
        "date_max": date_max,
        "metrics": metrics,
    }


def export_professional_xlsx(
    df: pd.DataFrame,
    xlsx_path: str,
    platform: str,
    keyword: str = "",
    source_engine: str = "",
) -> str:
    """
    Export DataFrame bersih menjadi file Excel 2-sheet profesional:
    - Sheet 'Data': tabel rapih, header navy bold, freeze header, auto-filter, alternating rows, format angka.
    - Sheet 'Ringkasan': ringkasan KPI & top 5 akun/sumber.
    """
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    plat = (platform or "").lower().strip()
    clean_df = clean_and_structure_df(df, plat)
    Path(xlsx_path).parent.mkdir(parents=True, exist_ok=True)

    header_map = _XLSX_HEADERS.get(plat, {})
    display_df = clean_df.rename(columns={k: v for k, v in header_map.items() if k in clean_df.columns})
    display_df.insert(0, "No", range(1, len(display_df) + 1))

    stats = _compute_stats(clean_df, plat)
    exported_at = dt.datetime.now(WIB).strftime("%Y-%m-%d %H:%M:%S WIB")

    summary_rows = [
        ("KIIBOT INTELLIGENCE REPORT", ""),
        ("Platform", plat.upper() or "-"),
        ("Target / Keyword", keyword or "-"),
        ("Engine Pengambil Data", source_engine or "hybrid"),
        ("Waktu Ekspor", exported_at),
        ("Total Data Unik", stats["total"]),
        ("Akun / Sumber Unik", stats["unique_authors"]),
        ("Rentang Tanggal Data", f"{stats['date_min']} s/d {stats['date_max']}" if stats["date_min"] != "-" else "-"),
    ]
    for lbl, val in stats["metrics"].items():
        summary_rows.append((lbl, val))
    if stats["total"] > 0 and "Total Engagement" in stats["metrics"]:
        summary_rows.append(("Rata-rata Engagement / Post", round(stats["metrics"]["Total Engagement"] / stats["total"], 1)))
    if stats["top_authors"]:
        summary_rows.append(("", ""))
        summary_rows.append(("TOP 5 AKUN / SUMBER PALING AKTIF", "Jumlah Data"))
        for auth, cnt in stats["top_authors"]:
            summary_rows.append((auth, cnt))

    summary_df = pd.DataFrame(summary_rows, columns=["Metrik / Parameter", "Nilai"])

    navy_fill = PatternFill(start_color="1F3A5F", end_color="1F3A5F", fill_type="solid")
    sub_fill = PatternFill(start_color="2A5298", end_color="2A5298", fill_type="solid")
    zebra_fill = PatternFill(start_color="F5F8FC", end_color="F5F8FC", fill_type="solid")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=10, color="1E293B")
    bold_font = Font(name="Calibri", size=10, bold=True, color="1F3A5F")
    thin_side = Side(style="thin", color="D8E2EE")
    cell_border = Border(left=thin_side, right=thin_side, top=thin_side, bottom=thin_side)

    with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
        display_df.to_excel(writer, index=False, sheet_name="Data")
        summary_df.to_excel(writer, index=False, sheet_name="Ringkasan")

        ws_data = writer.sheets["Data"]
        ws_data.freeze_panes = "A2"
        max_col = len(display_df.columns)
        max_row = len(display_df) + 1
        ws_data.auto_filter.ref = f"A1:{get_column_letter(max_col)}{max_row}"

        num_cols = {"Likes", "Komentar", "Share", "Retweet", "Balasan", "Quote", "Bookmark", "Views", "Total Engagement", "No"}
        wrap_cols = {"Judul Berita", "Ringkasan Eksklusif", "Caption / Konten", "Caption", "Tweet"}

        for c_idx, col_name in enumerate(display_df.columns, 1):
            col_letter = get_column_letter(c_idx)
            ws_data.column_dimensions[col_letter].width = _COL_WIDTHS.get(col_name, 20)
            cell = ws_data.cell(row=1, column=c_idx)
            cell.fill = navy_fill
            cell.font = hdr_font
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            cell.border = cell_border

        ws_data.row_dimensions[1].height = 24
        for r_idx in range(2, max_row + 1):
            is_even = (r_idx % 2 == 0)
            for c_idx, col_name in enumerate(display_df.columns, 1):
                cell = ws_data.cell(row=r_idx, column=c_idx)
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    cell.data_type = "s"
                cell.font = body_font
                cell.border = cell_border
                if is_even:
                    cell.fill = zebra_fill
                if col_name in num_cols:
                    cell.alignment = Alignment(horizontal="right" if col_name != "No" else "center", vertical="top")
                    cell.number_format = "#,##0"
                elif col_name in wrap_cols:
                    cell.alignment = Alignment(horizontal="left", vertical="top", wrap_text=True)
                else:
                    cell.alignment = Alignment(horizontal="left", vertical="top")

        ws_sum = writer.sheets["Ringkasan"]
        ws_sum.column_dimensions["A"].width = 34
        ws_sum.column_dimensions["B"].width = 46
        for c_idx in (1, 2):
            hc = ws_sum.cell(row=1, column=c_idx)
            hc.fill = navy_fill
            hc.font = hdr_font
            hc.border = cell_border
        for r_idx in range(2, len(summary_df) + 2):
            c1 = ws_sum.cell(row=r_idx, column=1)
            c2 = ws_sum.cell(row=r_idx, column=2)
            c1.border = cell_border
            c2.border = cell_border
            if str(c1.value or "").startswith(("KIIBOT", "TOP 5")):
                c1.fill = sub_fill
                c2.fill = sub_fill
                c1.font = hdr_font
                c2.font = hdr_font
            else:
                c1.font = bold_font
                c2.font = body_font
                if isinstance(c2.value, int):
                    c2.number_format = "#,##0"

    return xlsx_path


def build_scrape_brief(
    df: pd.DataFrame,
    platform: str,
    keyword: str,
    source_engine: str = "",
    requested: int | None = None,
    extra_lines: list[str] | None = None,
) -> str:
    """Bangun ringkasan eksekutif Telegram yang rapi dan aman Markdown."""
    plat = (platform or "").lower().strip()
    plat_title = {
        "news": "📰 Berita",
        "tiktok": "🎵 TikTok",
        "instagram": "📸 Instagram",
        "twitter": "🐦 Twitter/X",
    }.get(plat, plat.upper())

    stats = _compute_stats(df, plat)
    got = stats["total"]
    req_str = f" dari {requested:,} diminta" if requested and requested > 0 else ""

    lines = [
        f"✅ *{plat_title} — Scraping Selesai*",
        "━━━━━━━━━━━━━━━━━━━━━━━━",
        f"🎯 *Target:* {esc_md(keyword or '(semua)')}",
        f"📊 *Data Unik:* *{got:,}*{req_str}",
    ]
    if source_engine:
        lines.append(f"⚙️ *Engine:* `{esc_md(source_engine)}`")
    if stats["unique_authors"] > 0:
        lbl_auth = "Sumber Media" if plat == "news" else "Akun Unik"
        lines.append(f"👥 *{lbl_auth}:* {stats['unique_authors']:,}")
    if stats["date_min"] != "-":
        lines.append(f"📅 *Rentang:* {stats['date_min']} s/d {stats['date_max']}")

    if stats["metrics"]:
        metric_parts = []
        for lbl, val in list(stats["metrics"].items())[:3]:
            short_lbl = lbl.replace("Total ", "")
            metric_parts.append(f"{short_lbl}: *{val:,}*")
        if metric_parts:
            lines.append("📈 *Statistik:* " + " | ".join(metric_parts))

    if stats["top_authors"]:
        top_str = ", ".join(f"{esc_md(a)} ({c})" for a, c in stats["top_authors"][:3])
        lines.append(f"🏆 *Teratas:* {top_str}")

    if extra_lines:
        lines.extend(extra_lines)

    return "\n".join(lines)
