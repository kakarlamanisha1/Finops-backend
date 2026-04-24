
import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def master_sync():
    try:
        conn = psycopg2.connect(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            user=os.getenv("POSTGRES_USER", "admin"),
            password=os.getenv("POSTGRES_PASSWORD", "password123"),
            database=os.getenv("POSTGRES_DB", "finops")
        )
        cur = conn.cursor()
        
        # 1. Identify all prefixes from existing tables
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_name LIKE '%_insights';")
        potential_prefixes = [t[0].replace("_insights", "") for t in cur.fetchall()]
        
        print(f"\n [DB] Found {len(potential_prefixes)} potential business units.")
        
        # 2. Force register missing ones
        for p in potential_prefixes:
            # Format BU Name from prefix (e.g. 'e_commerce' -> 'E-Commerce')
            bu_name = p.replace("_", " ").title()
            if "E Commerce" in bu_name: bu_name = "E-Commerce"
            
            cur.execute("INSERT INTO _bu_registry (bu_name, table_prefix) VALUES (%s, %s) ON CONFLICT (bu_name) DO NOTHING;", (bu_name, p))
            print(f" [+] Registered/Verified: {bu_name} (prefix: {p})")
            
        conn.commit()
        
        # 3. Trigger the Unified View Sync
        from app.database.db_manager import DatabaseManager
        db = DatabaseManager()
        db.sync_unified_views()
        
        print("\n [SUCCESS] Master Registry & Views synchronized.")
        conn.close()
    except Exception as e:
        print(f" [ERR] Sync failed: {str(e)}")

if __name__ == "__main__":
    master_sync()
