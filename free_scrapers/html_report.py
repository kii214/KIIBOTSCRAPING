# -*- coding: utf-8 -*-
"""
Modern Executive Intelligence PDF Report Engine (HTML/CSS -> PDF via Playwright).
Generates data-driven, visually crisp multi-section reports with:
  - Executive KPI cards computed directly from crawled data
  - Embedded high-DPI charts (Top Authors/Sources, Activity Timeline, Top Keywords)
  - Data-grounded AI insights (or statistical insights when Gemini is offline)
  - Ranked Top 10 Posts/Articles table with clickable source links
  - Clean A4 print pagination, running header/footer, Unicode/Indonesian/emoji support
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


def _detect_platform(df: pd.DataFrame) -> str:
    cols = set(df.columns)
    if "video_url" in cols or "URL Video" in cols or "play_count" in cols or "music_name" in cols:
        return "tiktok"
    if "post_url" in cols or "URL Post" in cols or ("caption" in cols and "keyword_source" not in cols):
        return "instagram"
    if "keyword_source" in cols or "URL Tweet" in cols or "retweets" in cols or "Retweet" in cols:
        return "twitter"
    return "news"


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
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _build_charts_b64(clean_df: pd.DataFrame, plat: str) -> dict[str, str]:
    charts: dict[str, str] = {}
    plt.rcParams.update({"font.family": "DejaVu Sans", "axes.edgecolor": "#E2E8F0", "axes.linewidth": 0.8})

    # 1. Top 8 Authors / Sources
    src_col = "sumber" if plat == "news" else "username"
    if src_col in clean_df.columns and not clean_df.empty:
        vc = clean_df[src_col].astype(str)
        vc = vc[~vc.str.lower().isin({"-", "unknown", "none", "nan"})].value_counts().head(8)
        if not vc.empty:
            fig, ax = plt.subplots(figsize=(6.4, 3.2))
            labels = [lbl[:24] for lbl in vc.index[::-1]]
            vals = vc.values[::-1]
            bars = ax.barh(labels, vals, color="#2563EB", height=0.62)
            ax.bar_label(bars, padding=4, fontsize=8, color="#1E293B", fontweight="bold")
            ax.set_title("Top Akun / Sumber Teraktif", fontsize=10, fontweight="bold", color="#0F172A", loc="left", pad=8)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.grid(axis="x", linestyle="--", alpha=0.35, color="#94A3B8")
            ax.tick_params(axis="both", labelsize=8, colors="#334155")
            charts["top_sources"] = _fig_to_b64(fig)

    # 2. Activity Timeline
    date_col = "tanggal" if "tanggal" in clean_df.columns else ("date" if "date" in clean_df.columns else "")
    if date_col and not clean_df.empty:
        ds = clean_df[date_col].astype(str).str[:10]
        ds = ds[ds.str.match(r"^\d{4}-\d{2}-\d{2}$")]
        if ds.nunique() >= 2:
            ts = ds.value_counts().sort_index().tail(14)
            fig, ax = plt.subplots(figsize=(6.4, 2.9))
            ax.plot(range(len(ts)), ts.values, marker="o", linewidth=2.2, color="#0EA5E9", markersize=5)
            ax.fill_between(range(len(ts)), ts.values, color="#0EA5E9", alpha=0.14)
            ax.set_xticks(range(len(ts)))
            ax.set_xticklabels([d[5:] for d in ts.index], rotation=30, ha="right", fontsize=7.5, color="#334155")
            ax.set_title("Tren Volume Data per Tanggal", fontsize=10, fontweight="bold", color="#0F172A", loc="left", pad=8)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.grid(axis="y", linestyle="--", alpha=0.35, color="#94A3B8")
            ax.tick_params(axis="y", labelsize=8, colors="#334155")
            charts["timeline"] = _fig_to_b64(fig)

    # 3. Top Keywords
    text_col = "judul" if plat == "news" else ("caption" if plat == "instagram" else "content")
    if text_col in clean_df.columns and not clean_df.empty:
        kws = _extract_top_keywords(clean_df[text_col].astype(str).tolist(), top_n=10)
        if kws:
            fig, ax = plt.subplots(figsize=(6.4, 3.0))
            words = [k[0] for k in kws[::-1]]
            counts = [k[1] for k in kws[::-1]]
            bars = ax.barh(words, counts, color="#0F766E", height=0.62)
            ax.bar_label(bars, padding=4, fontsize=8, color="#1E293B", fontweight="bold")
            ax.set_title("Kata Kunci Paling Sering Muncul", fontsize=10, fontweight="bold", color="#0F172A", loc="left", pad=8)
            ax.spines["top"].set_visible(False)
            ax.spines["right"].set_visible(False)
            ax.grid(axis="x", linestyle="--", alpha=0.35, color="#94A3B8")
            ax.tick_params(axis="both", labelsize=8, colors="#334155")
            charts["keywords"] = _fig_to_b64(fig)

    return charts


def _compute_kpis(clean_df: pd.DataFrame, plat: str) -> dict[str, Any]:
    total = len(clean_df)
    src_col = "sumber" if plat == "news" else "username"
    uniq_sources = 0
    if src_col in clean_df.columns and total > 0:
        s = clean_df[src_col].astype(str)
        uniq_sources = int(s[~s.str.lower().isin({"-", "unknown", "none", "nan"})].nunique())

    date_col = "tanggal" if "tanggal" in clean_df.columns else ("date" if "date" in clean_df.columns else "")
    date_range = "-"
    if date_col and total > 0:
        valid_dates = sorted(d for d in clean_df[date_col].astype(str).str[:10] if re.match(r"^\d{4}-\d{2}-\d{2}$", d))
        if valid_dates:
            date_range = f"{valid_dates[0]} s/d {valid_dates[-1]}"

    total_eng = int(_clean_int(clean_df["engagement"]).sum()) if "engagement" in clean_df.columns else 0
    total_views = 0
    for vc in ("play_count", "views"):
        if vc in clean_df.columns:
            total_views = int(_clean_int(clean_df[vc]).sum())
            break
    avg_eng = round(total_eng / total, 1) if total > 0 else 0

    return {
        "total": total,
        "uniq_sources": uniq_sources,
        "date_range": date_range,
        "total_eng": total_eng,
        "total_views": total_views,
        "avg_eng": avg_eng,
    }


def _build_top_rows_html(clean_df: pd.DataFrame, plat: str, limit: int = 10) -> str:
    if clean_df.empty:
        return "<tr><td colspan='5' style='text-align:center;color:#64748B;'>Tidak ada data.</td></tr>"

    rows_html = []
    for idx, r in clean_df.head(limit).iterrows():
        if plat == "news":
            date_v = str(r.get("tanggal", "-"))[:10]
            src_v = str(r.get("sumber", "-"))
            txt_v = str(r.get("judul", "-"))[:140]
            url_v = str(r.get("link", ""))
            metric_v = "-"
        elif plat == "tiktok":
            date_v = str(r.get("date", "-"))[:10]
            src_v = "@" + str(r.get("username", "unknown")).lstrip("@")
            txt_v = str(r.get("content", "-"))[:140]
            url_v = str(r.get("video_url", ""))
            metric_v = f"{int(r.get('engagement', 0)):,} eng<br><span class='muted'>{int(r.get('play_count', 0)):,} views</span>"
        elif plat == "instagram":
            date_v = str(r.get("date", "-"))[:10]
            src_v = "@" + str(r.get("username", "unknown")).lstrip("@")
            txt_v = str(r.get("caption", "-"))[:140]
            url_v = str(r.get("post_url", ""))
            metric_v = f"{int(r.get('engagement', 0)):,} eng<br><span class='muted'>{int(r.get('like_count', 0)):,} likes</span>"
        else:
            date_v = str(r.get("date", "-"))[:10]
            src_v = "@" + str(r.get("username", "unknown")).lstrip("@")
            txt_v = str(r.get("content", "-"))[:140]
            url_v = str(r.get("url", ""))
            metric_v = f"{int(r.get('engagement', 0)):,} eng<br><span class='muted'>{int(r.get('views', 0)):,} views</span>"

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
) -> str:
    kpis = _compute_kpis(clean_df, plat)
    now_str = dt.datetime.now(WIB).strftime("%d %b %Y, %H:%M WIB")
    plat_label = {"news": "BERITA / MEDIA", "tiktok": "TIKTOK", "instagram": "INSTAGRAM", "twitter": "TWITTER / X"}.get(plat, plat.upper())
    is_premium = str(tier).lower() == "premium"
    badge = "STRICTLY CONFIDENTIAL" if is_premium else "EXECUTIVE SUMMARY"

    text_col = "judul" if plat == "news" else ("caption" if plat == "instagram" else "content")
    top_kws = _extract_top_keywords(clean_df[text_col].astype(str).tolist(), top_n=8) if text_col in clean_df.columns else []
    kw_chips = " ".join(f"<span class='chip'>#{html.escape(w)} ({c})</span>" for w, c in top_kws) or "<span class='muted'>-</span>"

    # Build grounded insights section
    insights_html = ""
    if isinstance(ai_insights, dict) and ai_insights:
        threat = str(ai_insights.get("threat_level", "")).strip()
        if threat:
            insights_html += f"<div class='threat'>Status Isu: <strong>{html.escape(threat)}</strong></div>"
        for key, title in [
            ("exec_summary", "Ringkasan Eksekutif"),
            ("chronology", "Kronologi & Dinamika Isu"),
            ("sentiment_analysis", "Analisis Sentimen Publik"),
            ("narrative_vectors", "Aktor & Vektor Narasi"),
            ("discourse_evaluation", "Evaluasi Argumen & Fakta"),
            ("actor_media_analysis", "Analisis Aktor / Media Dominan"),
            ("risk_identification", "Identifikasi Risiko"),
            ("predictive_trend", "Prediksi Tren 24–72 Jam"),
            ("tactical_playbook", "Rekomendasi Taktis & Mitigasi"),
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
        top_src = (
            clean_df["sumber" if plat == "news" else "username"].astype(str).value_counts().head(3).to_dict()
            if ("sumber" if plat == "news" else "username") in clean_df.columns
            else {}
        )
        top_src_txt = ", ".join(f"{k} ({v} data)" for k, v in top_src.items()) or "-"
        insights_html = (
            f"<div class='insight-card'><h3>Ringkasan Berbasis Data Crawl</h3>"
            f"<p>Analisis otomatis terhadap <strong>{kpis['total']:,}</strong> entri data unik untuk target "
            f"<strong>{html.escape(keyword)}</strong> pada platform <strong>{plat_label}</strong> "
            f"(rentang waktu: <strong>{html.escape(kpis['date_range'])}</strong>). "
            f"Total interaksi tercatat sebesar <strong>{kpis['total_eng']:,}</strong> dengan rata-rata "
            f"<strong>{kpis['avg_eng']:,}</strong> interaksi per konten dari <strong>{kpis['uniq_sources']:,}</strong> akun/sumber unik. "
            f"Kontributor paling aktif: {html.escape(top_src_txt)}.</p></div>"
        )

    def _chart_block(key: str, cls: str = "chart-box") -> str:
        if key not in charts:
            return ""
        return f"<div class='{cls}'><img src='data:image/png;base64,{charts[key]}' /></div>"

    eng_card = (
        f"<div class='kpi'><div class='kpi-label'>Total Engagement</div><div class='kpi-val'>{kpis['total_eng']:,}</div></div>"
        f"<div class='kpi'><div class='kpi-label'>Total Views</div><div class='kpi-val'>{kpis['total_views']:,}</div></div>"
        if plat != "news"
        else f"<div class='kpi'><div class='kpi-label'>Rentang Tanggal</div><div class='kpi-val sm'>{html.escape(kpis['date_range'])}</div></div>"
             f"<div class='kpi'><div class='kpi-label'>Top Keyword</div><div class='kpi-val sm'>{html.escape(top_kws[0][0] if top_kws else '-')}</div></div>"
    )

    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8" />
<style>
  @page {{ size: A4; margin: 14mm 12mm 16mm 12mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: 'Segoe UI', Arial, sans-serif; color: #1E293B; margin: 0; font-size: 9.5pt; line-height: 1.48; }}
  .hero {{ background: linear-gradient(135deg, #0F172A 0%, #1E3A8A 100%); color: #FFFFFF; padding: 20px 24px; border-radius: 10px; margin-bottom: 14px; }}
  .hero-top {{ display: flex; justify-content: space-between; align-items: center; margin-bottom: 8px; }}
  .badge {{ background: #F59E0B; color: #0F172A; font-weight: 700; font-size: 7.5pt; padding: 3px 9px; border-radius: 99px; letter-spacing: 0.6px; }}
  .meta {{ font-size: 8pt; color: #CBD5E1; }}
  .hero h1 {{ margin: 4px 0 2px; font-size: 18pt; letter-spacing: -0.3px; }}
  .hero .sub {{ font-size: 10pt; color: #E2E8F0; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }}
  .kpi {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-top: 3px solid #2563EB; border-radius: 8px; padding: 10px 12px; }}
  .kpi-label {{ font-size: 7.5pt; color: #64748B; text-transform: uppercase; letter-spacing: 0.4px; }}
  .kpi-val {{ font-size: 15pt; font-weight: 700; color: #0F172A; margin-top: 2px; }}
  .kpi-val.sm {{ font-size: 10.5pt; padding-top: 4px; }}
  .section-title {{ font-size: 11.5pt; font-weight: 700; color: #0F172A; border-bottom: 2px solid #2563EB; padding-bottom: 4px; margin: 14px 0 8px; }}
  .chips {{ margin-bottom: 12px; }}
  .chip {{ display: inline-block; background: #EFF6FF; color: #1D4ED8; border: 1px solid #BFDBFE; border-radius: 99px; padding: 2px 9px; margin: 2px 3px 2px 0; font-size: 8pt; font-weight: 600; }}
  .chart-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 12px; }}
  .chart-box {{ border: 1px solid #E2E8F0; border-radius: 8px; padding: 6px; background: #FFFFFF; break-inside: avoid; }}
  .chart-box img {{ width: 100%; height: auto; display: block; }}
  .chart-full {{ border: 1px solid #E2E8F0; border-radius: 8px; padding: 6px; background: #FFFFFF; margin-bottom: 12px; break-inside: avoid; }}
  .chart-full img {{ width: 100%; height: auto; display: block; }}
  .threat {{ background: #FEF2F2; border-left: 4px solid #DC2626; color: #991B1B; padding: 8px 12px; border-radius: 6px; margin-bottom: 10px; font-size: 9.5pt; }}
  .insight-card {{ background: #F8FAFC; border: 1px solid #E2E8F0; border-left: 4px solid #1E3A8A; border-radius: 6px; padding: 10px 14px; margin-bottom: 8px; break-inside: avoid; }}
  .insight-card h3 {{ margin: 0 0 4px; font-size: 10pt; color: #0F172A; }}
  .insight-card p {{ margin: 0; color: #334155; }}
  .insight-card ul {{ margin: 4px 0 0 16px; padding: 0; color: #334155; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 8pt; margin-top: 6px; }}
  th {{ background: #0F172A; color: #FFFFFF; text-align: left; padding: 6px 7px; font-weight: 600; }}
  td {{ border-bottom: 1px solid #E2E8F0; padding: 6px 7px; vertical-align: top; color: #1E293B; }}
  tr:nth-child(even) td {{ background: #F8FAFC; }}
  .num {{ text-align: right; white-space: nowrap; }}
  .center {{ text-align: center; }}
  .nowrap {{ white-space: nowrap; }}
  .src {{ color: #2563EB; font-weight: 600; font-size: 7.5pt; }}
  .muted {{ color: #64748B; font-size: 7.2pt; }}
  .link {{ color: #1D4ED8; text-decoration: none; font-weight: 600; }}
  .footer {{ margin-top: 16px; padding-top: 6px; border-top: 1px solid #CBD5E1; font-size: 7.5pt; color: #64748B; display: flex; justify-content: space-between; }}
</style>
</head>
<body>
  <div class="hero">
    <div class="hero-top">
      <span class="badge">{badge}</span>
      <span class="meta">{html.escape(plat_label)} &bull; {html.escape(now_str)}</span>
    </div>
    <h1>KIIBOT Intelligence Report</h1>
    <div class="sub">Target Analisis: <strong>{html.escape(keyword or '-')}</strong> &nbsp;|&nbsp; Periode Data: {html.escape(kpis['date_range'])}</div>
  </div>

  <div class="kpi-grid">
    <div class="kpi"><div class="kpi-label">Total Data Unik</div><div class="kpi-val">{kpis['total']:,}</div></div>
    <div class="kpi"><div class="kpi-label">Akun / Sumber Unik</div><div class="kpi-val">{kpis['uniq_sources']:,}</div></div>
    {eng_card}
  </div>

  <div class="section-title">1. Kata Kunci Dominan</div>
  <div class="chips">{kw_chips}</div>

  <div class="section-title">2. Visualisasi Data Crawl</div>
  <div class="chart-grid">
    {_chart_block('top_sources')}
    {_chart_block('keywords')}
  </div>
  {_chart_block('timeline', 'chart-full')}

  <div class="section-title">3. Analisis &amp; Insight Eksekutif</div>
  {insights_html}

  <div class="section-title">4. Top 10 Konten / Berita Teratas</div>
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
      {_build_top_rows_html(clean_df, plat, limit=10)}
    </tbody>
  </table>

  <div class="footer">
    <span>KIIBOT Intelligence Platform &mdash; Automated Data Report</span>
    <span>{kpis['total']:,} records analyzed &bull; {html.escape(now_str)}</span>
  </div>
</body>
</html>"""


async def _html_to_pdf_playwright(html_content: str, output_path: str) -> str:
    from playwright.async_api import async_playwright

    Path(output_path).parent.mkdir(parents=True, exist_ok=True)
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
                margin={"top": "10mm", "right": "10mm", "bottom": "12mm", "left": "10mm"},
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
    """Render modern A4 executive PDF report from crawled DataFrame via Playwright."""
    plat = (platform or "").lower().strip() or _detect_platform(df)
    clean_df = clean_and_structure_df(df, plat)
    charts = _build_charts_b64(clean_df, plat)
    html_doc = _render_html(clean_df, plat, keyword, tier, ai_insights, charts)
    ts = dt.datetime.now(WIB).strftime("%Y%m%d_%H%M%S")
    safe_kw = re.sub(r"[^A-Za-z0-9_-]+", "_", str(keyword or "report"))[:28].strip("_") or "report"
    out_path = os.path.join(output_dir, f"report_{plat}_{safe_kw}_{ts}.pdf")
    return run_coro_sync(_html_to_pdf_playwright(html_doc, out_path))
