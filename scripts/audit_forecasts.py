
import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def audit_forecasts():
    try:
        conn = psycopg2.connect(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            user=os.getenv("POSTGRES_USER", "admin"),
            password=os.getenv("POSTGRES_PASSWORD", "password123"),
            database=os.getenv("POSTGRES_DB", "finops")
        )
        cur = conn.cursor()
        
        # 1. Check unit names in Forecasts
        print("\n--- FORECAST DATA INVENTORY ---")
        cur.execute("SELECT \"BU_Name\", COUNT(*) FROM group_forecasts_view GROUP BY 1 ORDER BY 2 DESC;")
        rows = cur.fetchall()
        if not rows:
            print(" [!] WARNING: 'group_forecasts_view' is EMPTY.")
        else:
            for r in rows:
                print(f" - BU: {r[0]:<30} | Records: {r[1]}")
        
        # 2. Check table names physically
        print("\n--- PHYSICAL FORECAST TABLES ---")
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public' AND table_name LIKE '%forecasts%';")
        tables = cur.fetchall()
        for t in tables:
            print(f" - Table Found: {t[0]}")
            
        conn.close()
    except Exception as e:
        print(f" [ERR] Audit failed: {str(e)}")

if __name__ == "__main__":
    audit_forecasts()
