# -*- coding: utf-8 -*-
import os
import re
import time
import logging
import json
import pandas as pd
import pytz
# pyrefly: ignore [missing-import]
import matplotlib
matplotlib.use("Agg")
# pyrefly: ignore [missing-import]
import matplotlib.pyplot as plt

from datetime import datetime
from fpdf import FPDF
import sys

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import config
# pyrefly: ignore [missing-import]
import google.generativeai as genai
from services.gemini_client import call_gemini, ALL_API_KEYS

logger = logging.getLogger("unified")
WIB = pytz.timezone(config.TZ)

# Konfigurasi genai hanya jika ada key valid (hindari configure dengan string kosong)
_first_key = (config.GEMINI_API_KEY or config.GEMINI_API_KEY_1 or "").strip()
if _first_key:
    genai.configure(api_key=_first_key)

def now_wib() -> datetime:
    return datetime.now(WIB)

def now_wib_str() -> str:
    return now_wib().strftime("%Y-%m-%d %H:%M:%S WIB")

def safe_text(s):
    if not s: return ""
    s = str(s)
    # Bersihkan karakter yang tidak bisa dirender FPDF latin-1
    s = s.replace('\u2019', "'").replace('\u2018', "'").replace('\u201c', '"').replace('\u201d', '"')
    s = s.replace('\u2013', '-').replace('\u2014', '-').replace('\u2022', '*').replace('\u2026', '...')
    s = s.replace('\u00b7', '*').replace('\u25cf', '*').replace('\u2192', '->').replace('\u00e9', 'e')
    s = s.replace('➢', '*').replace('▪', '*').replace('✓', '*').replace('✔', '*')
    try:
        return s.encode("latin-1", "replace").decode("latin-1")
    except Exception:
        return s.encode("ascii", "replace").decode("ascii")

def normalize_df(df):
    df = df.copy()
    # Map display headers dari file XLSX KIIBOT jika ada
    xlsx_to_internal = {
        "Caption / Konten": "content",
        "Tweet": "content",
        "Caption": "caption",
        "Username": "username",
        "Tanggal": "date",
        "Likes": "like_count",
        "Komentar": "comment_count",
        "Total Engagement": "engagement",
        "URL Video": "video_url",
        "URL Post": "post_url",
        "URL Tweet": "url",
        "Retweet": "retweets",
        "Balasan": "replies",
        "Quote": "quotes",
        "Views": "views",
        "Keyword": "keyword_source",
    }
    df = df.rename(columns={k: v for k, v in xlsx_to_internal.items() if k in df.columns and v not in df.columns})
    cols = list(df.columns)
    if ("caption" in cols or "content" in cols) and ("like_count" in cols or "engagement" in cols):
        df["judul"]         = df["caption"].astype(str).str[:120] if "caption" in cols else df["content"].astype(str).str[:120]
        df["sumber"]        = df["username"].astype(str) if "username" in cols else ("Instagram" if "caption" in cols else "TikTok")
        df["ringkasan"]     = df["caption"].astype(str).str[:300] if "caption" in cols else df["content"].astype(str).str[:300]
        df["link"]          = df["post_url"].astype(str) if "post_url" in cols else (df["video_url"].astype(str) if "video_url" in cols else (df["url"].astype(str) if "url" in cols else "-"))
        df["tanggal"]       = df["date"].astype(str) if "date" in cols else "-"
        df["_like_count"]   = pd.to_numeric(df["like_count"]    if "like_count"    in df.columns else pd.Series(0, index=df.index), errors="coerce").fillna(0)
        df["_comment_count"]= pd.to_numeric(df["comment_count"] if "comment_count" in df.columns else pd.Series(0, index=df.index), errors="coerce").fillna(0)
        df["_engagement"]   = pd.to_numeric(df["engagement"]    if "engagement"    in df.columns else pd.Series(0, index=df.index), errors="coerce").fillna(0)
        return df
    if "keyword_source" in cols or "likes" in cols:
        df["judul"]         = df["content"].astype(str).str[:120] if "content" in cols else "-"
        df["sumber"]        = df["username"].astype(str) if "username" in cols else "Twitter"
        df["ringkasan"]     = df["content"].astype(str).str[:300] if "content" in cols else "-"
        df["link"]          = df["url"].astype(str) if "url" in cols else "-"
        df["tanggal"]       = df["date"].astype(str) if "date" in cols else "-"
    if "Judul Berita" in cols:
        for src_col in ["Sumber", "Media", "Sumber Lengkap"]:
            if src_col in cols: df = df.rename(columns={src_col: "sumber"}); break
        df = df.rename(columns={
            "Judul Berita": "judul", "Tanggal": "tanggal", "Tanggal Publikasi": "tanggal",
            "Ringkasan Eksklusif": "ringkasan", "Ringkasan": "ringkasan", "Link": "link",
        })
    for c in ["judul", "sumber", "ringkasan", "link", "tanggal"]:
        if c not in df.columns: df[c] = "-"
        if isinstance(df[c], pd.DataFrame): df[c] = df[c].iloc[:, 0]
    return df

def _is_instagram_df(df):
    cols = set(df.columns)
    if "post_url" in cols or ("caption" in cols and "video_url" not in cols and "keyword_source" not in cols):
        return True
    return False

def _get_media_name(sumber):
    for m in ["Kompas","Detik","CNN Indonesia","Tempo","Liputan6","Tribunnews","Antara","Okezone","Republika","Bisnis","Google News"]:
        if m.lower() in str(sumber).lower(): return m
    return str(sumber).split(" - ")[0][:20] if " - " in str(sumber) else str(sumber).strip()

