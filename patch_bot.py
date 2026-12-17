import os

bot_file = "bot.py"
if not os.path.exists(bot_file):
    print("❌ bot.py tidak ditemukan!")
    exit(1)

with open(bot_file, "r", encoding="utf-8") as f:
    content = f.read()

# Cari bagian async def main():
if "async def main():" not in content:
    print("❌ Fungsi main() tidak ditemukan!")
    exit(1)

main_start = content.find("async def main():")

new_main = """async def main():
    import sys
    target_bot = sys.argv[1].lower() if len(sys.argv) > 1 else "all"

    if not TELEGRAM_BOT_TOKENS:
        raise ValueError("TELEGRAM_BOT_TOKENS kosong! Isi token di Cell 2.")

    # Pastikan panjang BOT_TYPES = TELEGRAM_BOT_TOKENS
    labels = list(BOT_LABELS)
    types  = list(BOT_TYPES)
    while len(labels) < len(TELEGRAM_BOT_TOKENS): labels.append(f"Bot-{len(labels)+1}")
    while len(types)  < len(TELEGRAM_BOT_TOKENS): types.append("news")

    if target_bot == "all":
        keep_alive_start()

    print("=" * 50)
    if target_bot == "all":
        print("🚀 UNIFIED SCRAPER BOT — MULTI BOT LAUNCHER")
    else:
        print(f"🚀 SCRAPER BOT — SINGLE LAUNCHER [{target_bot.upper()}]")
    print("=" * 50)
    print(f"   Admin IDs    : {ADMIN_IDS}")
    print(f"   Harga/token  : Rp {PRICE_PER_TOKEN:,}")
    print(f"   Data/token   : {DATA_PER_TOKEN}")
    print(f"   Max token    : {MAX_TOKEN_PER_ORDER}")
    print(f"   Trial tokens : {TRIAL_TOKENS}")
    print(f"   Waktu (WIB)  : {now_wib_str()}")
    print(f"   Output dir   : {OUTPUT_DIR}")
    print("-" * 50)
    print("🔧 Memulai bot:")

    apps = []
    for i, (token, label, btype) in enumerate(zip(TELEGRAM_BOT_TOKENS, labels, types), start=1):
        if target_bot != "all" and btype != target_bot:
            continue
        if not token:
            continue
            
        app = build_app(token, label, btype)
        apps.append(app)
        await start_app(app, i, label, btype)

    print("-" * 50)
    print(f"✅ {len(apps)} bot aktif!")
    print("   Bot berjalan... Ctrl+C untuk berhenti.")
    print("=" * 50)

    try:
        import asyncio
        while True:
            await asyncio.sleep(60)
    except (KeyboardInterrupt, asyncio.CancelledError):
        print("\\n⏹️  Menghentikan bot...")
    finally:
        for app in apps:
            await stop_app(app)
        print("✅ Semua bot berhasil dihentikan.")

# ── Jalankan ──────────────────────────────────────────────────────────
if __name__ == "__main__":
    import asyncio
    asyncio.get_event_loop().run_until_complete(main())
"""

# Ganti seluruh bagian bawah script dimulai dari async def main():
updated_content = content[:main_start] + new_main

with open(bot_file, "w", encoding="utf-8") as f:
    f.write(updated_content)

print("✅ bot.py berhasil di-patch secara otomatis!")
