
import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def get_schema():
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        user=os.getenv("POSTGRES_USER", "admin"),
        password=os.getenv("POSTGRES_PASSWORD", "password123"),
        database=os.getenv("POSTGRES_DB", "finops")
    )
    cur = conn.cursor()
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_name = '_bu_registry' ORDER BY ordinal_position;")
    cols = cur.fetchall()
    print("\n--- _BU_REGISTRY COLUMNS ---")
    for c in cols:
        print(f" - {c[0]}")
    conn.close()

if __name__ == "__main__":
    get_schema()
