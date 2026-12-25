# -*- coding: utf-8 -*-
"""
Enterprise Social Media & Media Intelligence PDF Report Engine
(Brandwatch / Meltwater-style HTML/CSS -> PDF via Playwright Chromium).

Structure:
  - Page 1: Executive Cover Page (minimal corporate layout, metadata, classification)
  - Page 2: BLUF Executive Summary, 4-Card KPI Scorecard, Sentiment Balance & Key Takeaways
  - Page 3: Listening Intelligence — Share of Voice, Keyword Themes, Activity Timeline & Sentiment Chart
  - Page 4: Voice of Customer (Verbatim Quotes), AI/Data Insights & Strategic Action Plan
  - Page 5: Top 15 Ranked Posts / Articles Appendix (engagement bars + clickable links)
  - Running header & footer with Page X of Y on every content page
"""

from __future__ import annotations

import base64
import datetime as dt
import html
import io
import logging
import os
import re
from collections import Counter
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
import pytz

from free_scrapers.common import run_coro_sync
from free_scrapers.data_formatter import _clean_int, clean_and_structure_df

logger = logging.getLogger("kiibot.report")
WIB = pytz.timezone(os.getenv("TZ", "Asia/Jakarta") or "Asia/Jakarta")

_ID_STOPWORDS = {
    "yang", "dan", "di", "ke", "dari", "ini", "itu", "untuk", "dengan", "pada",
    "adalah", "akan", "atau", "juga", "tidak", "bisa", "ada", "dalam", "saat",
    "sudah", "telah", "oleh", "sebagai", "lebih", "sangat", "karena", "namun",
    "tapi", "jika", "bila", "agar", "kita", "kami", "mereka", "saya", "aku",
    "kamu", "anda", "nya", "ya", "yg", "dg", "utk", "dgn", "tdk", "ga", "gak",
    "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
    "have", "has", "not", "but", "you", "your", "all", "can", "will", "just",
    "http", "https", "www", "com", "amp", "rt", "via",
}

_POS_WORDS = {
    "bagus", "baik", "hebat", "keren", "mantap", "sukses", "positif", "maju",
    "mendukung", "dukung", "setuju", "apresiasi", "bangga", "terbaik", "untung",
    "naik", "tumbuh", "stabil", "solusi", "inovasi", "aman", "damai", "selamat",
    "juara", "menang", "luar", "biasa", "optimal", "efektif", "good", "great",
    "best", "love", "amazing", "positive", "success", "win", "support", "growth",
}

_NEG_WORDS = {
    "buruk", "jelek", "gagal", "parah", "korupsi", "krisis", "masalah", "tolak",
    "demo", "protes", "salah", "hoax", "bohong", "tipu", "rugi", "turun", "anjlok",
    "mahal", "susah", "sulit", "bahaya", "ancaman", "bencana", "banjir", "konflik",
    "kritik", "kecewa", "marah", "takut", "resah", "kacau", "sengsara", "bad",
    "worst", "fail", "crisis", "scam", "fake", "hate", "loss", "drop", "problem",
}


def _detect_platform(df: pd.DataFrame) -> str:
    cols = set(df.columns)
    if "video_url" in cols or "URL Video" in cols or "play_count" in cols or "music_name" in cols:
        return "tiktok"
    if "post_url" in cols or "URL Post" in cols or ("caption" in cols and "keyword_source" not in cols):
        return "instagram"
    if "keyword_source" in cols or "URL Tweet" in cols or "retweets" in cols or "Retweet" in cols:
        return "twitter"
    return "news"


def _classify_sentiment(text: str) -> str:
    tokens = re.findall(r"[a-zA-Z0-9_]+", str(text or "").lower())
    pos = sum(1 for t in tokens if t in _POS_WORDS)
    neg = sum(1 for t in tokens if t in _NEG_WORDS)
    if pos > neg:
        return "positive"
    if neg > pos:
        return "negative"
    return "neutral"


def _extract_top_keywords(texts: list[str], top_n: int = 12) -> list[tuple[str, int]]:
    counter: Counter[str] = Counter()
    for t in texts:
        cleaned = re.sub(r"https?://\S+", " ", str(t or "").lower())
        tokens = re.findall(r"[a-zA-Z0-9_#]{4,}", cleaned)
        for tok in tokens:
            tok_norm = tok.lstrip("#")
            if tok_norm in _ID_STOPWORDS or tok_norm.isdigit() or len(tok_norm) < 4:
                continue
            counter[tok_norm] += 1
    return counter.most_common(top_n)


