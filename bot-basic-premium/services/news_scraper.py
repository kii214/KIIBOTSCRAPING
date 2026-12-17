# -*- coding: utf-8 -*-
import os
import re
import time
import logging
import base64
import requests
import feedparser
import pandas as pd
import pytz
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus, urlparse
import sys

# Menambahkan parent directory agar dapat mengimport config & free_scrapers
_bp_dir = Path(__file__).resolve().parent.parent
_root_dir = _bp_dir.parent
for _p in (str(_root_dir), str(_bp_dir)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import config  # noqa: E402
from free_scrapers.discovery_free import enrich_news_dataframe  # noqa: E402

logger = logging.getLogger("unified")
WIB = pytz.timezone(config.TZ)

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NewsBot/1.0)"}

def now_wib() -> datetime:
    return datetime.now(WIB)

def now_wib_str() -> str:
    return now_wib().strftime("%Y-%m-%d %H:%M:%S WIB")

def today_wib_str() -> str:
    return now_wib().strftime("%Y-%m-%d")

def _decode_google_news_url(google_url: str, timeout: int = 6) -> str:
    """Resolve URL Google News redirect → URL artikel asli."""
    if not google_url or "news.google.com" not in google_url:
        return google_url
    try:
        path    = urlparse(google_url).path
        encoded = path.split("/")[-1]
        if len(encoded) > 20:
            padded  = encoded + "=" * (-len(encoded) % 4)
            decoded = base64.urlsafe_b64decode(padded).decode("utf-8", errors="replace")
            import re as _re
            urls = _re.findall(r'https?://[^\s\x00-\x1f"\'<>]{15,}', decoded)
            for u in urls:
                if "google.com" not in u and "googleapis.com" not in u:
                    clean = _re.sub(r'[^\w\-._~:/?#\[\]@!$&\'()*+,;=%]', '', u)
                    if clean.startswith("http"):
                        return clean
    except Exception:
        pass
    try:
        r = requests.head(google_url, allow_redirects=True, timeout=timeout, headers=HEADERS)
        if r.url and "google.com" not in r.url and r.url.startswith("http"):
            return r.url.split("?")[0]
    except Exception:
        pass
    return google_url

