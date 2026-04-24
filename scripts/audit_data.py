
import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def audit_rows():
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        user=os.getenv("POSTGRES_USER", "admin"),
        password=os.getenv("POSTGRES_PASSWORD", "password123"),
        database=os.getenv("POSTGRES_DB", "finops")
    )
    cur = conn.cursor()
    
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_name LIKE '%_insights';")
    tables = [t[0] for t in cur.fetchall()]
    
    print("\n--- DATA DENSITY REPORT (Insights) ---")
    for t in sorted(tables):
        cur.execute(f"SELECT COUNT(*) FROM {t};")
        count = cur.fetchone()[0]
        print(f" [DB] {t.ljust(40)} : {count} records")
        
    print("\n--- VIEW AUDIT ---")
    try:
        cur.execute("SELECT COUNT(*) FROM group_insights_view;")
        v_count = cur.fetchone()[0]
        print(f" [View] group_insights_view total records: {v_count}")
    except Exception as e:
        print(f" [!] View Error: {e}")

    conn.close()

if __name__ == "__main__":
    audit_rows()