def _fig_to_b64(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _compute_sentiment(clean_df: pd.DataFrame, plat: str) -> dict[str, Any]:
    text_col = "judul" if plat == "news" else ("caption" if plat == "instagram" else "content")
    if text_col not in clean_df.columns or clean_df.empty:
        return {"positive": 0, "neutral": 0, "negative": 0, "pos_pct": 0.0, "neu_pct": 100.0, "neg_pct": 0.0, "net": 0.0, "labels": []}

    labels = [_classify_sentiment(t) for t in clean_df[text_col].astype(str).tolist()]
    c = Counter(labels)
    total = len(labels) or 1
    pos, neu, neg = c.get("positive", 0), c.get("neutral", 0), c.get("negative", 0)
    pos_pct = round(pos * 100.0 / total, 1)
    neu_pct = round(neu * 100.0 / total, 1)
    neg_pct = round(neg * 100.0 / total, 1)
    net = round(pos_pct - neg_pct, 1)
    return {
        "positive": pos,
        "neutral": neu,
        "negative": neg,
        "pos_pct": pos_pct,
        "neu_pct": neu_pct,
        "neg_pct": neg_pct,
        "net": net,
        "labels": labels,
    }


def _build_charts_b64(clean_df: pd.DataFrame, plat: str, sent: dict[str, Any]) -> dict[str, str]:
    charts: dict[str, str] = {}
    plt.rcParams.update({"font.family": "DejaVu Sans", "axes.edgecolor": "#E2E8F0", "axes.linewidth": 0.8})

    # 1. Top 8 Authors / Sources (Share of Voice)
    src_col = "sumber" if plat == "news" else "username"
    if src_col in clean_df.columns and not clean_df.empty:
        vc = clean_df[src_col].astype(str)
        vc = vc[~vc.str.lower().isin({"-", "unknown", "none", "nan"})].value_counts().head(8)
        if not vc.empty:
            fig, ax = plt.subplots(figsize=(6.2, 3.1))
            labels = [lbl[:24] for lbl in vc.index[::-1]]
            vals = vc.values[::-1]
            colors = ["#0F172A" if i == len(vals) - 1 else "#2563EB" for i in range(len(vals))]
            bars = ax.barh(labels, vals, color=colors, height=0.6)
            ax.bar_label(bars, padding=4, fontsize=8, color="#1E293B", fontweight="bold")
            ax.set_title("Share of Voice — Top Akun / Sumber", fontsize=10, fontweight="bold", color="#0F172A", loc="left", pad=8)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.grid(axis="x", linestyle="--", alpha=0.35, color="#94A3B8")
            ax.tick_params(axis="both", labelsize=8, colors="#334155")
            charts["top_sources"] = _fig_to_b64(fig)

    # 2. Sentiment Donut Chart
    if sent["positive"] + sent["neutral"] + sent["negative"] > 0:
        fig, ax = plt.subplots(figsize=(4.4, 3.1))
        sizes = [sent["positive"], sent["neutral"], sent["negative"]]
        s_labels = ["Positif", "Netral", "Negatif"]
        s_colors = ["#10B981", "#94A3B8", "#EF4444"]
        non_zero = [(sz, lb, cl) for sz, lb, cl in zip(sizes, s_labels, s_colors) if sz > 0]
        wedges, _ = ax.pie(
            [x[0] for x in non_zero],
            colors=[x[2] for x in non_zero],
            startangle=90,
            wedgeprops={"width": 0.42, "edgecolor": "#FFFFFF", "linewidth": 2},
        )
        ax.text(0, 0.06, f"{sent['net']:+.1f}", ha="center", va="center", fontsize=14, fontweight="bold", color="#0F172A")
        ax.text(0, -0.18, "Net Score", ha="center", va="center", fontsize=7.5, color="#64748B")
        ax.legend(
            wedges,
            [f"{x[1]} ({x[0]})" for x in non_zero],
            loc="lower center",
            bbox_to_anchor=(0.5, -0.14),
            ncol=3,
            frameon=False,
            fontsize=8,
        )
        ax.set_title("Distribusi Sentimen", fontsize=10, fontweight="bold", color="#0F172A", pad=6)
        charts["sentiment"] = _fig_to_b64(fig)

    # 3. Activity Timeline
    date_col = "tanggal" if "tanggal" in clean_df.columns else ("date" if "date" in clean_df.columns else "")
    if date_col and not clean_df.empty:
        ds = clean_df[date_col].astype(str).str[:10]
        ds = ds[ds.str.match(r"^\d{4}-\d{2}-\d{2}$")]
        if ds.nunique() >= 2:
            ts = ds.value_counts().sort_index().tail(14)
            fig, ax = plt.subplots(figsize=(9.2, 2.7))
            ax.plot(range(len(ts)), ts.values, marker="o", linewidth=2.4, color="#0284C7", markersize=5.5)
            ax.fill_between(range(len(ts)), ts.values, color="#0284C7", alpha=0.14)
            peak_idx = int(ts.values.argmax())
            ax.scatter([peak_idx], [ts.values[peak_idx]], color="#DC2626", s=55, zorder=5)
            ax.annotate(
                f"Peak: {ts.values[peak_idx]}",
                (peak_idx, ts.values[peak_idx]),
                textcoords="offset points",
                xytext=(0, 8),
                ha="center",
                fontsize=7.5,
                fontweight="bold",
                color="#DC2626",
            )
            ax.set_xticks(range(len(ts)))
            ax.set_xticklabels([d[5:] for d in ts.index], rotation=28, ha="right", fontsize=7.5, color="#334155")
            ax.set_title("Tren Volume Percakapan / Pemberitaan per Tanggal", fontsize=10, fontweight="bold", color="#0F172A", loc="left", pad=8)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.grid(axis="y", linestyle="--", alpha=0.35, color="#94A3B8")
            ax.tick_params(axis="y", labelsize=8, colors="#334155")
            charts["timeline"] = _fig_to_b64(fig)

    # 4. Top Emerging Keywords
    text_col = "judul" if plat == "news" else ("caption" if plat == "instagram" else "content")
    if text_col in clean_df.columns and not clean_df.empty:
        kws = _extract_top_keywords(clean_df[text_col].astype(str).tolist(), top_n=10)
        if kws:
            fig, ax = plt.subplots(figsize=(6.2, 3.0))
            words = [k[0] for k in kws[::-1]]
            counts = [k[1] for k in kws[::-1]]
            bars = ax.barh(words, counts, color="#0F766E", height=0.6)
            ax.bar_label(bars, padding=4, fontsize=8, color="#1E293B", fontweight="bold")
            ax.set_title("Top Emerging Themes / Keywords", fontsize=10, fontweight="bold", color="#0F172A", loc="left", pad=8)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.grid(axis="x", linestyle="--", alpha=0.35, color="#94A3B8")
            ax.tick_params(axis="both", labelsize=8, colors="#334155")
            charts["keywords"] = _fig_to_b64(fig)

    return charts


def _compute_kpis(clean_df: pd.DataFrame, plat: str, sent: dict[str, Any]) -> dict[str, Any]:
    total = len(clean_df)
    src_col = "sumber" if plat == "news" else "username"
    uniq_sources = 0
    if src_col in clean_df.columns and total > 0:
        s = clean_df[src_col].astype(str)
        uniq_sources = int(s[~s.str.lower().isin({"-", "unknown", "none", "nan"})].nunique())

    date_col = "tanggal" if "tanggal" in clean_df.columns else ("date" if "date" in clean_df.columns else "")
    date_range = "-"
    peak_day = "-"
    if date_col and total > 0:
        ds = clean_df[date_col].astype(str).str[:10]
        ds = ds[ds.str.match(r"^\d{4}-\d{2}-\d{2}$")]
        if not ds.empty:
            valid_dates = sorted(ds.tolist())
            date_range = f"{valid_dates[0]} s/d {valid_dates[-1]}"
            vc = ds.value_counts()
            peak_day = f"{vc.index[0]} ({vc.iloc[0]})"

    total_eng = int(_clean_int(clean_df["engagement"]).sum()) if "engagement" in clean_df.columns else 0
    total_views = 0
    for vc in ("play_count", "views"):
        if vc in clean_df.columns:
            total_views = int(_clean_int(clean_df[vc]).sum())
            break
    avg_eng = round(total_eng / total, 1) if total > 0 else 0

    risk_level = "LOW"
    risk_color = "#10B981"
    if sent["neg_pct"] >= 35:
        risk_level, risk_color = "HIGH", "#DC2626"
    elif sent["neg_pct"] >= 18:
        risk_level, risk_color = "MODERATE", "#F59E0B"

    return {
        "total": total,
        "uniq_sources": uniq_sources,
        "date_range": date_range,
        "peak_day": peak_day,
        "total_eng": total_eng,
        "total_views": total_views,
        "avg_eng": avg_eng,
        "risk_level": risk_level,
        "risk_color": risk_color,
    }


def _build_verbatim_quotes(clean_df: pd.DataFrame, plat: str, sent_labels: list[str]) -> str:
    if clean_df.empty or not sent_labels:
        return ""
    text_col = "judul" if plat == "news" else ("caption" if plat == "instagram" else "content")
    src_col = "sumber" if plat == "news" else "username"
    if text_col not in clean_df.columns:
        return ""

    tmp = clean_df.copy()
    tmp["_sent"] = sent_labels
    quotes_html = []

    for label, title, cls in [
        ("positive", "Suara Publik — Sentimen Positif", "quote-pos"),
        ("negative", "Suara Publik — Sorotan Kritis / Negatif", "quote-neg"),
    ]:
        sub = tmp[tmp["_sent"] == label]
        if sub.empty:
            continue
        row = sub.iloc[0]
        raw_txt = str(row.get(text_col, "")).strip()[:240]
        src = str(row.get(src_col, "unknown"))
        if plat != "news":
            src = "@" + src.lstrip("@")
        eng_str = f"{int(row.get('engagement', 0)):,} interaksi" if "engagement" in tmp.columns else ""
        quotes_html.append(
            f"<div class='quote-card {cls}'>"
            f"<div class='quote-head'>{html.escape(title)}</div>"
            f"<div class='quote-body'>&ldquo;{html.escape(raw_txt)}&rdquo;</div>"
            f"<div class='quote-meta'>{html.escape(src)}{(' &bull; ' + eng_str) if eng_str else ''}</div>"
            f"</div>"
        )
    if not quotes_html:
        return ""
    return "<div class='quote-grid'>" + "".join(quotes_html) + "</div>"


def _build_top_rows_html(clean_df: pd.DataFrame, plat: str, limit: int = 15) -> str:
    if clean_df.empty:
        return "<tr><td colspan='5' style='text-align:center;color:#64748B;'>Tidak ada data.</td></tr>"

    max_eng = 1
    if "engagement" in clean_df.columns:
        max_eng = max(1, int(_clean_int(clean_df["engagement"]).max()))

    rows_html = []
    for idx, r in clean_df.head(limit).iterrows():
        if plat == "news":
            date_v = str(r.get("tanggal", "-"))[:10]
            src_v = str(r.get("sumber", "-"))
            txt_v = str(r.get("judul", "-"))[:135]
            url_v = str(r.get("link", ""))
            metric_v = "<span class='muted'>Media</span>"
        elif plat == "tiktok":
            date_v = str(r.get("date", "-"))[:10]
            src_v = "@" + str(r.get("username", "unknown")).lstrip("@")
            txt_v = str(r.get("content", "-"))[:135]
            url_v = str(r.get("video_url", ""))
            ev = int(r.get("engagement", 0))
            pct = min(100, int(ev * 100 / max_eng))
            metric_v = (
                f"<strong>{ev:,}</strong> eng<br>"
                f"<div class='minibar'><div style='width:{pct}%;'></div></div>"
                f"<span class='muted'>{int(r.get('play_count', 0)):,} views</span>"
            )
        elif plat == "instagram":
            date_v = str(r.get("date", "-"))[:10]
            src_v = "@" + str(r.get("username", "unknown")).lstrip("@")
            txt_v = str(r.get("caption", "-"))[:135]
            url_v = str(r.get("post_url", ""))
            ev = int(r.get("engagement", 0))
            pct = min(100, int(ev * 100 / max_eng))
            metric_v = (
                f"<strong>{ev:,}</strong> eng<br>"
                f"<div class='minibar'><div style='width:{pct}%;'></div></div>"
                f"<span class='muted'>{int(r.get('like_count', 0)):,} likes</span>"
            )
        else:
            date_v = str(r.get("date", "-"))[:10]
            src_v = "@" + str(r.get("username", "unknown")).lstrip("@")
            txt_v = str(r.get("content", "-"))[:135]
            url_v = str(r.get("url", ""))
            ev = int(r.get("engagement", 0))
            pct = min(100, int(ev * 100 / max_eng))
            metric_v = (
                f"<strong>{ev:,}</strong> eng<br>"
                f"<div class='minibar'><div style='width:{pct}%;'></div></div>"
                f"<span class='muted'>{int(r.get('views', 0)):,} views</span>"
            )

        link_html = (
            f"<a href='{html.escape(url_v)}' class='link'>Buka ↗</a>"
            if url_v.startswith("http")
            else "-"
        )
        rows_html.append(
            f"<tr>"
            f"<td class='num'>{idx + 1}</td>"
            f"<td class='nowrap'>{html.escape(date_v)}<br><span class='src'>{html.escape(src_v[:22])}</span></td>"
            f"<td>{html.escape(txt_v)}</td>"
            f"<td class='num nowrap'>{metric_v}</td>"
            f"<td class='center'>{link_html}</td>"
            f"</tr>"
        )
    return "\n".join(rows_html)


def _render_html(
    clean_df: pd.DataFrame,
    plat: str,
    keyword: str,
    tier: str,
    ai_insights: dict[str, Any] | None,
    charts: dict[str, str],
    sent: dict[str, Any],
) -> str:
    kpis = _compute_kpis(clean_df, plat, sent)
    now_dt = dt.datetime.now(WIB)
    now_str = now_dt.strftime("%d %b %Y, %H:%M WIB")
    doc_id = f"KII-{plat.upper()[:2]}-{now_dt.strftime('%Y%m%d-%H%M')}"
    plat_label = {"news": "BERITA & MEDIA ONLINE", "tiktok": "TIKTOK", "instagram": "INSTAGRAM", "twitter": "TWITTER / X"}.get(plat, plat.upper())
    is_premium = str(tier).lower() == "premium"
    badge = "STRICTLY CONFIDENTIAL" if is_premium else "EXECUTIVE SUMMARY"
    tier_name = "Enterprise VVIP Intelligence" if is_premium else "VIP Executive Intelligence"

    text_col = "judul" if plat == "news" else ("caption" if plat == "instagram" else "content")
    top_kws = _extract_top_keywords(clean_df[text_col].astype(str).tolist(), top_n=10) if text_col in clean_df.columns else []
    kw_chips = " ".join(f"<span class='chip'>#{html.escape(w)} <b>{c}</b></span>" for w, c in top_kws) or "<span class='muted'>-</span>"

    # Build grounded insights section
    bluf_text = (
        f"Berdasarkan analisis terhadap <strong>{kpis['total']:,}</strong> data unik dari "
        f"<strong>{kpis['uniq_sources']:,}</strong> akun/sumber pada platform <strong>{plat_label}</strong> "
        f"(periode {html.escape(kpis['date_range'])}), topik <strong>{html.escape(keyword or '-')}</strong> "
        f"mencatat Net Sentiment Score <strong>{sent['net']:+.1f}</strong> "
        f"({sent['pos_pct']}% positif, {sent['neu_pct']}% netral, {sent['neg_pct']}% negatif) "
        f"dengan tingkat risiko isu <strong>{kpis['risk_level']}</strong>."
    )

    insights_html = ""
    if isinstance(ai_insights, dict) and ai_insights:
        threat = str(ai_insights.get("threat_level", "")).strip()
        if threat:
            insights_html += f"<div class='threat'>Status Ancaman / Eskalasi AI: <strong>{html.escape(threat)}</strong></div>"
        for key, title in [
            ("exec_summary", "Ringkasan Eksekutif (AI Analysis)"),
            ("chronology", "Kronologi & Dinamika Isu"),
            ("sentiment_analysis", "Analisis Sentimen Publik"),
            ("narrative_vectors", "Aktor & Vektor Narasi"),
            ("discourse_evaluation", "Evaluasi Argumen & Disinformasi"),
            ("actor_media_analysis", "Aktor / Media Dominan"),
            ("risk_identification", "Identifikasi Risiko Reputasi & Bisnis"),
            ("predictive_trend", "Proyeksi Tren 24–72 Jam"),
            ("tactical_playbook", "Rencana Aksi Taktis & Mitigasi"),
            ("strategic_recommendation", "Rekomendasi Strategis"),
        ]:
            val = ai_insights.get(key)
            if not val:
                continue
            if isinstance(val, list):
                body = "<ul>" + "".join(f"<li>{html.escape(str(x))}</li>" for x in val if str(x).strip()) + "</ul>"
            else:
                body = f"<p>{html.escape(str(val))}</p>"
            insights_html += f"<div class='insight-card'><h3>{html.escape(title)}</h3>{body}</div>"
    else:
        src_col = "sumber" if plat == "news" else "username"
        top_src = clean_df[src_col].astype(str).value_counts().head(3).to_dict() if src_col in clean_df.columns else {}
        top_src_txt = ", ".join(f"{k} ({v})" for k, v in top_src.items()) or "-"
        insights_html = (
            f"<div class='insight-card'><h3>Temuan Utama Berbasis Data</h3>"
            f"<p>Puncak aktivitas tercatat pada <strong>{html.escape(kpis['peak_day'])}</strong>. "
            f"Kontributor paling aktif dalam dataset adalah <strong>{html.escape(top_src_txt)}</strong>. "
            f"Total interaksi terkumpul mencapai <strong>{kpis['total_eng']:,}</strong> (rata-rata <strong>{kpis['avg_eng']:,}</strong> per konten).</p></div>"
            f"<div class='insight-card'><h3>Rekomendasi Operasional</h3>"
            f"<ul>"
            f"<li>Monitor akun/sumber dominan di atas untuk mendeteksi perubahan arah narasi sejak dini.</li>"
            f"<li>Prioritaskan respons atau klarifikasi pada konten berinteraksi tinggi dengan sentimen negatif ({sent['neg_pct']}%).</li>"
            f"<li>Jadwalkan pemantauan ulang berkala terhadap kata kunci dominan: {html.escape(', '.join(w for w, _ in top_kws[:5]) or '-')}.</li>"
            f"</ul></div>"
        )

    def _chart_img(key: str) -> str:
        return f"<img src='data:image/png;base64,{charts[key]}' />" if key in charts else ""

    eng_cards = (
        f"<div class='kpi'><div class='kpi-label'>Total Engagement</div><div class='kpi-val'>{kpis['total_eng']:,}</div><div class='kpi-sub'>Avg {kpis['avg_eng']:,} / post</div></div>"
        f"<div class='kpi'><div class='kpi-label'>Net Sentiment</div><div class='kpi-val'>{sent['net']:+.1f}</div><div class='kpi-sub'>{sent['pos_pct']}% Pos &bull; {sent['neg_pct']}% Neg</div></div>"
        if plat != "news"
        else f"<div class='kpi'><div class='kpi-label'>Puncak Aktivitas</div><div class='kpi-val sm'>{html.escape(kpis['peak_day'])}</div><div class='kpi-sub'>Volume tertinggi</div></div>"
             f"<div class='kpi'><div class='kpi-label'>Net Sentiment</div><div class='kpi-val'>{sent['net']:+.1f}</div><div class='kpi-sub'>{sent['pos_pct']}% Pos &bull; {sent['neg_pct']}% Neg</div></div>"
    )

    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: A4; margin: 16mm 13mm 16mm 13mm; }}
  @page :first {{ margin: 0; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #1E293B; margin: 0; font-size: 9.2pt; line-height: 1.5; }}

  /* COVER PAGE */
  .cover {{
    width: 210mm; height: 297mm;
    background: linear-gradient(155deg, #0B1220 0%, #0F172A 52%, #1E3A8A 100%);
    color: #FFFFFF; padding: 28mm 22mm 22mm 22mm;
    display: flex; flex-direction: column; justify-content: space-between;
    page-break-after: always;
  }}
  .cover-badge {{ display: inline-block; background: #F59E0B; color: #0F172A; font-weight: 800; font-size: 8pt; padding: 4px 12px; border-radius: 99px; letter-spacing: 1px; }}
  .cover-brand {{ font-size: 11pt; letter-spacing: 2.5px; color: #93C5FD; font-weight: 700; margin-top: 22px; }}
  .cover-title {{ font-size: 30pt; font-weight: 800; line-height: 1.15; margin: 14px 0 10px; letter-spacing: -0.5px; }}
  .cover-accent {{ width: 72px; height: 5px; background: #38BDF8; border-radius: 99px; margin: 18px 0; }}
  .cover-target {{ font-size: 14pt; color: #E2E8F0; }}
  .cover-target strong {{ color: #FFFFFF; }}
  .cover-meta {{ border-top: 1px solid rgba(255,255,255,0.2); padding-top: 16px; display: grid; grid-template-columns: repeat(3, 1fr); gap: 14px; font-size: 8.5pt; color: #CBD5E1; }}
  .cover-meta b {{ display: block; color: #FFFFFF; font-size: 9.5pt; margin-top: 2px; }}

  /* CONTENT PAGES */
  .page-break {{ page-break-before: always; }}
  .section-head {{ display: flex; justify-content: space-between; align-items: baseline; border-bottom: 2px solid #0F172A; padding-bottom: 5px; margin: 0 0 12px; }}
  .section-head h2 {{ margin: 0; font-size: 13pt; color: #0F172A; letter-spacing: -0.2px; }}
  .section-head span {{ font-size: 7.5pt; color: #64748B; text-transform: uppercase; letter-spacing: 0.6px; }}
  .bluf {{ background: #EFF6FF; border-left: 4px solid #2563EB; padding: 12px 14px; border-radius: 6px; margin-bottom: 14px; font-size: 9.6pt; color: #1E3A8A; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }}
  .kpi {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-top: 3px solid #2563EB; border-radius: 8px; padding: 11px 12px; }}
  .kpi-label {{ font-size: 7.2pt; color: #64748B; text-transform: uppercase; letter-spacing: 0.5px; font-weight: 600; }}
  .kpi-val {{ font-size: 16pt; font-weight: 800; color: #0F172A; margin-top: 3px; }}
  .kpi-val.sm {{ font-size: 10.5pt; padding-top: 5px; }}
  .kpi-sub {{ font-size: 7.2pt; color: #475569; margin-top: 2px; }}

  .sent-bar-wrap {{ margin: 10px 0 14px; background: #F8FAFC; border: 1px solid #E2E8F0; border-radius: 8px; padding: 10px 12px; }}
  .sent-bar-label {{ display: flex; justify-content: space-between; font-size: 8pt; margin-bottom: 6px; font-weight: 600; }}
  .sent-bar {{ display: flex; height: 14px; border-radius: 99px; overflow: hidden; background: #E2E8F0; }}
  .sent-pos {{ background: #10B981; }}
  .sent-neu {{ background: #94A3B8; }}
  .sent-neg {{ background: #EF4444; }}
  .risk-pill {{ display: inline-block; color: #FFFFFF; font-weight: 700; font-size: 7.5pt; padding: 2px 8px; border-radius: 99px; }}

  .chips {{ margin: 6px 0 14px; }}
  .chip {{ display: inline-block; background: #F1F5F9; color: #0F172A; border: 1px solid #CBD5E1; border-radius: 99px; padding: 3px 9px; margin: 2px 4px 2px 0; font-size: 8pt; }}
  .chip b {{ color: #2563EB; }}

  .chart-row {{ display: grid; grid-template-columns: 1.35fr 1fr; gap: 10px; margin-bottom: 12px; }}
  .chart-box {{ border: 1px solid #E2E8F0; border-radius: 8px; padding: 6px; background: #FFFFFF; break-inside: avoid; }}
  .chart-box img {{ width: 100%; height: auto; display: block; }}

  .quote-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin: 10px 0 12px; }}
  .quote-card {{ border-radius: 8px; padding: 10px 12px; border: 1px solid #E2E8F0; break-inside: avoid; }}
  .quote-pos {{ background: #ECFDF5; border-left: 4px solid #10B981; }}
  .quote-neg {{ background: #FEF2F2; border-left: 4px solid #EF4444; }}
  .quote-head {{ font-size: 7.5pt; font-weight: 700; text-transform: uppercase; letter-spacing: 0.4px; color: #334155; margin-bottom: 4px; }}
  .quote-body {{ font-size: 8.6pt; font-style: italic; color: #0F172A; margin-bottom: 5px; }}
  .quote-meta {{ font-size: 7.5pt; color: #475569; font-weight: 600; }}

  .threat {{ background: #FEF2F2; border-left: 4px solid #DC2626; color: #991B1B; padding: 8px 12px; border-radius: 6px; margin-bottom: 10px; font-size: 9pt; }}
  .insight-card {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-left: 4px solid #0F172A; border-radius: 6px; padding: 10px 14px; margin-bottom: 9px; break-inside: avoid; }}
  .insight-card h3 {{ margin: 0 0 4px; font-size: 9.8pt; color: #0F172A; }}
  .insight-card p {{ margin: 0; color: #334155; }}
  .insight-card ul {{ margin: 4px 0 0 16px; padding: 0; color: #334155; }}

  table {{ width: 100%; border-collapse: collapse; font-size: 7.8pt; }}
  th {{ background: #0F172A; color: #FFFFFF; text-align: left; padding: 6px 7px; font-weight: 600; }}
  td {{ border-bottom: 1px solid #E2E8F0; padding: 6px 7px; vertical-align: top; color: #1E293B; }}
  tr:nth-child(even) td {{ background: #F8FAFC; }}
  .num {{ text-align: right; white-space: nowrap; }}
  .center {{ text-align: center; }}
  .nowrap {{ white-space: nowrap; }}
  .src {{ color: #2563EB; font-weight: 600; font-size: 7.2pt; }}
  .muted {{ color: #64748B; font-size: 7pt; }}
  .link {{ color: #1D4ED8; text-decoration: none; font-weight: 600; }}
  .minibar {{ width: 64px; height: 4px; background: #E2E8F0; border-radius: 99px; margin: 2px 0 2px auto; overflow: hidden; }}
  .minibar div {{ height: 100%; background: #2563EB; }}
</style>
</head>
<body>

  <!-- PAGE 1: COVER -->
  <div class="cover">
    <div>
      <span class="cover-badge">{badge}</span>
      <div class="cover-brand">KIIBOT INTELLIGENCE SUITE</div>
      <div class="cover-title">Social &amp; Media<br/>Intelligence Report</div>
      <div class="cover-accent"></div>
      <div class="cover-target">Target Analisis: <strong>{html.escape(keyword or '-')}</strong></div>
      <div class="cover-target" style="margin-top:6px;font-size:11pt;color:#94A3B8;">Platform: {html.escape(plat_label)} &nbsp;|&nbsp; {html.escape(tier_name)}</div>
    </div>
    <div class="cover-meta">
      <div>DOCUMENT ID<b>{doc_id}</b></div>
      <div>PERIODE DATA<b>{html.escape(kpis['date_range'])}</b></div>
      <div>TOTAL RECORD<b>{kpis['total']:,} Data Unik</b></div>
      <div>GENERATED AT<b>{html.escape(now_str)}</b></div>
      <div>SENTIMENT SCORE<b>{sent['net']:+.1f} (Net)</b></div>
      <div>RISK INDEX<b>{kpis['risk_level']}</b></div>
    </div>
  </div>

  <!-- PAGE 2: EXECUTIVE SUMMARY (BLUF) -->
  <div class="section-head"><h2>1. Executive Summary (BLUF)</h2><span>Overview &amp; Key Metrics</span></div>
  <div class="bluf">{bluf_text}</div>

  <div class="kpi-grid">
    <div class="kpi"><div class="kpi-label">Total Data Unik</div><div class="kpi-val">{kpis['total']:,}</div><div class="kpi-sub">Tervalidasi &amp; deduplikasi</div></div>
    <div class="kpi"><div class="kpi-label">Akun / Sumber Unik</div><div class="kpi-val">{kpis['uniq_sources']:,}</div><div class="kpi-sub">Total voices aktif</div></div>
    {eng_cards}
  </div>

  <div class="sent-bar-wrap">
    <div class="sent-bar-label">
      <span>Sentiment Distribution (Positif {sent['pos_pct']}% &bull; Netral {sent['neu_pct']}% &bull; Negatif {sent['neg_pct']}%)</span>
      <span class="risk-pill" style="background:{kpis['risk_color']};">RISK: {kpis['risk_level']}</span>
    </div>
    <div class="sent-bar">
      <div class="sent-pos" style="width:{sent['pos_pct']}%;"></div>
      <div class="sent-neu" style="width:{sent['neu_pct']}%;"></div>
      <div class="sent-neg" style="width:{sent['neg_pct']}%;"></div>
    </div>
  </div>

  <div class="section-head" style="margin-top:16px;"><h2>2. Listening &amp; Visual Intelligence</h2><span>Share of Voice &amp; Trends</span></div>
  <div class="chart-row">
    <div class="chart-box">{_chart_img('top_sources')}</div>
    <div class="chart-box">{_chart_img('sentiment')}</div>
  </div>
  {f"<div class='chart-box' style='margin-bottom:12px;'>{_chart_img('timeline')}</div>" if 'timeline' in charts else ""}

  <div class="chips"><strong style="font-size:8.5pt;color:#0F172A;margin-right:6px;">Top Emerging Themes:</strong>{kw_chips}</div>
  {f"<div class='chart-box' style='width:68%;'>{_chart_img('keywords')}</div>" if 'keywords' in charts else ""}

  <!-- PAGE 3: INSIGHTS & ACTION PLAN -->
  <div class="page-break"></div>
  <div class="section-head"><h2>3. Deep-Dive Analysis &amp; Action Plan</h2><span>Strategic Intelligence</span></div>
  {_build_verbatim_quotes(clean_df, plat, sent['labels'])}
  {insights_html}

  <!-- PAGE 4: APPENDIX TOP 15 -->
  <div class="page-break"></div>
  <div class="section-head"><h2>4. Appendix — Top 15 Konten / Berita Teratas</h2><span>Ranked by Engagement</span></div>
  <table>
    <thead>
      <tr>
        <th style="width:4%;">#</th>
        <th style="width:18%;">Tanggal &amp; Sumber</th>
        <th style="width:52%;">Konten / Judul</th>
        <th style="width:17%; text-align:right;">Metrik</th>
        <th style="width:9%; text-align:center;">Sumber</th>
      </tr>
    </thead>
    <tbody>
      {_build_top_rows_html(clean_df, plat, limit=15)}
    </tbody>
  </table>

</body>
</html>"""


async def _html_to_pdf_playwright(html_content: str, output_path: str, keyword: str, now_str: str) -> str:
    from playwright.async_api import async_playwright

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
    header_tpl = (
        "<div style='width:100%;font-size:7pt;color:#94A3B8;padding:0 13mm;"
        "display:flex;justify-content:space-between;font-family:Arial,sans-serif;'>"
        f"<span>KIIBOT INTELLIGENCE REPORT &mdash; {html.escape((keyword or '-')[:32]).upper()}</span>"
        "<span>CONFIDENTIAL</span></div>"
    )
    footer_tpl = (
        "<div style='width:100%;font-size:7pt;color:#94A3B8;padding:0 13mm;"
        "display:flex;justify-content:space-between;font-family:Arial,sans-serif;'>"
        f"<span>Generated {html.escape(now_str)}</span>"
        "<span>Page <span class='pageNumber'></span> of <span class='totalPages'></span></span></div>"
    )
    async with async_playwright() as p:
        browser = await p.chromium.launch(
            headless=True,
            args=["--no-sandbox", "--disable-setuid-sandbox", "--disable-dev-shm-usage"],
        )
        try:
            page = await browser.new_page()
            await page.set_content(html_content, wait_until="load")
            await page.pdf(
                path=output_path,
                format="A4",
                print_background=True,
                display_header_footer=True,
                header_template=header_tpl,
                footer_template=footer_tpl,
                margin={"top": "16mm", "right": "10mm", "bottom": "16mm", "left": "10mm"},
            )
        finally:
            await browser.close()
    return output_path


def generate_modern_pdf(
    df: pd.DataFrame,
    keyword: str,
    output_dir: str,
    tier: str = "basic",
    platform: str = "",
    ai_insights: dict[str, Any] | None = None,
) -> str:
    """Render enterprise-grade A4 PDF intelligence report from crawled DataFrame via Playwright."""
    plat = (platform or "").lower().strip() or _detect_platform(df)
    clean_df = clean_and_structure_df(df, plat)
    sent = _compute_sentiment(clean_df, plat)
    charts = _build_charts_b64(clean_df, plat, sent)
    now_str = dt.datetime.now(WIB).strftime("%d %b %Y, %H:%M WIB")
    html_doc = _render_html(clean_df, plat, keyword, tier, ai_insights, charts, sent)
    ts = dt.datetime.now(WIB).strftime("%Y%m%d_%H%M%S")
    safe_kw = re.sub(r"[^A-Za-z0-9_-]+", "_", str(keyword or "report"))[:28].strip("_") or "report"
    out_path = os.path.join(output_dir, f"report_{plat}_{safe_kw}_{ts}.pdf")
    return run_coro_sync(_html_to_pdf_playwright(html_doc, out_path, keyword, now_str))