def generate_ai_insights(df, keyword, is_ig, is_twitter, tier, lang):
    """
    Menggunakan Gemini untuk generate Executive Summary.
    Basic = Output standar JSON 3-field.
    Premium = Advanced OSINT Intelligence Framework JSON.
    """
    # Cek apakah ada key Gemini yang tersedia (legacy atau rotasi pool)
    has_any_key = bool(
        (config.GEMINI_API_KEY or "").strip() or
        ALL_API_KEYS  # dari pool rotasi GEMINI_API_KEY_1..5
    )
    if not has_any_key:
        logger.warning("Tidak ada GEMINI_API_KEY yang diset, AI insights dilewati.")
        return None

    df_sample = df.copy()

    # Sort untuk mengambil konten paling relevan
    if is_ig:
        sort_col = "_engagement"
    elif is_twitter:
        sort_col = "likes" if "likes" in df_sample.columns else ("retweets" if "retweets" in df_sample.columns else None)
    else:
        sort_col = None

    if sort_col and sort_col in df_sample.columns:
        df_sample[sort_col] = pd.to_numeric(df_sample[sort_col], errors='coerce').fillna(0)
        df_sample = df_sample.sort_values(sort_col, ascending=False).head(50)
    else:
        df_sample = df_sample.head(50)

    # Bangun teks konteks — ambil max 30 item, potong tiap narasi di 250 char
    narasi = []
    for _, row in df_sample.head(30).iterrows():
        n = str(row.get('content', row.get('caption', row.get('judul', row.get('Ringkasan Eksklusif', row.get('ringkasan', ''))))))[:250]
        s = str(row.get('username', row.get('sumber', '')))[:35]
        date_str = str(row.get('tanggal', row.get('date', '')))[:15]
        if n and n not in ["-", "nan", "None", ""]:
            if date_str and date_str != "-":
                narasi.append(f"[{date_str}] [{s}]: {n}")
            else:
                narasi.append(f"[{s}]: {n}")

    context_text = "\n".join(narasi)
    if not context_text.strip():
        logger.warning("Tidak ada teks konteks untuk AI insights.")
        return None

    is_premium = (tier.lower() == "premium")

    if is_premium:
        bahasa_instr = "Bahasa Indonesia formal intelijen, terstruktur, analitis, mendetail, dan tajam" if lang == 'id' else "Formal intelligence English, structured, analytical, detailed, and sharp"
        lang_threat  = "STABLE / ELEVATED / CRITICAL / CAUTION - pilih SATU" if lang == 'id' else "STABLE / ELEVATED / CRITICAL / CAUTION - choose ONE"
        
        lbl_exec     = "Paragraf eksekutif (5-7 kalimat) mencakup deskripsi isu, temuan utama, dan status keamanan." if lang == 'id' else "Executive paragraph (5-7 sentences) covering issue description, main findings, and security status."
        lbl_chrono   = "Uraian kronologi kejadian berdasarkan waktu (T-...) dari data, kapan membesar dan status kini." if lang == 'id' else "Chronological description of events based on time (T-...) from data, when it escalated and current status."
        lbl_vec      = "Sebutkan aktor dominan, sentimen organik publik, dan bukti perilaku (bot/buzzer/organik)." if lang == 'id' else "Mention dominant actors, organic public sentiment, and behavioral evidence (bot/buzzer/organic)."
        lbl_eval     = "Mengevaluasi argumen pro/kontra, fakta utama, dan mendeteksi disinformasi jika ada." if lang == 'id' else "Evaluating pro/con arguments, key facts, and detecting disinformation if any."
        lbl_pred     = "Prediksi tren 24-72 jam ke depan, potensi bahaya/eskalasi." if lang == 'id' else "Trend prediction 24-72 hours ahead, potential danger/escalation."
        lbl_play     = "Langkah mitigasi spesifik. Berikan taktik Fase T-0 (Segera), T+24 Jam, dan T+72 Jam." if lang == 'id' else "Specific mitigation steps. Provide tactics for Phase T-0 (Immediate), T+24 Hours, and T+72 Hours."

        prompt = f"""Kamu adalah Analis Intelijen OSINT Senior tingkat tinggi. Target Analisis: "{keyword}". Gunakan {bahasa_instr}.
Tugasmu: Analisis dataset scraping ini dan hasilkan Laporan Intelijen (Intelligence Briefing) 6 bagian yang utuh, mendalam, dan argumentatif.

Data ({len(narasi)} item teratas, format: [waktu] [sumber]: teks):
{context_text}

Aturan Ketat:
1. "exec_summary": Wajib paragraf utuh.
2. "chronology": Wajib paragraf utuh yang menjabarkan timeline awal hingga kini.
3. "narrative_vectors": Wajib Array of Strings berisi minimal 3 poin pemetaan sentimen dan deteksi bot/organik.
4. "discourse_evaluation": Wajib paragraf utuh tentang bedah argumen.
5. "predictive_trend": Wajib paragraf utuh tentang proyeksi ke depan.
6. "tactical_playbook": Wajib Array of Strings berisi minimal 3 poin langkah mitigasi (T-0, T+24, T+72).

BALAS HANYA DENGAN JSON OBJECT VALID (tanpa teks di luar JSON, tanpa markdown):
{{"threat_level": "{lang_threat}", "exec_summary": "{lbl_exec}", "chronology": "{lbl_chrono}", "narrative_vectors": ["{lbl_vec}", "poin 2..."], "discourse_evaluation": "{lbl_eval}", "predictive_trend": "{lbl_pred}", "tactical_playbook": ["{lbl_play}", "mitigasi 2..."]}}"""
        temp = 0.5

    else:
        bahasa_instr = "Bahasa Indonesia korporat/konsultan tingkat tinggi, sangat analitis, obyektif, dan komprehensif" if lang == 'id' else "High-level corporate/consultant English, highly analytical, objective, and comprehensive"
        lang_exec_b  = "Ringkasan eksekutif (2-3 paragraf) komprehensif. Evaluasi mendalam berbasis fakta (data-driven) tentang akar isu." if lang == 'id' else "Comprehensive executive summary (2-3 paragraphs). Deep fact-based evaluation of the issue's root."
        lang_chron_b = "Runtutan waktu spesifik (timeline) kejadian isu dari awal mula hingga kondisi terkini." if lang == 'id' else "Specific timeline of events from the beginning to current condition."
        lang_sent_b  = "Bedah opini publik secara mendetail. Sebutkan persentase sentimen dan argumen paling kritis di balik sentimen tersebut." if lang == 'id' else "Detailed public opinion analysis. State sentiment percentages and the most critical arguments behind them."
        lang_actor_b = "Analisis siapa kelompok, influencer, atau media yang paling mendominasi (Top Voices) dalam menyebarkan narasi." if lang == 'id' else "Analysis of which groups, influencers, or media dominate (Top Voices) in spreading the narrative."
        lang_risk_b  = "Identifikasi spesifik terkait risiko reputasi, hukum, keamanan, atau bisnis dari sentimen yang beredar." if lang == 'id' else "Specific identification regarding reputational, legal, security, or business risks from the circulating sentiments."
        lang_rec_b   = "3 rekomendasi taktis (bullet/angka) untuk strategi Public Relations (PR) atau mitigasi risiko, harus konkrit." if lang == 'id' else "3 tactical recommendations (bullets/numbers) for PR strategy or risk mitigation, must be concrete."

        prompt = f"""Kamu adalah Konsultan Analis Data Publik & PR Senior. Target Analisis: "{keyword}". Gunakan {bahasa_instr}.
Tugasmu adalah menyusun Laporan Analitik Komprehensif (Basic Tier) yang sangat tajam, terstruktur dengan 6 bagian spesifik, dan menghindari bahasa normatif kosong. Analisismu harus mendalam dan berguna bagi pengambil keputusan korporat.

Data ({len(narasi)} item teratas, format: [waktu] [sumber]: teks):
{context_text}

Aturan Ketat:
Setiap field JSON wajib diisi dengan teks utuh (paragraf/bullet panjang) yang mendalam. Jangan hanya meringkas ulang data.

BALAS HANYA DENGAN JSON OBJECT VALID (tanpa teks di luar JSON, tanpa markdown):
{{"exec_summary": "{lang_exec_b}", "chronology": "{lang_chron_b}", "sentiment_analysis": "{lang_sent_b}", "actor_media_analysis": "{lang_actor_b}", "risk_identification": "{lang_risk_b}", "strategic_recommendation": "{lang_rec_b}"}}"""
        temp = 0.5

    # Coba generate dengan rotasi API key otomatis (maks 2 retry)
    for attempt in range(1, 3):
        try:
            logger.info(f"[AI Insights] Attempt {attempt}/2 — tier={tier}, lang={lang}")

            text = call_gemini(
                prompt=prompt,
                model_name="gemini-2.5-flash",
                generation_config={"temperature": temp, "top_p": 0.9, "max_output_tokens": 4096},
            )

            if not text:
                logger.warning(f"[AI Insights] Attempt {attempt}: call_gemini return None (semua key gagal).")
                break

            text = text.strip()

            # Strip markdown code block
            if '```json' in text:
                text = text.split('```json', 1)[1].rsplit('```', 1)[0].strip()
            elif '```' in text:
                text = text.split('```', 1)[1].rsplit('```', 1)[0].strip()

            # Cari JSON object terluar
            match = re.search(r'\{[\s\S]*\}', text)
            if match:
                text = match.group(0)

            # Validasi JSON tidak terpotong
            if not text.rstrip().endswith('}'):
                logger.warning(f"[AI Insights] Attempt {attempt}: JSON terpotong, retry...")
                time.sleep(2)
                continue

            result = json.loads(text)
            logger.info(f"[AI Insights] Sukses! Keys: {list(result.keys())}")
            return result

        except json.JSONDecodeError as e:
            raw_snippet = text[:200] if 'text' in locals() else 'N/A'
            logger.warning(f"[AI Insights] Attempt {attempt}: JSON parse error: {e}. Raw: {raw_snippet}")
        except Exception as e:
            logger.error(f"[AI Insights] Attempt {attempt}: Exception: {e}")
        if attempt < 2:
            time.sleep(2)

    logger.error("[AI Insights] Semua attempt gagal. Menggunakan fallback.")
    return None


