import os
import sys
sys.path.append(os.getcwd())
from app.database.db_manager import DatabaseManager
def audit():
    db = DatabaseManager()
    conn = db._conn()
    cur = conn.cursor()
    for tbl in ['zamil_trading_insights', 'c232_insights']:
        cur.execute(f"SELECT column_name, data_type FROM information_schema.columns WHERE table_name = '{tbl}'")
        res = cur.fetchall()
        print(f"\nTABLE: {tbl}")
        for r in res: print(f"  {r[0]}: {r[1]}")
if __name__ == '__main__': audit()
