# -*- coding: utf-8 -*-
"""
Unified OSINT Recon untuk KIIBOT:
- Username Recon lintas platform (Sherlock + fallback Maigret)
- Email Footprint Recon (Holehe)
"""

import csv
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

import pytz

from free_scrapers.common import get_proxy_url

logger = logging.getLogger("unified")
WIB = pytz.timezone(os.getenv("TZ", "Asia/Jakarta") or "Asia/Jakarta")

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _clean_ansi(s: str) -> str:
    return _ANSI_RE.sub("", s or "")


def recon_username_sherlock(username: str, timeout: int = 55) -> dict[str, Any]:
    """Cari akun dengan username yang sama di ratusan situs publik via Sherlock."""
    clean = username.strip().lstrip("@")
    if not re.match(r"^[a-zA-Z0-9._-]{2,64}$", clean):
        return {"success": False, "profiles": [], "tool": "sherlock", "message": "Format username tidak valid."}

    with tempfile.TemporaryDirectory() as tmpdir:
        out_txt = Path(tmpdir) / f"{clean}.txt"
        cmd = [
            sys.executable,
            "-m",
            "sherlock_project",
            clean,
            "--timeout",
            "6",
            "--print-found",
            "--no-color",
            "--output",
            str(out_txt),
        ]
        proxy = get_proxy_url()
        if proxy:
            cmd.extend(["--proxy", proxy])

        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired as e:
            raw_out = _clean_ansi((e.stdout or "") if isinstance(e.stdout, str) else "")
            profiles = _parse_sherlock_lines(raw_out, out_txt)
            return {
                "success": bool(profiles),
                "profiles": profiles,
                "tool": "sherlock (partial)",
                "message": "" if profiles else "Sherlock timeout.",
            }
        except Exception as e:
            return {"success": False, "profiles": [], "tool": "sherlock", "message": str(e)}

        raw_out = _clean_ansi(proc.stdout or "")
        profiles = _parse_sherlock_lines(raw_out, out_txt)
        return {
            "success": bool(profiles),
            "profiles": profiles,
            "tool": "sherlock",
            "message": "" if profiles else f"Tidak ditemukan profil publik untuk @{clean}.",
        }


def _parse_sherlock_lines(stdout_text: str, out_txt: Path) -> list[dict[str, str]]:
    profiles: list[dict[str, str]] = []
    seen: set[str] = set()

    for line in stdout_text.splitlines():
        line = line.strip()
        # Format sherlock: "[+] GitHub: https://github.com/..."
        m = re.match(r"^\[\+\]\s*([^:]+):\s*(https?://\S+)", line)
        if m:
            site, url = m.group(1).strip(), m.group(2).strip()
            if url not in seen:
                seen.add(url)
                profiles.append({"site": site, "url": url})

    if out_txt.exists():
        for line in out_txt.read_text(encoding="utf-8", errors="replace").splitlines():
            url = line.strip()
            if url.startswith("http") and url not in seen:
                seen.add(url)
                host = re.sub(r"^https?://(www\.)?", "", url).split("/")[0]
                profiles.append({"site": host, "url": url})

    return profiles


def recon_username_maigret(username: str, top_sites: int = 80, timeout: int = 55) -> dict[str, Any]:
    """Cari akun lintas platform dengan Maigret (top N situs)."""
    clean = username.strip().lstrip("@")
    with tempfile.TemporaryDirectory() as tmpdir:
        cmd = [
            sys.executable,
            "-m",
            "maigret",
            clean,
            "--top-sites",
            str(top_sites),
            "--timeout",
            "6",
            "--no-autoupdate",
            "--no-color",
            "--no-progressbar",
            "-J",
            "simple",
            "--folderoutput",
            tmpdir,
        ]
        proxy = get_proxy_url()
        if proxy:
            cmd.extend(["--proxy", proxy])

        try:
            subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="replace",
            )
        except subprocess.TimeoutExpired:
            pass
        except Exception as e:
            return {"success": False, "profiles": [], "tool": "maigret", "message": str(e)}

        profiles: list[dict[str, str]] = []
        seen: set[str] = set()
        for jf in Path(tmpdir).glob("*.json"):
            try:
                data = json.loads(jf.read_text(encoding="utf-8", errors="replace"))
                if isinstance(data, dict):
                    for site_name, info in data.items():
                        if not isinstance(info, dict):
                            continue
                        status = info.get("status") or {}
                        if isinstance(status, dict) and status.get("status") == "Claimed":
                            url = str(info.get("url_user") or "")
                            if url and url not in seen:
                                seen.add(url)
                                profiles.append({"site": str(site_name), "url": url})
            except Exception:
                continue

        return {
            "success": bool(profiles),
            "profiles": profiles,
            "tool": "maigret",
            "message": "" if profiles else f"Maigret tidak menemukan profil untuk @{clean}.",
        }


