import os
import pandas as pd
from services.report_generator import generate_pdf_report

def test_pdf():
    # Mock data for Twitter/News (no charts, standard format)
    df_news = pd.DataFrame({
        "sumber": ["Kompas", "Detik", "TwitterUser1", "TwitterUser2"],
        "judul": ["Berita 1", "Berita 2", "-", "-"],
        "ringkasan": ["Ringkasan 1", "Ringkasan 2", "Tweet 1", "Tweet 2"],
        "link": ["http://link1", "http://link2", "http://tw1", "http://tw2"],
        "tanggal": ["2026-06-13", "2026-06-13", "2026-06-13", "2026-06-13"],
        "content": ["Narasi berita panjang sekali", "Narasi kedua", "Tweet kritis terhadap kebijakan", "Tweet mendukung"],
        "username": ["-", "-", "User1", "User2"]
    })

    # Mock data for Instagram (has charts)
    df_ig = pd.DataFrame({
        "caption": ["Postingan IG 1", "Postingan IG 2", "Postingan IG 3", "Postingan IG 4"],
        "like_count": [100, 200, 300, 400],
        "comment_count": [10, 20, 30, 40],
        "engagement": [110, 220, 330, 440],
        "username": ["ig_user1", "ig_user2", "ig_user3", "ig_user4"],
        "post_url": ["http://ig1", "http://ig2", "http://ig3", "http://ig4"],
        "date": ["2026-06-10", "2026-06-11", "2026-06-12", "2026-06-13"]
    })

    os.makedirs("output/test", exist_ok=True)
    
    print("Testing News Basic...")
    generate_pdf_report(df_news, "KeywordNews", tier="basic", lang="id", output_dir="output/test")
    
    print("Testing News Premium...")
    generate_pdf_report(df_news, "KeywordNews", tier="premium", lang="en", output_dir="output/test")

    print("Testing IG Basic...")
    generate_pdf_report(df_ig, "KeywordIG", tier="basic", lang="id", output_dir="output/test")
    
    print("Testing IG Premium...")
    generate_pdf_report(df_ig, "KeywordIG", tier="premium", lang="en", output_dir="output/test")

    print("ALL TESTS PASSED")

if __name__ == "__main__":
    test_pdf()
