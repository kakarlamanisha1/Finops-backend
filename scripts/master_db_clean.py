import os
import psycopg2
from cryptography.fernet import Fernet
from dotenv import load_dotenv

def purge_encryption():
    load_dotenv()
    user = os.getenv('POSTGRES_USER', 'admin')
    pwd = os.getenv('POSTGRES_PASSWORD', 'password123')
    host = os.getenv('POSTGRES_HOST', 'localhost')
    port = os.getenv('POSTGRES_PORT', '5432')
    db = os.getenv('POSTGRES_DB', 'finops')
    
    key = os.getenv('FINOPS_MASTER_KEY')
    if not key:
        print("Error: FINOPS_MASTER_KEY not found.")
        return
    cipher = Fernet(key.encode())
    
    conn = psycopg2.connect(user=user, password=pwd, host=host, port=port, database=db)
    conn.autocommit = True
    cur = conn.cursor()

    # 1. Get ALL tables
    cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
    tables = [r[0] for r in cur.fetchall()]

    print(f"Purging encryption from {len(tables)} tables...")

    for table in tables:
        try:
            # Check if columns exist
            cur.execute(f"SELECT column_name FROM information_schema.columns WHERE table_name = '{table}'")
            cols = [c[0].lower() for c in cur.fetchall()]
            
            target_cols = [c for c in cols if c in ['bu_name', 'bu_id', 'entity']]
            if not target_cols:
                continue

            for col in target_cols:
                # Find only things that look like Fernet tokens
                cur.execute(f"SELECT DISTINCT {col} FROM {table} WHERE {col} LIKE 'gAAAAA%'")
                enc_vals = [v[0] for v in cur.fetchall()]
                
                for enc in enc_vals:
                    try:
                        real = cipher.decrypt(enc.encode()).decode()
                        cur.execute(f"UPDATE {table} SET {col} = %s WHERE {col} = %s", (real, enc))
                        print(f"  [+] Decrypted {enc[:10]}... -> {real}")
                    except Exception as e:
                        print(f"  [!] Failed to decrypt {enc[:10]}...: {e}")
                        continue
            print(f"[OK] Cleaned table: {table}")
        except Exception as e:
            print(f"[X] Error processing {table}: {e}")

    cur.close()
    conn.close()
    print("\n--- DATABASE FULLY UNMASKED AND CLEANED ---")

if __name__ == '__main__':
    purge_encryption()