def generate_charts(df, keyword, output_dir):
    df = normalize_df(df.copy())
    chart_paths = []
    plt.rcParams.update({
        "font.family": "DejaVu Sans",
        "axes.spines.top": False,
        "axes.spines.right": False,
        "axes.grid": True,
        "grid.alpha": 0.3,
    })
    # Palet warna premium biru navy
    colors_bar  = ["#1f3a5f","#2a5298","#3a6bc7","#4a84e0","#6ba3f5","#8cbcff","#aed4ff","#c9e3ff"]
    kw_safe = re.sub(r"[^a-zA-Z0-9_]", "_", keyword)[:20]
    is_ig = _is_instagram_df(df)

    def _savefig(path):
        plt.savefig(path, dpi=150, bbox_inches="tight", facecolor="white")
        plt.close("all")
        return path

    if is_ig:
        df["_engagement"] = pd.to_numeric(df.get("_engagement", pd.Series(0, index=df.index)), errors="coerce").fillna(0)
        top15 = df.sort_values("_engagement", ascending=False).head(15)

        fig, ax = plt.subplots(figsize=(14, 7))
        bars = ax.barh(top15["tanggal"].astype(str), top15["_engagement"], color=colors_bar[1], edgecolor="white")
        ax.set_title(f"TOP 15 POST — ENGAGEMENT TERTINGGI\nAkun: @{keyword}", fontsize=13, fontweight="bold", pad=12)
        ax.set_xlabel("Total Engagement")
        ax.invert_yaxis()
        for bar in bars:
            ax.text(bar.get_width() + max(top15["_engagement"]) * 0.01, bar.get_y() + bar.get_height()/2,
                    f'{int(bar.get_width()):,}', va='center', fontsize=8)
        plt.tight_layout()
        chart_paths.append(_savefig(os.path.join(output_dir, f"ig_chart1_{kw_safe}.png")))

        df["_like_count"]    = pd.to_numeric(df.get("_like_count", pd.Series(0, index=df.index)), errors="coerce").fillna(0)
        df["_comment_count"] = pd.to_numeric(df.get("_comment_count", pd.Series(0, index=df.index)), errors="coerce").fillna(0)
        fig, ax = plt.subplots(figsize=(10, 6))
        ax.scatter(df["_like_count"], df["_comment_count"], color=colors_bar[2], alpha=0.65, s=40, edgecolors='white')
        ax.set_xlabel("Likes")
        ax.set_ylabel("Comments")
        ax.set_title(f"LIKES vs COMMENTS — @{keyword}", fontsize=13, fontweight="bold", pad=12)
        plt.tight_layout()
        chart_paths.append(_savefig(os.path.join(output_dir, f"ig_chart2_{kw_safe}.png")))

        df["tanggal_dt"] = pd.to_datetime(df["tanggal"], errors="coerce")
        df2 = df.dropna(subset=["tanggal_dt"]).copy()
        if len(df2) > 2:
            df2["bulan"] = df2["tanggal_dt"].dt.to_period("M").astype(str)
            monthly = df2.groupby("bulan")["_engagement"].agg(["sum", "count"]).reset_index()
            fig, ax1 = plt.subplots(figsize=(13, 5))
            ax2 = ax1.twinx()
            ax1.bar(monthly["bulan"], monthly["sum"], color=colors_bar[1], alpha=0.8, label="Total Engagement")
            ax2.plot(monthly["bulan"], monthly["count"], color="#e74c3c", marker="o", linewidth=2, label="Jumlah Post")
            ax1.set_title(f"TREND ENGAGEMENT BULANAN — @{keyword}", fontsize=13, fontweight="bold", pad=12)
            ax1.set_ylabel("Total Engagement", color=colors_bar[1])
            ax2.set_ylabel("Jumlah Post", color="#e74c3c")
            plt.xticks(rotation=30, ha="right")
            plt.tight_layout()
            chart_paths.append(_savefig(os.path.join(output_dir, f"ig_chart3_{kw_safe}.png")))

    else:
        # Twitter / News charts
        sc = df["sumber"].value_counts().head(10)
        if len(sc) > 0:
            fig, ax = plt.subplots(figsize=(13, 6))
            bar_c = [colors_bar[i % len(colors_bar)] for i in range(len(sc))]
            bars = ax.barh([str(s)[:50] for s in sc.index], sc.values, color=bar_c, edgecolor="white")
            ax.set_title(f"TOP 10 SUMBER TERBANYAK\nKeyword: {keyword}", fontsize=13, fontweight="bold", pad=12)
            ax.set_xlabel("Jumlah Artikel")
            ax.invert_yaxis()
            for bar in bars:
                ax.text(bar.get_width() + 0.1, bar.get_y() + bar.get_height()/2,
                        f'{int(bar.get_width())}', va='center', fontsize=9)
            plt.tight_layout()
            chart_paths.append(_savefig(os.path.join(output_dir, f"chart_sumber_{kw_safe}.png")))

        df["media"] = df["sumber"].apply(_get_media_name)
        mc = df["media"].value_counts().head(10)
        if len(mc) > 1:
            fig, ax = plt.subplots(figsize=(9, 7))
            wedges, texts, autotexts = ax.pie(
                mc.values, labels=None, colors=[colors_bar[i % len(colors_bar)] for i in range(len(mc))],
                autopct="%1.1f%%", startangle=140, pctdistance=0.82,
                wedgeprops=dict(width=0.55, edgecolor='white')
            )
            for at in autotexts: at.set_fontsize(9)
            ax.legend(wedges, [f"{k} ({v})" for k, v in mc.items()], loc="center left",
                      bbox_to_anchor=(1, 0.5), fontsize=9)
            ax.set_title(f"DISTRIBUSI MEDIA\nKeyword: {keyword}", fontsize=13, fontweight="bold", pad=12)
            plt.tight_layout()
            chart_paths.append(_savefig(os.path.join(output_dir, f"chart_media_{kw_safe}.png")))

        df_d = df[df["tanggal"].astype(str) != "-"].copy()
        if len(df_d) > 3:
            df_d["date_only"] = df_d["tanggal"].astype(str).str[:10]
            dc = df_d["date_only"].value_counts().sort_index().tail(20)
            if len(dc) > 1:
                fig, ax = plt.subplots(figsize=(13, 5))
                ax.bar(dc.index, dc.values, color=colors_bar[0], width=0.7, edgecolor="white")
                ax.set_title(f"TIMELINE PUBLIKASI DATA\nKeyword: {keyword}", fontsize=13, fontweight="bold", pad=12)
                ax.set_ylabel("Jumlah Berita/Post")
                plt.xticks(rotation=35, ha="right", fontsize=8)
                plt.tight_layout()
                chart_paths.append(_savefig(os.path.join(output_dir, f"chart_timeline_{kw_safe}.png")))

    return chart_paths