RSS_SOURCES = {
    # ── Kompas ────────────────────────────────────────────────
    "Kompas - Nasional"           : "https://rss.kompas.com/nasional",
    "Kompas - Ekonomi"            : "https://rss.kompas.com/ekonomi",
    "Kompas - Teknologi"          : "https://rss.kompas.com/tekno",
    "Kompas - Olahraga"           : "https://rss.kompas.com/olahraga",
    "Kompas - Hiburan"            : "https://rss.kompas.com/hiburan",
    "Kompas - Internasional"      : "https://rss.kompas.com/internasional",
    "Kompas - Properti"           : "https://rss.kompas.com/properti",
    "Kompas - Otomotif"           : "https://rss.kompas.com/otomotif",
    # ── Detik ─────────────────────────────────────────────────
    "Detik - News"                : "https://rss.detik.com/index.php/detikcom",
    "Detik - Finance"             : "https://rss.detik.com/index.php/finance",
    "Detik - Sport"               : "https://rss.detik.com/index.php/sport",
    "Detik - Teknologi"           : "https://rss.detik.com/index.php/inet",
    "Detik - Health"              : "https://rss.detik.com/index.php/health",
    "Detik - Hot"                 : "https://rss.detik.com/index.php/hot",
    "Detik - Oto"                 : "https://rss.detik.com/index.php/oto",
    "Detik - Travel"              : "https://rss.detik.com/index.php/travel",
    "Detik - Food"                : "https://rss.detik.com/index.php/food",
    # ── CNN Indonesia ─────────────────────────────────────────
    "CNN Indonesia - Nasional"    : "https://www.cnnindonesia.com/nasional/rss",
    "CNN Indonesia - Ekonomi"     : "https://www.cnnindonesia.com/ekonomi/rss",
    "CNN Indonesia - Teknologi"   : "https://www.cnnindonesia.com/teknologi/rss",
    "CNN Indonesia - Olahraga"    : "https://www.cnnindonesia.com/olahraga/rss",
    "CNN Indonesia - Hiburan"     : "https://www.cnnindonesia.com/hiburan/rss",
    "CNN Indonesia - Internasional": "https://www.cnnindonesia.com/internasional/rss",
    "CNN Indonesia - Gaya Hidup"  : "https://www.cnnindonesia.com/gaya-hidup/rss",
    # ── Tempo ─────────────────────────────────────────────────
    "Tempo - Nasional"            : "https://rss.tempo.co/nasional",
    "Tempo - Bisnis"              : "https://rss.tempo.co/bisnis",
    "Tempo - Teknologi"           : "https://rss.tempo.co/tekno",
    "Tempo - Olahraga"            : "https://rss.tempo.co/olahraga",
    "Tempo - Internasional"       : "https://rss.tempo.co/dunia",
    "Tempo - Gaya"                : "https://rss.tempo.co/gaya",
    "Tempo - Otomotif"            : "https://rss.tempo.co/otomotif",
    # ── Liputan6 ──────────────────────────────────────────────
    "Liputan6 - News"             : "https://www.liputan6.com/rss/news",
    "Liputan6 - Bisnis"           : "https://www.liputan6.com/rss/bisnis",
    "Liputan6 - Tekno"            : "https://www.liputan6.com/rss/tekno",
    "Liputan6 - Bola"             : "https://www.liputan6.com/rss/bola",
    "Liputan6 - Health"           : "https://www.liputan6.com/rss/health",
    "Liputan6 - Lifestyle"        : "https://www.liputan6.com/rss/lifestyle",
    "Liputan6 - Otomotif"         : "https://www.liputan6.com/rss/otomotif",
    # ── Tribunnews ────────────────────────────────────────────
    "Tribunnews"                  : "https://www.tribunnews.com/rss",
    "Tribunnews - Bisnis"         : "https://www.tribunnews.com/rss/bisnis",
    "Tribunnews - Sport"          : "https://www.tribunnews.com/rss/sport",
    # ── Antara ────────────────────────────────────────────────
    "Antara - Nasional"           : "https://www.antaranews.com/rss/terkini.xml",
    "Antara - Ekonomi"            : "https://www.antaranews.com/rss/ekonomi.xml",
    "Antara - Olahraga"           : "https://www.antaranews.com/rss/olahraga.xml",
    "Antara - Teknologi"          : "https://www.antaranews.com/rss/lifestyle/teknologi.xml",
    "Antara - Internasional"      : "https://www.antaranews.com/rss/internasional.xml",
    "Antara - Humaniora"          : "https://www.antaranews.com/rss/humaniora.xml",
    # ── Okezone ───────────────────────────────────────────────
    "Okezone - News"              : "https://sindikasi.okezone.com/index.php/okezone/RSS2.0",
    "Okezone - Ekonomi"           : "https://sindikasi.okezone.com/index.php/economy/RSS2.0",
    "Okezone - Sport"             : "https://sindikasi.okezone.com/index.php/sport/RSS2.0",
    "Okezone - Otomotif"          : "https://sindikasi.okezone.com/index.php/otomotif/RSS2.0",
    "Okezone - Lifestyle"         : "https://sindikasi.okezone.com/index.php/lifestyle/RSS2.0",
    # ── Republika ─────────────────────────────────────────────
    "Republika - Nasional"        : "https://www.republika.co.id/rss/news",
    "Republika - Ekonomi"         : "https://www.republika.co.id/rss/ekonomi",
    "Republika - Internasional"   : "https://www.republika.co.id/rss/internasional",
    "Republika - Olahraga"        : "https://www.republika.co.id/rss/olahraga",
    # ── Bisnis.com ────────────────────────────────────────────
    "Bisnis.com"                  : "https://www.bisnis.com/rss",
    "Bisnis.com - Finansial"      : "https://finansial.bisnis.com/rss",
    "Bisnis.com - Market"         : "https://market.bisnis.com/rss",
    # ── CNBC Indonesia ────────────────────────────────────────
    "CNBC Indonesia - Terkini"    : "https://www.cnbcindonesia.com/rss",
    "CNBC Indonesia - Market"     : "https://www.cnbcindonesia.com/market/rss",
    "CNBC Indonesia - Ekonomi"    : "https://www.cnbcindonesia.com/ekonomi/rss",
    "CNBC Indonesia - Tech"       : "https://www.cnbcindonesia.com/tech/rss",
    # ── Merdeka.com ───────────────────────────────────────────
    "Merdeka.com"                 : "https://www.merdeka.com/feed/",
    # ── Kumparan ──────────────────────────────────────────────
    "Kumparan"                    : "https://kumparan.com/rss",
    # ── Suara.com ─────────────────────────────────────────────
    "Suara.com - Nasional"        : "https://www.suara.com/rss/section/news",
    "Suara.com - Teknologi"       : "https://www.suara.com/rss/section/teknologi",
    # ── Medcom.id ─────────────────────────────────────────────
    "Medcom.id"                   : "https://www.medcom.id/rss/terkini",
    # ── Katadata ──────────────────────────────────────────────
    "Katadata"                    : "https://katadata.co.id/rss",
    # ── IDN Times ─────────────────────────────────────────────
    "IDN Times"                   : "https://www.idntimes.com/rss-feed",
    # ── Tirto.id ──────────────────────────────────────────────
    "Tirto.id"                    : "https://tirto.id/rss",
    # ── Viva.co.id ────────────────────────────────────────────
    "Viva - Nasional"             : "https://www.viva.co.id/rss/nasional",
    "Viva - Bisnis"               : "https://www.viva.co.id/rss/bisnis",
    "Viva - Teknologi"            : "https://www.viva.co.id/rss/teknologi",
    "Viva - Sport"                : "https://www.viva.co.id/rss/sport",
    # ── Pojok Satu ────────────────────────────────────────────
    "Pojoksatu.id"                : "https://pojoksatu.id/feed/",
    # ── Grid.id ───────────────────────────────────────────────
    "Grid.id"                     : "https://www.grid.id/rss",
    # ── JawaPos ───────────────────────────────────────────────
    "JawaPos"                     : "https://www.jawapos.com/feed/",
    # ── SindoNews ─────────────────────────────────────────────
    "SindoNews"                   : "https://nasional.sindonews.com/rss/terkini",
    # ── RRI ───────────────────────────────────────────────────
    "RRI"                         : "https://rri.co.id/rss",
    # ── Beritasatu ────────────────────────────────────────────
    "Beritasatu"                  : "https://www.beritasatu.com/rss",
}

