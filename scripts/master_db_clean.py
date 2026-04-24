import psycopg2
import os
from dotenv import load_dotenv

load_dotenv()

def master_reset():
    print("--- Starting Master Database Clean ---")
    
    host = os.getenv("POSTGRES_HOST")
    db_name = os.getenv("POSTGRES_DB", "finops")
    user = os.getenv("POSTGRES_USER", "admin")
    pw = os.getenv("POSTGRES_PASSWORD", "password123")
    port = os.getenv("POSTGRES_PORT", "5432")

    conn = psycopg2.connect(host=host, dbname=db_name, user=user, password=pw, port=port)
    conn.autocommit = True
    cur = conn.cursor()

    try:
        # Get all Business Units
        cur.execute("SELECT table_prefix FROM _bu_registry")
        prefixes = [r[0] for r in cur.fetchall()]
        
        print(f" [+] Found {len(prefixes)} Business Units to clear.")

        for p in prefixes:
            print(f"  [-] Dropping tables for '{p}'...")
            cur.execute(f'DROP TABLE IF EXISTS "{p}_raw" CASCADE')
            cur.execute(f'DROP TABLE IF EXISTS "{p}_insights" CASCADE')
            cur.execute(f'DROP TABLE IF EXISTS "{p}_forecasts" CASCADE')

        # Clear Global Registries
        print(" [+] Clearing Global Registries...")
        cur.execute("TRUNCATE TABLE _bu_registry CASCADE")
        cur.execute("TRUNCATE TABLE Email_data_Extracter CASCADE")
        cur.execute("TRUNCATE TABLE chat_history CASCADE")
        
        # Handle 'FinSight_General' specifically
        cur.execute('DROP TABLE IF EXISTS "finsight_general_raw" CASCADE')
        cur.execute('DROP TABLE IF EXISTS "finsight_general_insights" CASCADE')
        cur.execute('DROP TABLE IF EXISTS "finsight_general_forecasts" CASCADE')

        # Fallback Cleanup: Drop any table ending with _raw, _insights, _forecasts just in case
        cur.execute("""
            SELECT table_name FROM information_schema.tables 
            WHERE table_schema = 'public' 
            AND (table_name LIKE '%_raw' OR table_name LIKE '%_insights' OR table_name LIKE '%_forecasts')
        """)
        extra_tables = [r[0] for r in cur.fetchall()]
        for t in extra_tables:
            print(f"  [-] Scrubbing orphaned table '{t}'...")
            cur.execute(f'DROP TABLE IF EXISTS "{t}" CASCADE')

        print("\nDATABASE IS NOW COMPLETELY CLEAN.")
        print("Note: If you want to re-ingest OLD emails, delete 'delta_link.txt' before starting.")

    except Exception as e:
        print(f"Error: {e}")
    finally:
        cur.close()
        conn.close()

if __name__ == "__main__":
    master_reset()