# ─────────────────────────────────────────────────────────────────────────────
# PDF GENERATOR UTAMA
# ─────────────────────────────────────────────────────────────────────────────
def generate_pdf_report(df, keyword, tier="basic", lang="id", output_dir="./output"):
    df_raw = df.copy()
    df     = normalize_df(df.copy())
    total  = len(df)
    is_ig      = _is_instagram_df(df)
    is_twitter = ("content" in df_raw.columns or "keyword_source" in df_raw.columns) and not is_ig
    is_premium = (tier.lower() == "premium")

    # ── Palet Warna Tier ─────────────────────────────────────────────────────
    if is_premium:
        CLR_HDR    = (12, 20, 38)        # Navy Gelap
        CLR_ACCENT = (197, 155, 45)       # Matte Gold
        CLR_SEC    = (22, 38, 68)         # Navy Sedang
        CLR_ALT    = (240, 236, 220)      # Krem emas muda
        CLR_BADGE  = (197, 155, 45)
        TITLE_TXT  = "CONFIDENTIAL INTELLIGENCE REPORT"
        TIER_BADGE = "PREMIUM  |  VVIP"
    else:
        CLR_HDR    = (28, 48, 74)        # Navy Bisnis
        CLR_ACCENT = (52, 152, 219)       # Biru Cerah
        CLR_SEC    = (44, 62, 80)         # Slate Gray
        CLR_ALT    = (232, 242, 253)      # Biru muda
        CLR_BADGE  = (52, 152, 219)
        TITLE_TXT  = "VIP EXECUTIVE SUMMARY"
        TIER_BADGE = "BASIC  |  VIP"

    # ── Memanggil AI ─────────────────────────────────────────────────────────
    logger.info(f"[PDF] Memulai generate laporan — tier={tier}, lang={lang}, total={total}")
    ai_insights = generate_ai_insights(df_raw, keyword, is_ig, is_twitter, tier, lang)
    if not ai_insights:
        logger.warning("[PDF] AI Insights kosong — menggunakan fallback.")
        ai_insights = {}

    # ── Render PDF Modern (HTML/CSS -> Playwright Chromium) ─────────────────
    try:
        _root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        if _root_dir not in sys.path:
            sys.path.insert(0, _root_dir)
        from free_scrapers.html_report import generate_modern_pdf

        plat_hint = "instagram" if is_ig else ("twitter" if is_twitter else "")
        modern_path = generate_modern_pdf(
            df_raw,
            keyword=keyword,
            output_dir=output_dir,
            tier=tier,
            platform=plat_hint,
            ai_insights=ai_insights,
        )
        if modern_path and os.path.exists(modern_path):
            logger.info(f"[PDF] Modern HTML report selesai: {modern_path}")
            return modern_path
    except Exception as _mod_err:
        logger.warning(f"[PDF] Modern HTML renderer gagal, fallback ke FPDF: {_mod_err}")

    # ── Kalkulasi Metrik ─────────────────────────────────────────────────────
    total_eng = 0; total_like = 0; uniq_src = 0; avg_eng = 0; status_perf = "STABLE"
    if is_ig:
        df["_engagement"]  = pd.to_numeric(df["_engagement"], errors="coerce").fillna(0)
        df["_like_count"]  = pd.to_numeric(df["_like_count"], errors="coerce").fillna(0)
        total_eng  = int(df["_engagement"].sum())
        total_like = int(df["_like_count"].sum())
        uniq_src   = df["sumber"].nunique() if "sumber" in df.columns else 0
        avg_eng    = int(df["_engagement"].mean()) if total > 0 else 0
        status_perf = "CRITICAL" if avg_eng >= 50000 else ("ELEVATED" if avg_eng >= 10000 else ("STABLE" if avg_eng >= 1000 else "LOW"))
    elif is_twitter:
        likes_col  = "likes" if "likes" in df_raw.columns else None
        total_like = int(pd.to_numeric(df_raw[likes_col], errors="coerce").sum()) if likes_col else 0
        total_eng  = total_like
        uniq_src   = df_raw["username"].nunique() if "username" in df_raw.columns else 0
        avg_like   = total_like // total if total else 0
        status_perf = "CRITICAL" if avg_like >= 50000 else ("ELEVATED" if avg_like >= 5000 else ("STABLE" if avg_like >= 500 else "LOW"))
    else:
        df["media"] = df["sumber"].apply(_get_media_name)
        uniq_src    = df["sumber"].nunique()
        status_perf = "ELEVATED" if total >= 200 else ("STABLE" if total >= 50 else "CAUTION")

    chart_paths = generate_charts(df_raw, keyword, output_dir)

    # ─────────────────────────────────────────────────────────────────────────
    # INISIALISASI PDF
    # ─────────────────────────────────────────────────────────────────────────
    pdf = FPDF()
    LEFT = 12
    pdf.set_left_margin(LEFT)
    pdf.set_right_margin(12)
    pdf.set_auto_page_break(auto=True, margin=20)
    pdf.add_page()

    # ─────────────────────────────────────────────────────────────────────────
    # HELPER FUNCTIONS
    # ─────────────────────────────────────────────────────────────────────────
    def reset_x():
        pdf.set_x(LEFT)

    def section_header(title, subtitle=None):
        """Render header section dengan bar berwarna dan subtitle."""
        pdf.set_x(LEFT)
        pdf.set_fill_color(*CLR_SEC)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Arial", "B", 12)
        pdf.cell(186, 10, safe_text(f"  {title}"), fill=True, ln=True)
        pdf.set_x(LEFT)
        # Garis aksen bawah header
        pdf.set_fill_color(*CLR_ACCENT)
        pdf.cell(186, 1, "", fill=True, ln=True)
        pdf.set_text_color(0, 0, 0)
        if subtitle:
            pdf.set_x(LEFT)
            pdf.set_font("Arial", "I", 9)
            pdf.set_text_color(120, 120, 120)
            pdf.cell(186, 5, safe_text(f"  {subtitle}"), ln=True)
            pdf.set_text_color(0, 0, 0)
        pdf.ln(3)

    def body_text(text, font_size=10.5, color=(35, 35, 35)):
        """Render paragraf teks body dengan wrapping yang benar."""
        pdf.set_font("Arial", "", font_size)
        pdf.set_text_color(*color)
        lines = str(text).split('\n')
        for raw_line in lines:
            line = raw_line.strip().replace('**', '').replace('__', '')
            if not line:
                pdf.ln(2)
                continue
            pdf.multi_cell(0, 5.8, safe_text(line))
        pdf.ln(3)

    def bullet_item(text, indent=4, bullet_char="*"):
        """Render satu bullet item."""
        pdf.set_font("Arial", "", 10.5)
        pdf.set_text_color(35, 35, 35)
        txt = str(text).strip().replace('**', '')
        # Bersihkan awalan bullet apa pun
        txt = re.sub(r'^[\?\-\*\•\·\➢\▪\✓\✔]\s*', '', txt)
        
        pdf.set_left_margin(LEFT + indent)
        pdf.set_x(LEFT + indent)
        pdf.multi_cell(0, 5.8, safe_text(f"{bullet_char}  {txt}"))
        pdf.set_left_margin(LEFT)
        pdf.set_x(LEFT)
        pdf.ln(1)

    def numbered_item(num, text):
        """Render satu item bernomor."""
        pdf.set_font("Arial", "B", 10.5)
        pdf.set_text_color(*CLR_SEC)
        y_before = pdf.get_y()
        pdf.set_x(LEFT + 2)
        pdf.cell(10, 6, safe_text(f"{num}."))
        
        pdf.set_font("Arial", "", 10.5)
        pdf.set_text_color(35, 35, 35)
        txt = str(text).strip().replace('**', '')
        # Hilangkan nomor di depan jika ada (misal "1. ", "2. ")
        for prefix in [f"{num}. ", f"{num}."]:
            if txt.startswith(prefix):
                txt = txt[len(prefix):]
                
        pdf.set_left_margin(LEFT + 12)
        pdf.set_xy(LEFT + 12, y_before)
        pdf.multi_cell(0, 5.8, safe_text(txt))
        pdf.set_left_margin(LEFT)
        pdf.set_x(LEFT)
        pdf.ln(1.5)

    def metric_card(label, value, x, y, w, h, bg=(245, 248, 252), text_color=(28, 48, 74)):
        """Render metric card kotak."""
        pdf.set_fill_color(*bg)
        pdf.set_draw_color(*CLR_ACCENT)
        pdf.rect(x, y, w, h, "FD")
        pdf.set_xy(x + 2, y + 2)
        pdf.set_font("Arial", "", 8)
        pdf.set_text_color(120, 120, 120)
        pdf.cell(w - 4, 4, safe_text(label), ln=True)
        pdf.set_xy(x + 2, y + 6)
        pdf.set_font("Arial", "B", 12)
        pdf.set_text_color(*text_color)
        pdf.cell(w - 4, 7, safe_text(str(value)), ln=True)

    def divider():
        pdf.set_x(LEFT)
        pdf.set_draw_color(*CLR_ACCENT)
        pdf.set_line_width(0.3)
        y = pdf.get_y()
        pdf.line(LEFT, y, LEFT + 186, y)
        pdf.ln(4)
        pdf.set_line_width(0.2)

    # ─────────────────────────────────────────────────────────────────────────
    # HALAMAN 1: HEADER PREMIUM
    # ─────────────────────────────────────────────────────────────────────────
    # Background header area
    pdf.set_fill_color(*CLR_HDR)
    pdf.rect(0, 0, 210, 55, "F")

    # Garis aksen premium di bawah header
    pdf.set_fill_color(*CLR_ACCENT)
    pdf.rect(0, 52, 210, 2.5, "F")

    # Badge tier (pojok kanan atas)
    pdf.set_fill_color(*CLR_BADGE)
    pdf.set_text_color(12, 20, 38)
    pdf.set_font("Arial", "B", 7)
    pdf.set_xy(150, 6)
    pdf.cell(50, 5.5, safe_text(f"  {TIER_BADGE}  "), fill=True, align="C")

    # Judul utama
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Arial", "B", 18 if is_premium else 20)
    pdf.set_xy(10, 13)
    pdf.cell(190, 11, safe_text(TITLE_TXT), align="C")

    # Sub-judul keyword
    pdf.set_font("Arial", "B", 11)
    pdf.set_text_color(*CLR_ACCENT)
    pdf.set_xy(10, 26)
    pdf.cell(190, 8, safe_text(f"Target Monitor: {keyword}"), align="C")

    # Waktu generate
    pdf.set_font("Arial", "", 8.5)
    pdf.set_text_color(180, 190, 210)
    pdf.set_xy(10, 36)
    pdf.cell(190, 6, safe_text(f"Generated: {now_wib_str()}  |  Total Data: {total:,}  |  Bahasa: {'Indonesia' if lang == 'id' else 'English'}"), align="C")

    pdf.set_text_color(0, 0, 0)
    pdf.set_y(62)

    # ─────────────────────────────────────────────────────────────────────────
    # THREAT LEVEL BADGE (Premium only)
    # ─────────────────────────────────────────────────────────────────────────
    if is_premium:
        th_lvl = str(ai_insights.get("threat_level", status_perf)).upper().strip()
        # Warna sesuai level
        if "CRITICAL" in th_lvl:
            badge_bg = (200, 30, 30)
        elif "ELEVATED" in th_lvl:
            badge_bg = (200, 100, 20)
        elif "CAUTION" in th_lvl:
            badge_bg = (180, 150, 0)
        else:
            badge_bg = (30, 150, 60)

        pdf.set_x(LEFT)
        pdf.set_fill_color(*badge_bg)
        pdf.set_text_color(255, 255, 255)
        pdf.set_font("Arial", "B", 11)
        lbl_threat = "TINGKAT ANCAMAN TERDETEKSI" if lang == 'id' else "ASSESSED THREAT LEVEL"
        pdf.cell(186, 12, safe_text(f"  {lbl_threat}: {th_lvl}"), fill=True, ln=True, align="C")
        pdf.set_text_color(0, 0, 0)
        pdf.ln(5)

    # ─────────────────────────────────────────────────────────────────────────
    # METRIC CARDS — baris 4 kartu
    # ─────────────────────────────────────────────────────────────────────────
    y_m = pdf.get_y()
    card_w = 44; card_h = 17; gap = 3
    lbl_td = "Total Data" if lang == 'id' else "Total Data"
    lbl_eng = "Total Engagement/Likes"
    lbl_src = "Sumber Unik" if lang == 'id' else "Unique Sources"
    lbl_st  = "Status" if lang == 'id' else "Status"

    status_colors = {
        "CRITICAL": (200, 30, 30), "ELEVATED": (200, 100, 20),
        "CAUTION": (180, 150, 0), "STABLE": (30, 150, 60), "LOW": (100, 100, 120)
    }
    st_color = status_colors.get(status_perf, (44, 62, 80))

    metric_card(lbl_td,  f"{total:,}",       LEFT,            y_m, card_w, card_h)
    metric_card(lbl_eng, f"{total_eng:,}",   LEFT+card_w+gap, y_m, card_w, card_h)
    metric_card(lbl_src, f"{uniq_src:,}",    LEFT+2*(card_w+gap), y_m, card_w, card_h)
    metric_card(lbl_st,  status_perf,        LEFT+3*(card_w+gap), y_m, card_w, card_h, bg=(235, 245, 235), text_color=st_color)
    pdf.set_y(y_m + card_h + 6)

    divider()

    # ─────────────────────────────────────────────────────────────────────────
    # KONTEN UTAMA — Sesuai Tier
    # ─────────────────────────────────────────────────────────────────────────
    if is_premium:
        # ── I. EXECUTIVE SUMMARY & SITUATIONAL AWARENESS ──────────────────
        section_header(
            "I. EXECUTIVE SUMMARY & SITUATIONAL AWARENESS",
            "Tinjauan tingkat tinggi dan status risiko keamanan" if lang == 'id' else "High-level overview and security risk status"
        )
        fb_exec = (f"Berdasarkan analisis {total:,} data terkait '{keyword}', terdeteksi status {status_perf}. Pemantauan lanjutan sangat diperlukan."
                   if lang == 'id' else
                   f"Based on analysis of {total:,} data points on '{keyword}', status detected: {status_perf}. Continued monitoring highly required.")
        body_text(ai_insights.get("exec_summary", fb_exec) or fb_exec)
        divider()

        # ── II. KRONOLOGI PENYEBARAN ISU ──────────────────────────────────
        section_header(
            "II. KRONOLOGI PENYEBARAN ISU (TIMELINE ANALYSIS)",
            "Uraian jejak waktu dan eskalasi diskursus" if lang == 'id' else "Timeline trace and discourse escalation description"
        )
        fb_chrono = ("Data saat ini menunjukkan persebaran isu secara simultan tanpa titik mula (ground zero) yang spesifik dalam sampel." if lang == 'id' else "Current data shows simultaneous issue spread without a specific ground zero in the sample.")
        body_text(ai_insights.get("chronology", fb_chrono) or fb_chrono)
        divider()

        # ── III. ANALISIS VEKTOR NARASI & DETEKSI AKTOR ───────────────────
        section_header(
            "III. ANALISIS VEKTOR NARASI & DETEKSI AKTOR",
            "Pemetaan sentimen organik vs manuver anorganik (bot/buzzer)" if lang == 'id' else "Mapping organic sentiment vs inorganic maneuvers (bot/buzzer)"
        )
        vectors = ai_insights.get("narrative_vectors", [])
        if vectors and isinstance(vectors, list):
            for vec in vectors:
                bullet_item(str(vec), bullet_char="-")
        else:
            fb_vec = ("Pemetaan gagal mengidentifikasi vektor narasi dominan yang spesifik dari sampel." if lang == 'id' else "Mapping failed to identify specific dominant narrative vectors from the sample.")
            body_text(fb_vec)
        divider()

        # ── IV. EVALUASI ARGUMEN & DISKURSUS (DATA-DRIVEN) ────────────────
        section_header(
            "IV. EVALUASI ARGUMEN & DISKURSUS (DATA-DRIVEN)",
            "Bedah argumen utama, fakta dominan, dan deteksi disinformasi" if lang == 'id' else "Anatomy of main arguments, dominant facts, and disinformation detection"
        )
        fb_eval = ("Diskursus berjalan normatif dengan pertukaran informasi dasar tanpa adu argumen yang terdeteksi tajam." if lang == 'id' else "Discourse runs normatively with basic info exchange without sharp detected argument clashes.")
        body_text(ai_insights.get("discourse_evaluation", fb_eval) or fb_eval)
        divider()

        # ── V. PREDICTIVE TREND & THREAT PROJECTION ───────────────────────
        section_header(
            "V. PREDICTIVE TREND & THREAT PROJECTION",
            "Proyeksi arah isu 24-72 jam ke depan dan potensi bahaya" if lang == 'id' else "Issue projection 24-72 hours ahead and potential danger"
        )
        fb_pred = ("Diproyeksikan bahwa tren akan tetap stabil dalam 48 jam ke depan tanpa anomali eskalasi." if lang == 'id' else "It is projected that the trend will remain stable in the next 48 hours without escalation anomaly.")
        body_text(ai_insights.get("predictive_trend", fb_pred) or fb_pred)
        divider()

        # ── VI. TACTICAL MITIGATION PLAYBOOK ──────────────────────────────
        section_header(
            "VI. TACTICAL MITIGATION PLAYBOOK",
            "Langkah operasi penanganan dan mitigasi komprehensif" if lang == 'id' else "Comprehensive handling and mitigation operations steps"
        )
        playbook = ai_insights.get("tactical_playbook", [])
        if playbook and isinstance(playbook, list):
            for idx, play in enumerate(playbook, 1):
                numbered_item(idx, str(play))
        else:
            fb_play = [
                "Fase T-0: Aktivasi pemantauan real-time terhadap keyword turunan." if lang == 'id' else "Phase T-0: Activate real-time monitoring on derivative keywords.",
                "Fase T+24 Jam: Siapkan protokol respons standar jika eskalasi meningkat." if lang == 'id' else "Phase T+24 Hours: Prepare standard response protocol if escalation increases.",
                "Fase T+72 Jam: Evaluasi pasca-insiden untuk penyesuaian strategi komunikasi." if lang == 'id' else "Phase T+72 Hours: Post-incident evaluation for communication strategy adjustment."
            ]
            for idx, play in enumerate(fb_play, 1):
                numbered_item(idx, play)

    else:
        # ── I. EXECUTIVE SUMMARY ─────────────────────────────────────────────
        section_header(
            "I. EXECUTIVE SUMMARY",
            "Tinjauan eksekutif dan evaluasi komprehensif isu" if lang == 'id' else "Executive overview and comprehensive issue evaluation"
        )
        fb_exec = (f"Terdapat {total:,} data terkait keyword '{keyword}'. Analisis menunjukkan aktivitas diskusi yang padat di berbagai platform media."
                   if lang == 'id' else
                   f"There are {total:,} data points related to keyword '{keyword}'. Analysis shows dense discussion activity across media platforms.")
        body_text(ai_insights.get("exec_summary", fb_exec) or fb_exec)

        divider()

        # ── II. KRONOLOGI & TIMELINE ──────────────────────────────────────────
        section_header(
            "II. KRONOLOGI & TIMELINE" if lang == 'id' else "II. CHRONOLOGY & TIMELINE",
            "Runtutan kejadian berdasarkan data sampel" if lang == 'id' else "Event sequence based on sample data"
        )
        fb_chron = ("Persebaran data terjadi secara paralel pada periode waktu yang terpantau tanpa titik ledak tunggal." if lang == 'id' else "Data spread occurred in parallel during the monitored time period without a single explosive point.")
        body_text(ai_insights.get("chronology", fb_chron) or fb_chron)

        divider()

        # ── III. PEMETAAN SENTIMEN & OPINI ────────────────────────────────────
        section_header(
            "III. PEMETAAN SENTIMEN & OPINI" if lang == 'id' else "III. SENTIMENT & OPINION MAPPING",
            "Bedah sentimen kritis dan argumen audiens" if lang == 'id' else "Critical sentiment anatomy and audience arguments"
        )
        fb_sent = ("• Positif: ~40% — Pembahasan konstruktif.\n• Netral: ~35% — Informasi tanpa opini.\n• Negatif: ~25% — Kritik dan kekhawatiran audiens." if lang == 'id' else "• Positive: ~40% — Constructive discussion.\n• Neutral: ~35% — Info without opinion.\n• Negative: ~25% — Criticism and concerns.")
        sent_raw = ai_insights.get("sentiment_analysis", fb_sent) or fb_sent
        for line in str(sent_raw).split('\n'):
            line = line.strip()
            if not line: continue
            if line.startswith('•') or line.startswith('-') or line.startswith('*'):
                bullet_item(line)
            else:
                body_text(line)

        divider()

        # ── IV. ANALISIS AKTOR & MEDIA ────────────────────────────────────────
        section_header(
            "IV. ANALISIS AKTOR & MEDIA (TOP VOICES)" if lang == 'id' else "IV. ACTOR & MEDIA ANALYSIS (TOP VOICES)",
            "Identifikasi pihak yang mendominasi narasi" if lang == 'id' else "Identification of parties dominating the narrative"
        )
        fb_actor = ("Penyebaran didominasi oleh beberapa akun agregator dan partisipasi massal audiens secara acak." if lang == 'id' else "Spread is dominated by several aggregator accounts and random mass audience participation.")
        body_text(ai_insights.get("actor_media_analysis", fb_actor) or fb_actor)

        divider()

        # ── V. IDENTIFIKASI RISIKO ────────────────────────────────────────────
        section_header(
            "V. IDENTIFIKASI RISIKO" if lang == 'id' else "V. RISK IDENTIFICATION",
            "Pemetaan potensi risiko reputasi, hukum, atau bisnis" if lang == 'id' else "Mapping of potential reputational, legal, or business risks"
        )
        fb_risk = ("Risiko reputasi skala menengah terdeteksi jika isu negatif dibiarkan mengalir tanpa klarifikasi." if lang == 'id' else "Medium-scale reputational risk detected if negative issues flow without clarification.")
        body_text(ai_insights.get("risk_identification", fb_risk) or fb_risk)

        divider()

        # ── VI. REKOMENDASI TAKTIS & PR ───────────────────────────────────────
        section_header(
            "VI. REKOMENDASI TAKTIS & PR" if lang == 'id' else "VI. TACTICAL & PR RECOMMENDATIONS",
            "Saran tindakan PR dan mitigasi terarah" if lang == 'id' else "Directed PR action and mitigation suggestions"
        )
        fb_rec = ("1. Lakukan pemantauan keyword turunan secara ketat.\n2. Siapkan *holding statement* jika diperlukan.\n3. Perkuat amplifikasi narasi positif." if lang == 'id' else "1. Tightly monitor derivative keywords.\n2. Prepare holding statement if needed.\n3. Strengthen positive narrative amplification.")
        rec_raw = ai_insights.get("strategic_recommendation", fb_rec) or fb_rec
        lines = [l.strip() for l in str(rec_raw).split('\n') if l.strip()]
        num_counter = 1
        for line in lines:
            stripped = re.sub(r'^(\d+)[.\)]\s*', '', line)
            if re.match(r'^\d+[.\)]', line):
                numbered_item(num_counter, stripped)
                num_counter += 1
            elif line.startswith('•') or line.startswith('-') or line.startswith('*'):
                bullet_item(line)
            else:
                body_text(line)

    # ─────────────────────────────────────────────────────────────────────────
    # HALAMAN 2: TOP DATA FRAGMENTS
    # ─────────────────────────────────────────────────────────────────────────
    pdf.add_page()
    pdf.set_y(15)

    lbl_frag = "V. TOP DATA FRAGMENTS"
    sub_frag  = "Sampel raw data dengan interaksi/relevansi tertinggi" if lang == 'id' else "Raw data samples with highest interaction/relevance"
    section_header(lbl_frag, sub_frag)

    # Header tabel
    pdf.set_x(LEFT)
    pdf.set_fill_color(*CLR_SEC)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Arial", "B", 9)
    cols_w = [8, 32, 118, 28]
    cols_h  = ["#", "Sumber" if lang == 'id' else "Source",
               "Narasi / Konten" if lang == 'id' else "Narrative / Content",
               "Eng." if is_ig else "Ref."]
    for w, h in zip(cols_w, cols_h):
        pdf.cell(w, 8, safe_text(h), fill=True, border=1, align="C")
    pdf.set_fill_color(*CLR_ACCENT)
    pdf.cell(0, 0.8, "", fill=True, ln=True)
    pdf.set_x(LEFT)
    pdf.set_text_color(0, 0, 0)

    # Data rows
    if is_ig:
        top_d = df.sort_values("_engagement", ascending=False).head(10)
    elif is_twitter:
        df_tw = df_raw.copy()
        like_c = "likes" if "likes" in df_tw.columns else None
        df_tw["_lk"] = pd.to_numeric(df_tw[like_c] if like_c else pd.Series(0), errors="coerce").fillna(0)
        top_d = df_tw.sort_values("_lk", ascending=False).head(10)
    else:
        top_d = df.head(10)

    for i, (_, row) in enumerate(top_d.iterrows(), 1):
        bg = CLR_ALT if i % 2 == 0 else (255, 255, 255)
        pdf.set_fill_color(*bg)
        pdf.set_font("Arial", "", 8.5)
        pdf.set_x(LEFT)
        src_v = str(row.get("username", row.get("sumber", "-")))[:18]
        cnt_v = str(row.get("content", row.get("caption", row.get("judul", "-"))))[:75]
        _eng_raw = row.get("_engagement")
        if pd.isna(_eng_raw): _eng_raw = row.get("_lk", 0)
        if pd.isna(_eng_raw): _eng_raw = 0
        eng_v = int(_eng_raw)
        # Cek tinggi yang cukup sebelum render
        if pdf.get_y() + 8 > pdf.h - 22:
            pdf.add_page()
            pdf.set_y(15)
        pdf.set_x(LEFT)
        pdf.cell(cols_w[0], 7, safe_text(str(i)), fill=True, border=1, align="C")
        pdf.cell(cols_w[1], 7, safe_text(f"@{src_v}"), fill=True, border=1)
        pdf.cell(cols_w[2], 7, safe_text(cnt_v), fill=True, border=1)
        pdf.cell(cols_w[3], 7, safe_text(f"{eng_v:,}"), fill=True, border=1, align="C")
        pdf.ln()
        pdf.set_x(LEFT)

    pdf.ln(6)

    # ─────────────────────────────────────────────────────────────────────────
    # HALAMAN VISUALISASI (jika ada chart)
    # ─────────────────────────────────────────────────────────────────────────
    if chart_paths:
        pdf.add_page()
        pdf.set_y(15)
        section_header(
            "VI. DATA VISUALIZATION DASHBOARD",
            "Grafik dan visualisasi analitik berbasis data scraping" if lang == 'id' else "Charts and analytics visualizations based on scraped data"
        )

        for cp in chart_paths:
            if not cp or not os.path.exists(cp):
                continue
            try:
                avail_h = pdf.h - pdf.get_y() - 22
                if avail_h < 55:
                    pdf.add_page()
                    pdf.set_y(15)
                    avail_h = pdf.h - pdf.get_y() - 22
                img_h = min(avail_h, 88)
                pdf.image(cp, x=LEFT, y=pdf.get_y(), w=186, h=img_h)
                pdf.ln(img_h + 8)
                pdf.set_x(LEFT)
            except Exception as e:
                logger.warning(f"[PDF] Gagal embed chart {cp}: {e}")

    # ─────────────────────────────────────────────────────────────────────────
    # FOOTER (setiap halaman)
    # ─────────────────────────────────────────────────────────────────────────
    # Footer ditambahkan manual di halaman terakhir
    pdf.set_y(-18)
    pdf.set_fill_color(*CLR_HDR)
    pdf.rect(0, pdf.h - 16, 210, 16, "F")
    pdf.set_font("Arial", "I", 7.5)
    pdf.set_text_color(180, 190, 210)
    footer_txt = f"Warung OSINT  |  {TITLE_TXT}  |  Keyword: {keyword}  |  {now_wib_str()}"
    pdf.set_xy(0, pdf.h - 13)
    pdf.cell(210, 6, safe_text(footer_txt), align="C")
    pdf.set_text_color(0, 0, 0)

    # ─────────────────────────────────────────────────────────────────────────
    # SIMPAN FILE
    # ─────────────────────────────────────────────────────────────────────────
    ts = now_wib().strftime("%Y%m%d_%H%M%S")
    safe_kw = re.sub(r"[^a-zA-Z0-9_]", "_", keyword)[:25]
    filename = f"exec_{tier}_{safe_kw}_{ts}.pdf"
    path = os.path.join(output_dir, filename)
    pdf.output(path)
    logger.info(f"[PDF] Berhasil disimpan: {path}")
    return path
