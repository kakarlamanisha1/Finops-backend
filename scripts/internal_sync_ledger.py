import os
import sys
import psycopg2

sys.path.append(os.getcwd())
from app.database.db_manager import DatabaseManager

def sync_v6():
    db = DatabaseManager()
    conn = db._conn()
    cur = conn.cursor()

    print(" [Sync] Building Hierarchical Registry...")
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_name LIKE '%_raw'")
    raw_tables = [r[0] for r in cur.fetchall()]
    
    for tbl in raw_tables:
        bu_id = tbl.replace("_raw", "")
        if bu_id.lower() in ('finsight_general', 'global_ingestion'): continue
        cur.execute("""
            INSERT INTO dim_business_units (bu_id, bu_name, parent_group)
            VALUES (%s, %s, 'Zamil Group') ON CONFLICT (bu_id) DO NOTHING
        """, (bu_id, bu_id.replace("_", " ").title()))

    print(" [Sync] Mapping Hierarchical Ledger (Direct SQL)...")
    for tbl in raw_tables:
        bu_id = tbl.replace("_raw", "")
        if bu_id.lower() in ('finsight_general', 'global_ingestion'): continue
        
        # GL Entries
        cur.execute(f"INSERT INTO gl_entries (bu_id, date, amount, account_code, account_name) SELECT '{bu_id}', \"Date\", \"Net_Revenue\", 'REV_100', 'Revenue' FROM {tbl} WHERE \"Net_Revenue\" > 0 ON CONFLICT DO NOTHING")
        cur.execute(f"INSERT INTO gl_entries (bu_id, date, amount, account_code, account_name) SELECT '{bu_id}', \"Date\", \"COGS\", 'EXP_200', 'COGS' FROM {tbl} WHERE \"COGS\" > 0 ON CONFLICT DO NOTHING")
        
        # Cash Entries (description instead of bank_account)
        cur.execute(f"INSERT INTO cash_transactions (bu_id, date, amount, description) SELECT '{bu_id}', \"Date\", \"Cash_Inflow\", 'Main Bank Inflow' FROM {tbl} WHERE \"Cash_Inflow\" > 0 ON CONFLICT DO NOTHING")

    conn.commit()
    conn.close()
    print(" [✓] SYNC COMPLETE.")

if __name__ == "__main__":
    sync_v6()
