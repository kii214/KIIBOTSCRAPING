import sys
import os

# Menambahkan parent directory agar dapat mengimport config
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from database.models import Base
from database.crud import engine

def migrate():
    print("Membuat tabel di database...")
    Base.metadata.create_all(bind=engine)
    print("Tabel berhasil dibuat!")

if __name__ == "__main__":
    migrate()