MEDIA_GROUPS = {}
all_media_keys = ["Kompas","Detik","CNN Indonesia","Tempo","Liputan6","Tribunnews",
                  "Antara","Okezone","Republika","Bisnis.com","CNBC Indonesia",
                  "Merdeka.com","Kumparan","Suara.com","Medcom.id","Katadata",
                  "IDN Times","Tirto.id","Viva","Pojoksatu.id","Grid.id",
                  "JawaPos","SindoNews","RRI","Beritasatu","Google News"]
for grp in all_media_keys:
    matches = [k for k in RSS_SOURCES if grp.lower() in k.lower()]
    if matches:
        MEDIA_GROUPS[grp] = matches

CATEGORY_GROUPS = {
    "Nasional"     : [k for k in RSS_SOURCES if any(w in k for w in ["Nasional","News","Terkini"])],
    "Ekonomi"      : [k for k in RSS_SOURCES if any(w in k for w in ["Ekonomi","Bisnis","Finance","Keuangan","Market","Finansial"])],
    "Teknologi"    : [k for k in RSS_SOURCES if any(w in k for w in ["Teknologi","Tekno","Tech","Inet"])],
    "Olahraga"     : [k for k in RSS_SOURCES if any(w in k for w in ["Olahraga","Sport","Bola"])],
    "Hiburan"      : [k for k in RSS_SOURCES if any(w in k for w in ["Hiburan","Entertainment","Hot","Gaya","Lifestyle"])],
    "Internasional": [k for k in RSS_SOURCES if any(w in k for w in ["Internasional","Dunia"])],
    "Otomotif"     : [k for k in RSS_SOURCES if any(w in k for w in ["Otomotif","Oto"])],
}

def parse_date(entry):
    for attr in ["published_parsed", "updated_parsed"]:
        t = getattr(entry, attr, None)
        if t:
            try: return datetime(*t[:6])
            except Exception: pass
    return None

def clean_html(text):
    if not text: return ""
    return re.sub(r"<[^>]+>", "", text).strip()

def matches_keywords(text, keywords, match_all=False):
    if not keywords: return True
    text_lower = text.lower()
    kw_list = [kw.lower().strip() for kw in keywords if kw.strip()]
    return all(kw in text_lower for kw in kw_list) if match_all else any(kw in text_lower for kw in kw_list)

