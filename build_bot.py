"""
build_bot.py — Script untuk menyiapkan bot.py dari bot_all_in_one_fixed.py

Cara kerja:
  - bot_all_in_one_fixed.py adalah file master (sumber kebenaran)
  - Script ini menyalinnya menjadi bot.py yang dipakai oleh systemd service
  - Tidak ada transformasi kode — file disalin apa adanya
"""
import os
import shutil


def build_bot():
    src = "bot_all_in_one_fixed.py"
    dst = "bot.py"

    if not os.path.exists(src):
        print(f"❌ File {src} tidak ditemukan!")
        return

    shutil.copy2(src, dst)
    size_kb = os.path.getsize(dst) // 1024
    print(f"✅ bot.py berhasil dibuat dari {src} ({size_kb} KB)")
    print("   Siap dijalankan via: python3 bot.py <bot_type>")
    print("   Contoh: python3 bot.py news | python3 bot.py tiktok")


if __name__ == "__main__":
    build_bot()
