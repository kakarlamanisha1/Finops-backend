
import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def audit_tables():
    conn = psycopg2.connect(
        host=os.getenv("POSTGRES_HOST", "localhost"),
        user=os.getenv("POSTGRES_USER", "admin"),
        password=os.getenv("POSTGRES_PASSWORD", "password123"),
        database=os.getenv("POSTGRES_DB", "finops")
    )
    cur = conn.cursor()
    
    # 1. Check Registry
    cur.execute("SELECT bu_name, table_prefix FROM _bu_registry;")
    registered = cur.fetchall()
    print("\n--- REGISTERED UNITS (What AI sees) ---")
    for r in registered:
        print(f" [+] {r[0]} (Prefix: {r[1]})")
        
    # 2. Check Physical Tables
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public';")
    tables = [t[0] for t in cur.fetchall()]
    print("\n--- PHYSICAL INSIGHTS TABLES (Reality) ---")
    insight_tables = sorted([t for t in tables if t.endswith("_insights")])
    for it in insight_tables:
        print(f" [DB] Found: {it}")
        
    conn.close()

if __name__ == "__main__":
    audit_tables()
