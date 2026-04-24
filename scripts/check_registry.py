
import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def check_registry():
    try:
        conn = psycopg2.connect(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            user=os.getenv("POSTGRES_USER", "admin"),
            password=os.getenv("POSTGRES_PASSWORD", "password123"),
            database=os.getenv("POSTGRES_DB", "finops")
        )
        cur = conn.cursor()
        
        cur.execute("SELECT * FROM _bu_registry;")
        rows = cur.fetchall()
        print("\n--- REGISTERED BUSINESS UNITS ---")
        for r in rows:
            print(f" ID: {r[0]} | Name: {r[1]:<30} | Prefix: {r[2]}")
        
        conn.close()
    except Exception as e:
        print(f" [ERR] Registry check failed: {str(e)}")

if __name__ == "__main__":
    check_registry()
