
import os
import psycopg2
from dotenv import load_dotenv

load_dotenv()

def rebuild_views():
    try:
        conn = psycopg2.connect(
            host=os.getenv("POSTGRES_HOST", "localhost"),
            user=os.getenv("POSTGRES_USER", "admin"),
            password=os.getenv("POSTGRES_PASSWORD", "password123"),
            database=os.getenv("POSTGRES_DB", "finops")
        )
        cur = conn.cursor()
        
        # 1. Get all prefixes from registry
        cur.execute("SELECT table_prefix FROM _bu_registry;")
        prefixes = [r[0] for r in cur.fetchall()]
        
        if not prefixes:
            print(" [!] No prefixes found in registry.")
            return

        print(f" [DB] Rebuilding views for {len(prefixes)} units...")
        
        # 2. Build Master Insights View
        insights_union = " UNION ALL ".join([f'SELECT * FROM "{p}_insights"' for p in prefixes])
        cur.execute(f"CREATE OR REPLACE VIEW group_insights_view AS {insights_union}")
        
        # 3. Build Master Forecasts View
        forecasts_union = " UNION ALL ".join([f'SELECT * FROM "{p}_forecasts"' for p in prefixes])
        cur.execute(f"CREATE OR REPLACE VIEW group_forecasts_view AS {forecasts_union}")
        
        conn.commit()
        print(" [SUCCESS] Master Views REBUILT and SYNCHRONIZED.")
        conn.close()
    except Exception as e:
        print(f" [ERR] View rebuild failed: {str(e)}")

if __name__ == "__main__":
    rebuild_views()