def recon_email_holehe(email: str, timeout: int = 55) -> dict[str, Any]:
    """Cek layanan tempat sebuah alamat email terdaftar menggunakan Holehe."""
    clean = email.strip()
    if not _EMAIL_RE.match(clean):
        return {"success": False, "services": [], "tool": "holehe", "message": "Format email tidak valid."}

    # Cari binary holehe di venv yang sama dengan sys.executable
    venv_dir = Path(sys.executable).parent
    holehe_bin = venv_dir / ("holehe.exe" if os.name == "nt" else "holehe")
    # Jangan pakai -T di CLI holehe karena argparse holehe tidak set type=int (jadi string)
    cmd = (
        [str(holehe_bin), clean, "--only-used", "--no-color", "--no-clear", "-NP"]
        if holehe_bin.exists()
        else [sys.executable, "-m", "holehe", clean, "--only-used", "--no-color", "--no-clear", "-NP"]
    )

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
        raw = _clean_ansi((proc.stdout or "") + "\n" + (proc.stderr or ""))
    except subprocess.TimeoutExpired as e:
        raw = _clean_ansi((e.stdout or "") if isinstance(e.stdout, str) else "")
    except Exception as e:
        return {"success": False, "services": [], "tool": "holehe", "message": str(e)}

    services: list[dict[str, str]] = []
    seen: set[str] = set()
    for line in raw.splitlines():
        line = line.strip()
        # Format holehe: "[+] instagram.com" atau "[+] Twitter"
        m = re.match(r"^\[\+\]\s*([A-Za-z0-9._-]+)", line)
        if m:
            svc = m.group(1).strip()
            if svc and svc.lower() not in ("email", "used") and svc not in seen:
                seen.add(svc)
                services.append({"site": svc, "url": f"https://{svc}" if "." in svc else svc})

    return {
        "success": bool(services),
        "services": services,
        "tool": "holehe",
        "message": "" if services else f"Tidak ada layanan terdaftar ditemukan untuk {clean}.",
    }


def run_osint_recon(target: str, output_dir: str, uid: str = "") -> dict[str, Any]:
    """
    Unified OSINT Recon:
    - Jika target berupa email -> jalankan Holehe
    - Jika target berupa username -> jalankan Sherlock, fallback ke Maigret
    Simpan hasil ke CSV dan kembalikan ringkasan siap kirim di Telegram.
    """
    clean = target.strip()
    is_email = bool(_EMAIL_RE.match(clean))
    ts = datetime.now(WIB).strftime("%Y%m%d_%H%M%S")
    Path(output_dir).mkdir(parents=True, exist_ok=True)

    if is_email:
        res = recon_email_holehe(clean)
        rows = res.get("services", [])
        kind = "email"
    else:
        res = recon_username_sherlock(clean)
        rows = res.get("profiles", [])
        if not rows:
            res = recon_username_maigret(clean, top_sites=80)
            rows = res.get("profiles", [])
        kind = "username"

    if not rows:
        return {
            "success": False,
            "kind": kind,
            "target": clean,
            "tool": res.get("tool", "osint"),
            "results": [],
            "csv_path": "",
            "message": res.get("message", "Tidak ditemukan data."),
        }

    safe_target = re.sub(r"[^a-zA-Z0-9_.-]", "_", clean.lstrip("@"))[:30]
    csv_path = str(Path(output_dir) / f"osint_{kind}_{safe_target}_{ts}_{uid}.csv")
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=["site", "url"], delimiter=";")
        writer.writeheader()
        writer.writerows(rows)

    return {
        "success": True,
        "kind": kind,
        "target": clean,
        "tool": res.get("tool", "osint"),
        "count": len(rows),
        "results": rows,
        "csv_path": csv_path,
        "message": "",
    }
