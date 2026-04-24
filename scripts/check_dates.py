
import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def check_dates():
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        user=os.getenv("POSTGRES_USER", "admin"),
        password=os.getenv("POSTGRES_PASSWORD", "password123"),
        database=os.getenv("POSTGRES_DB", "finops")
    )
    cur = conn.cursor()
    
    cur.execute("SELECT MIN(\"Date\"), MAX(\"Date\") FROM group_insights_view;")
    res = cur.fetchone()
    print(f"\n--- DATA TIMELINE ---")
    print(f" [DB] Earliest Record: {res[0]}")
    print(f" [DB] Latest Record:   {res[1]}")
    
    conn.close()

if __name__ == "__main__":
    check_dates()
