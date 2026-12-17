import os

def split_file():
    with open("bot_all_in_one_fixed.py", "r", encoding="utf-8") as f:
        lines = f.readlines()

    os.makedirs("modules", exist_ok=True)
    
    # Define sections
    # 0 to 460: setup (will be discarded or moved to config/logger/db manually)
    # 461 (CELL 4) to 1276: scrapers
    # 1277 (CELL 8) to 1977: executive
    # 1978 (CELL 10+11) to 3499: handlers
    # 3500 (CELL 12) to end: main
    
    scrapers_code = []
    exec_code = []
    handlers_code = []
    main_code = []
    
    mode = "none"
    for line in lines:
        if "# CELL 4: News RSS Scraper" in line:
            mode = "scrapers"
        elif "# CELL 8: Executive Summary" in line:
            mode = "exec"
        elif "# CELL 10+11: ✅ FULL HANDLER" in line:
            mode = "handlers"
        elif "# CELL 12: 🚀 JALANKAN SEMUA BOT" in line:
            mode = "main"
            
        if mode == "scrapers":
            scrapers_code.append(line)
        elif mode == "exec":
            exec_code.append(line)
        elif mode == "handlers":
            handlers_code.append(line)
        elif mode == "main":
            main_code.append(line)
            
    with open("modules/scrapers_raw.py", "w", encoding="utf-8") as f:
        f.writelines(scrapers_code)
    with open("modules/executive_raw.py", "w", encoding="utf-8") as f:
        f.writelines(exec_code)
    with open("modules/handlers_raw.py", "w", encoding="utf-8") as f:
        f.writelines(handlers_code)
    with open("bot_raw.py", "w", encoding="utf-8") as f:
        f.writelines(main_code)

if __name__ == "__main__":
    split_file()
