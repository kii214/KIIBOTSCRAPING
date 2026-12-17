import os
import logging
from logging.handlers import RotatingFileHandler

LOGS_DIR = "./logs"
os.makedirs(LOGS_DIR, exist_ok=True)

# Format log
log_formatter = logging.Formatter('%(asctime)s | %(levelname)s | %(message)s')

# Root Logger
logger = logging.getLogger("unified")
logger.setLevel(logging.INFO)

# Rotating File Handler (Max 5MB per file, simpan 3 file backup)
file_handler = RotatingFileHandler(
    os.path.join(LOGS_DIR, 'bot.log'),
    maxBytes=5*1024*1024,
    backupCount=3,
    encoding='utf-8'
)
file_handler.setFormatter(log_formatter)
file_handler.setLevel(logging.INFO)

# Error File Handler (Khusus Error)
error_handler = RotatingFileHandler(
    os.path.join(LOGS_DIR, 'error.log'),
    maxBytes=5*1024*1024,
    backupCount=3,
    encoding='utf-8'
)
error_handler.setFormatter(log_formatter)
error_handler.setLevel(logging.ERROR)

# Console Handler
console_handler = logging.StreamHandler()
console_handler.setFormatter(log_formatter)
console_handler.setLevel(logging.INFO)

# Hindari duplikasi handler jika modul diimport berkali-kali
if not logger.handlers:
    logger.addHandler(file_handler)
    logger.addHandler(error_handler)
    logger.addHandler(console_handler)

def get_logger():
    return logger
