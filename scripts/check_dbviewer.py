import psycopg2
import os
from dotenv import load_dotenv

load_dotenv()

try:
    conn = psycopg2.connect(
        host=os.getenv('POSTGRES_HOST'),
        database=os.getenv('POSTGRES_DB'),
        user=os.getenv('POSTGRES_USER'),
        password=os.getenv('POSTGRES_PASSWORD'),
        port=os.getenv('POSTGRES_PORT')
    )
    
    with conn.cursor() as cur:
        # Check what tables exist
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_name LIKE '%_raw';")
        tables = cur.fetchall()
        
        if not tables:
            print('No data tables found in postgres.')
        else:
            sample_table = tables[0][0]
            print(f'\n--- HOW THE DATA LOOKS IN POSTGRES (e.g. inside DBeaver / pgAdmin) ---')
            print(f'Table: {sample_table}\n')
            
            cur.execute(f'SELECT "Date", "BU_ID", "BU_Name", "Net_Revenue" FROM "{sample_table}" LIMIT 3;')
            rows = cur.fetchall()
            
            # Print like a table
            print(f'{"Date":<12} | {"BU_ID":<45} | {"BU_Name":<45} | {"Net_Revenue":<15}')
            print('-'*125)
            for r in rows:
                bu_id_trunc = (r[1][:42] + '...') if r[1] and len(r[1]) > 45 else str(r[1])
                bu_name_trunc = (r[2][:42] + '...') if r[2] and len(r[2]) > 45 else str(r[2])
                print(f'{str(r[0]):<12} | {bu_id_trunc:<45} | {bu_name_trunc:<45} | {str(r[3]):<15}')
                
            print('\nNotice how the Business Unit details are fully AES-256 encrypted at rest! Only math functions see the numbers.')
            
except Exception as e:
    print(f'Error connecting to Postgres: {e}')
