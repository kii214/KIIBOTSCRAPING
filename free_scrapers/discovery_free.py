# -*- coding: utf-8 -*-
"""
Discovery & Full-Text Extractor untuk KIIBOT:
- SearXNG JSON API (meta-search bebas akun)
- RSS-Bridge JSON/RSS fetcher
- Trafilatura + Scrapling adaptive full-article text extraction
"""

import concurrent.futures
import logging
import re
from typing import Any
from urllib.parse import quote_plus

import pandas as pd
import requests

from free_scrapers.common import get_proxy_url, get_rss_bridge_url, get_searxng_url

logger = logging.getLogger("unified")

_REQ_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7",
}


def _proxies_dict() -> dict[str, str] | None:
    p = get_proxy_url()
    return {"http": p, "https": p} if p else None


def extract_article_text(url: str, max_chars: int = 600, timeout: int = 6) -> str:
    """
    Ambil teks utama artikel dari URL menggunakan Trafilatura (utama)
    dan Scrapling / curl_cffi sebagai fallback untuk web berproteksi.
    """
    if not url or not url.startswith("http") or "news.google.com" in url:
        return ""

    html_doc = ""
    try:
        from curl_cffi import requests as c_requests

        resp = c_requests.get(
            url,
            headers=_REQ_HEADERS,
            impersonate="chrome",
            timeout=timeout,
            proxies=_proxies_dict(),
        )
        if resp.status_code == 200 and resp.text:
            html_doc = resp.text
    except Exception:
        try:
            resp = requests.get(url, headers=_REQ_HEADERS, timeout=timeout, proxies=_proxies_dict())
            if resp.status_code == 200 and resp.text:
                html_doc = resp.text
        except Exception:
            html_doc = ""

    if not html_doc:
        return ""

    text = ""
    try:
        import trafilatura

        extracted = trafilatura.extract(
            html_doc,
            include_comments=False,
            include_tables=False,
            favor_precision=True,
        )
        if extracted:
            text = extracted
    except Exception:
        pass

    if not text:
        try:
            from scrapling.parser import Selector

            sel = Selector(html_doc)
            paras = [p.text.strip() for p in sel.css("article p, main p, p") if p.text and len(p.text.strip()) > 40]
            if paras:
                text = " ".join(paras[:6])
        except Exception:
            pass

    if not text:
        return ""

    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > max_chars:
        cut = text[:max_chars]
        dot = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
        text = cut[: dot + 1] if dot > max_chars // 2 else cut + "..."
    return text


def enrich_news_dataframe(df: pd.DataFrame, max_enrich: int = 15) -> pd.DataFrame:
    """
    Perkaya kolom `ringkasan` pada DataFrame berita dengan isi artikel asli
    via Trafilatura/Scrapling secara paralel (maks `max_enrich` artikel teratas).
    """
    if df is None or df.empty or "link" not in df.columns:
        return df

    df = df.copy()
    targets: list[tuple[Any, str]] = []
    for idx, row in df.head(max_enrich).iterrows():
        link = str(row.get("link", "") or "").strip()
        ring = str(row.get("ringkasan", "") or "").strip()
        judul = str(row.get("judul", "") or "").strip()
        # Perkaya jika ringkasan masih pendek atau sama dengan judul
        if link.startswith("http") and "news.google.com" not in link:
            if len(ring) < 120 or ring == "-" or ring.lower() == judul.lower():
                targets.append((idx, link))

    if not targets:
        return df

    def _worker(item: tuple[Any, str]) -> tuple[Any, str]:
        i, u = item
        return i, extract_article_text(u, max_chars=450, timeout=5)

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futures = [pool.submit(_worker, t) for t in targets]
        for fut in concurrent.futures.as_completed(futures, timeout=12):
            try:
                i, body = fut.result()
                if body and len(body) > 60:
                    df.at[i, "ringkasan"] = body
            except Exception:
                continue

    return df


def search_searxng(
    query: str,
    site_filter: str = "",
    limit: int = 50,
    categories: str = "general",
    timeout: int = 10,
) -> dict[str, Any]:
    """
    Cari indeks publik melalui instance SearXNG lokal (?format=json).
    Bekerja tanpa akun / tanpa Apify jika container SearXNG berjalan.
    """
    base = get_searxng_url()
    if not base:
        return {"success": False, "results": [], "message": "SEARXNG_URL belum dikonfigurasi."}

    full_q = f"site:{site_filter} {query}".strip() if site_filter else query.strip()
    results: list[dict[str, Any]] = []
    seen_urls: set[str] = set()
    max_pages = max(1, min(6, (int(limit) + 19) // 20))

    try:
        for page_no in range(1, max_pages + 1):
            url = (
                f"{base}/search?q={quote_plus(full_q)}"
                f"&format=json&pageno={page_no}&categories={quote_plus(categories)}"
            )
            resp = requests.get(url, headers=_REQ_HEADERS, timeout=timeout)
            if resp.status_code != 200:
                if page_no == 1:
                    return {"success": False, "results": [], "message": f"SearXNG HTTP {resp.status_code}"}
                break
            data = resp.json()
            batch = data.get("results") or []
            if not batch:
                break
            for r in batch:
                link = str(r.get("url") or "").split("?")[0]
                if not link or link in seen_urls:
                    continue
                seen_urls.add(link)
                results.append(
                    {
                        "title": str(r.get("title") or "").strip(),
                        "content": str(r.get("content") or r.get("title") or "").strip(),
                        "url": link,
                        "publishedDate": str(r.get("publishedDate") or ""),
                        "engine": str(r.get("engine") or "searxng"),
                    }
                )
                if len(results) >= limit:
                    break
            if len(results) >= limit:
                break

        if not results:
            return {"success": False, "results": [], "message": f"SearXNG tidak menemukan hasil untuk '{full_q}'."}
        return {"success": True, "results": results[:limit], "source": "searxng", "message": ""}
    except Exception as e:
        return {"success": False, "results": [], "message": f"SearXNG tidak aktif/terjangkau ({e})."}


def fetch_rss_bridge(bridge: str, params: dict[str, str], limit: int = 50, timeout: int = 12) -> dict[str, Any]:
    """Ambil feed dari instance RSS-Bridge lokal dalam format JSON."""
    base = get_rss_bridge_url()
    if not base:
        return {"success": False, "items": [], "message": "RSS_BRIDGE_URL belum dikonfigurasi."}

    q_params = {"action": "display", "bridge": bridge, "format": "Json"}
    q_params.update(params)
    try:
        resp = requests.get(f"{base}/", params=q_params, headers=_REQ_HEADERS, timeout=timeout)
        if resp.status_code != 200:
            return {"success": False, "items": [], "message": f"RSS-Bridge HTTP {resp.status_code}"}
        payload = resp.json()
        items = (payload.get("items") or [])[:limit]
        return {"success": bool(items), "items": items, "source": "rss-bridge", "message": "" if items else "RSS-Bridge kosong."}
    except Exception as e:
        return {"success": False, "items": [], "message": f"RSS-Bridge tidak aktif/terjangkau ({e})."}
