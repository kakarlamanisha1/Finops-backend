import os
import psycopg2
from dotenv import load_dotenv

def wipe_database():
    load_dotenv()
    user = os.getenv('POSTGRES_USER', 'admin')
    pwd = os.getenv('POSTGRES_PASSWORD', 'password123')
    host = os.getenv('POSTGRES_HOST', 'localhost')
    port = os.getenv('POSTGRES_PORT', '5432')
    db = os.getenv('POSTGRES_DB', 'finops')

    try:
        conn = psycopg2.connect(user=user, password=pwd, host=host, port=port, database=db)
        conn.autocommit = True
        cur = conn.cursor()
        
        # 1. Get all public base tables (exclude views)
        cur.execute("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public' 
            AND table_type = 'BASE TABLE'
        """)
        tables = [r[0] for r in cur.fetchall()]
        
        print(f"Truncating {len(tables)} tables...")
        for t in tables:
            cur.execute(f'TRUNCATE TABLE "{t}" CASCADE')
            print(f"  [+] {t} cleared")
        
        cur.close()
        conn.close()
        print("\n--- DATABASE IS NOW BLANK AND READY FOR DATA ---")
    except Exception as e:
        print(f"Error wiping DB: {e}")

if __name__ == '__main__':
    wipe_database()
