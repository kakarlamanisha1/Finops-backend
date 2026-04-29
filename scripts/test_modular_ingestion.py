import os
import sys
import pandas as pd

# Add the app directory to the path
sys.path.append(os.getcwd())

from app.core.pipeline import FinancialPipeline
from app.database.db_manager import DatabaseManager

def test_bank_receipt_flow():
    # 1. Create a dummy version of your screenshot
    data = [{
        'Company': 'C232',
        'Bank Nam': 'HDFC Bank',
        'Account N': 'ACC10000',
        'Currency': 'INR',
        'Date': '2026-04-27',
        'Daily Rece': 11846,
        'FX Rate': 0.0188,
        'Receipts (USD)': 222.70
    }]
    path = "data/test_receipt.csv"
    if not os.path.exists("data"): os.makedirs("data")
    pd.DataFrame(data).to_csv(path, index=False)

    print(" [Test] Running Ingestion for C232 Bank Receipt...")
    
    # 2. Run the Ingestion Pipeline
    pipeline = FinancialPipeline()
    result = pipeline.run(path)
    print(f" [Test] Pipeline Detection: {result.get('module', 'None')}")

    # 3. Query the Database to confirm
    db = DatabaseManager()
    conn = db._conn()
    cur = conn.cursor()
    
    # Check the new V6 table
    cur.execute("SELECT bu_id, amount, description FROM cash_transactions WHERE bu_id = 'C232' ORDER BY id DESC LIMIT 1")
    row = cur.fetchone()
    
    if row:
        print(f"\n [✓] SUCCESS: Data correctly stored in V6 Hierarchical Schema!")
        print(f"     -> BU: {row[0]}")
        print(f"     -> Amount: ${row[1]}")
        print(f"     -> Source Info: {row[2]}")
    else:
        print("\n [!] ERROR: Data missing from ledger. Check pipeline mapping.")

    # Cleanup
    if os.path.exists(path): os.remove(path)

if __name__ == "__main__":
    test_bank_receipt_flow()