def crawl_feed(source_name, url, keywords=None, search_in="both", match_all=False, max_items=100, timeout=10):
    results = []
    try:
        resp = requests.get(url, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        try: content = resp.content.decode(resp.apparent_encoding or "utf-8", errors="replace")
        except Exception: content = resp.content.decode("utf-8", errors="replace")
        feed = feedparser.parse(content)
        for entry in feed.entries:
            title    = clean_html(getattr(entry, "title",   ""))
            summary  = clean_html(getattr(entry, "summary", ""))
            raw_link = getattr(entry, "link", "")
            if raw_link and "news.google.com" in raw_link:
                link = _decode_google_news_url(raw_link, timeout=5)
            elif raw_link and "?" in raw_link:
                link = raw_link.split("?")[0] or raw_link
            else:
                link = raw_link
            pub_date = parse_date(entry)
            check_text = f"{title} {summary}" if search_in == "both" else (title if search_in == "title" else summary)
            if matches_keywords(check_text, keywords, match_all):
                results.append({
                    "sumber": source_name, "judul": title,
                    "ringkasan": summary[:300] + "..." if len(summary) > 300 else summary,
                    "link": link,
                    "tanggal": pub_date.strftime("%Y-%m-%d %H:%M") if pub_date else "-",
                    "tanggal_dt": pub_date or datetime.min,
                })
            if len(results) >= max_items: break
    except requests.exceptions.Timeout: print(f"  Timeout: {source_name}")
    except requests.exceptions.ConnectionError: print(f"  Koneksi gagal: {source_name}")
    except Exception as e: print(f"  Error [{source_name}]: {e}")
    return results

def crawl_google_news(keywords, max_items=500, timeout=15):
    import concurrent.futures

    results = []
    seen_links = set()
    base_query = " ".join(keywords) if isinstance(keywords, list) else keywords
    kw_list = keywords if isinstance(keywords, list) else [keywords]
    queries = [base_query] + (kw_list if len(kw_list) > 1 else []) + [base_query + " terbaru", base_query + " Indonesia"]

    raw_entries = []
    for query in queries:
        if len(raw_entries) >= max_items * 2:
            break
        url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=id&gl=ID&ceid=ID:id"
        try:
            resp = requests.get(url, headers=HEADERS, timeout=timeout)
            resp.raise_for_status()
            try:
                content = resp.content.decode(resp.apparent_encoding or "utf-8", errors="replace")
            except Exception:
                content = resp.content.decode("utf-8", errors="replace")
            feed = feedparser.parse(content)
            raw_entries.extend(feed.entries)
        except Exception as e:
            print(f"  Google News error [{query}]: {e}")

    raw_entries = raw_entries[: max_items * 2]

    def _resolve_entry(entry):
        raw_link = getattr(entry, "link", "")
        return _decode_google_news_url(raw_link, timeout=3)

    resolved_links = []
    if raw_entries:
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            resolved_links = list(pool.map(_resolve_entry, raw_entries))

    for entry, link in zip(raw_entries, resolved_links):
        if len(results) >= max_items:
            break
        title = clean_html(getattr(entry, "title", ""))
        summary = clean_html(getattr(entry, "summary", ""))
        if not link or link in seen_links or not title:
            continue
        seen_links.add(link)
        pub_date = parse_date(entry)
        source_name = "Google News"
        if " - " in title:
            parts = title.rsplit(" - ", 1)
            title = parts[0].strip()
            source_name = f"Google News / {parts[1].strip()}"
        results.append(
            {
                "sumber": source_name,
                "judul": title,
                "ringkasan": summary[:300] + "..." if len(summary) > 300 else summary,
                "link": link,
                "tanggal": pub_date.strftime("%Y-%m-%d %H:%M") if pub_date else "-",
                "tanggal_dt": pub_date or datetime.min,
            }
        )
    return results

def crawl_all(selected_sources, keywords=None, search_in="both", match_all=False, max_items=100, delay=0.2, target_count=100):
    import concurrent.futures
    all_articles = []; seen_judul = set()
    def _add_unique(items):
        for a in items:
            j = a.get("judul", "").strip().lower()
            if j and j not in seen_judul:
                seen_judul.add(j); all_articles.append(a)
    if keywords:
        _add_unique(crawl_google_news(keywords, max_items=max(target_count, 300)))
        print(f"  [Google News] total unik: {len(all_articles)}")

    if len(all_articles) < target_count * 2 and selected_sources:
        per_feed = max(max_items, min(200, target_count // max(len(selected_sources), 1) + 20))
        valid_sources = [(name, RSS_SOURCES.get(name)) for name in selected_sources if RSS_SOURCES.get(name)]
        executor = concurrent.futures.ThreadPoolExecutor(max_workers=15)
        try:
            future_to_feed = {
                executor.submit(crawl_feed, name, url, keywords=keywords, search_in=search_in, match_all=match_all, max_items=per_feed, timeout=6): name
                for name, url in valid_sources
            }
            for future in concurrent.futures.as_completed(future_to_feed):
                if len(all_articles) >= target_count * 2:
                    break
                try:
                    items = future.result()
                    if items:
                        _add_unique(items)
                except Exception as e:
                    name = future_to_feed[future]
                    print(f"  Error pada thread {name}: {e}")
        finally:
            executor.shutdown(wait=False, cancel_futures=True)

    if not all_articles: return pd.DataFrame()
    df = pd.DataFrame(all_articles).drop_duplicates(subset=["judul"])
    df = df.sort_values("tanggal_dt", ascending=False).drop(columns=["tanggal_dt"]).reset_index(drop=True)
    return df

def clean_cell(text, max_len=500):
    if not text or str(text) in ["-", "nan", "None"]: return "-"
    s = re.sub(r"[\r\n\t]+", " ", str(text))
    s = re.sub(r"  +", " ", s).strip()
    return s[:max_len] + "..." if len(s) > max_len else s

def extract_media(sumber):
    for m in all_media_keys:
        if m.lower() in str(sumber).lower(): return m
    return sumber.split(" - ")[0].strip() if " - " in sumber else sumber.strip()

def generate_ringkasan_eksklusif(judul, ringkasan_rss):
    judul = clean_cell(judul, 200); ring = clean_cell(ringkasan_rss, 400)
    if ring == "-" or len(ring) < 30: ring = judul
    ring = re.sub(r"<[^>]+>", " ", ring)
    ring = re.sub(r"\s+", " ", ring).strip()
    if len(ring) < 60: ring = judul + ". " + ring
    if len(ring) > 350:
        ring = ring[:350]
        last_dot = max(ring.rfind(". "), ring.rfind("! "), ring.rfind("? "))
        ring = ring[:last_dot + 1] if last_dot > 100 else ring + "..."
    return ring.strip()

def format_and_save_csv(df, path, keyword="", keyword_list=None):
    if df.empty: df.to_csv(path, index=False, encoding="utf-8-sig"); return path
    out = pd.DataFrame()
    out["No"]                  = range(1, len(df) + 1)
    out["Judul Berita"]        = df["judul"].apply(lambda x: clean_cell(x, 250))
    out["Sumber"]              = df["sumber"].apply(lambda x: extract_media(clean_cell(x, 80)))
    out["Tanggal"]             = df["tanggal"].apply(lambda x: clean_cell(x, 30))
    out["Ringkasan Eksklusif"] = df.apply(lambda r: generate_ringkasan_eksklusif(r.get("judul", "-"), r.get("ringkasan", "-")), axis=1)
    out["Link"]                = df["link"].apply(lambda x: clean_cell(x, 300))
    
    xlsx_path = (path.replace(".csv", ".xlsx") if path.endswith(".csv") else path + ".xlsx")
    try:
        from openpyxl.utils import get_column_letter
        with pd.ExcelWriter(xlsx_path, engine="openpyxl") as writer:
            out.to_excel(writer, index=False, sheet_name="Berita")
            ws = writer.sheets["Berita"]
            for col_idx, col_name in enumerate(out.columns, 1):
                ws.column_dimensions[get_column_letter(col_idx)].width = {"No":5,"Judul Berita":60,"Sumber":20,"Tanggal":18,"Ringkasan Eksklusif":80,"Link":50}.get(col_name, 20)
        return xlsx_path
    except Exception as e:
        print(f"  XLSX gagal ({e}), fallback ke TSV")
        tsv_path = path.replace(".csv", ".tsv") if ".csv" in path else path + ".tsv"
        out.to_csv(tsv_path, index=False, encoding="utf-8-sig", sep="\t")
        return tsv_path

def scrape_news(keywords, limit, uid=""):
    df = crawl_all(list(RSS_SOURCES.keys()), keywords=keywords, max_items=limit, target_count=limit)
    if df.empty:
        return {"success": False, "message": "Tidak ada berita ditemukan."}
    df = df.head(limit)
    try:
        df = enrich_news_dataframe(df, max_enrich=min(15, len(df)))
    except Exception as e:
        logger.warning(f"[News] Enrich artikel dilewati: {e}")
    ts = now_wib().strftime("%Y%m%d_%H%M%S")
    safe_keyword = re.sub(r"[^a-zA-Z0-9_]", "_", "_".join(keywords) if isinstance(keywords, list) else keywords)[:40]
    path = os.path.join(config.OUTPUT_DIR, f"news_{safe_keyword}_{ts}_{uid}.csv")
    final_path = format_and_save_csv(df, path)
    return {"success": True, "csv_path": final_path, "count": len(df), "source": "rss+trafilatura", "df": df}
