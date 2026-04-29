import sqlite3
import psycopg2
from psycopg2 import extras
import os
import json
import logging
from cryptography.fernet import Fernet
from dotenv import load_dotenv

# Import definitions from the app to ensure Golden Schema consistency
import sys
sys.path.append(os.getcwd())
from app.database.db_manager import (
    RAW_COLUMNS, INSIGHTS_COLUMNS, COL_TYPES, 
    TEXT_COLS, NULLABLE_NUMERIC_COLS, ENCRYPTED_COLS
)

# Load configuration
load_dotenv()

# Setup Encryption
MASTER_KEY = os.getenv("FINOPS_MASTER_KEY")
if not MASTER_KEY:
    print(" [!] ERROR: FINOPS_MASTER_KEY not found in .env.")
    exit(1)
cipher = Fernet(MASTER_KEY.encode())

def encrypt(val: str) -> str:
    if not val or str(val).lower() in ("nan", "none", ""): return val
    return cipher.encrypt(str(val).encode()).decode()

def get_pg_conn():
    return psycopg2.connect(
        host=os.getenv("POSTGRES_HOST"),
        database=os.getenv("POSTGRES_DB"),
        user=os.getenv("POSTGRES_USER"),
        password=os.getenv("POSTGRES_PASSWORD"),
        port=os.getenv("POSTGRES_PORT")
    )

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SQLITE_PATH = os.path.join(BASE_DIR, "data", "finops.db")

def migrate():
    if not os.path.exists(SQLITE_PATH):
        print(f" [!] SQLite database not found at {SQLITE_PATH}.")
        return

    print(f" [*] Beginning Elite Migration to PostgreSQL (Golden Schema Mode)...")
    
    sl_conn = sqlite3.connect(SQLITE_PATH)
    sl_conn.row_factory = sqlite3.Row
    pg_conn = get_pg_conn()
    
    try:
        # 1. Migrate Registry
        print(" [*] Step 1: Migrating BU Registry...")
        sl_registry = sl_conn.execute("SELECT * FROM _bu_registry").fetchall()
        with pg_conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS _bu_registry (
                    bu_name      TEXT PRIMARY KEY,
                    table_prefix TEXT NOT NULL,
                    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_upload  TIMESTAMP,
                    last_analyse TIMESTAMP,
                    last_accuracy REAL,
                    performance_metadata TEXT
                )
            """)
            cur.execute("DELETE FROM _bu_registry")
            for row in sl_registry:
                cur.execute("""
                    INSERT INTO _bu_registry (bu_name, table_prefix, created_at, last_upload, last_analyse, last_accuracy, performance_metadata)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                """, (row['bu_name'], row['table_prefix'], row['created_at'], row['last_upload'], row['last_analyse'], row['last_accuracy'], row['performance_metadata']))
        pg_conn.commit()

        # 2. Migrate BU Data Tables
        for bu_row in sl_registry:
            prefix = bu_row['table_prefix']
            bu_name = bu_row['bu_name']
            print(f" [*] Step 2: Processing Business Unit: {bu_name}")

            # Migrate _raw, _insights, and _forecasts
            table_configs = [
                ('_raw', RAW_COLUMNS),
                ('_insights', INSIGHTS_COLUMNS),
                ('_forecasts', INSIGHTS_COLUMNS)
            ]

            for suffix, golden_cols in table_configs:
                table = f"{prefix}{suffix}"
                
                # Check if it exists in SQLite
                exists = sl_conn.execute(f"SELECT name FROM sqlite_master WHERE type='table' AND name='{table}'").fetchone()
                if not exists: continue

                print(f"     -> Synchronizing {table} with Golden Schema...")
                
                # ── Create PG Table strictly using Golden Schema ──────────────
                ddl = []
                for c in golden_cols:
                    ctype = COL_TYPES.get(c, "DOUBLE PRECISION DEFAULT 0.0")
                    if c in ["Date", "BU_ID"]: ctype = "TEXT"
                    # Fix type mappings for Postgres
                    if "REAL" in ctype: ctype = ctype.replace("REAL", "DOUBLE PRECISION")
                    if "TEXT" in ctype: ctype = "TEXT"
                    ddl.append(f"\"{c}\" {ctype}")
                
                with pg_conn.cursor() as cur:
                    # Note: We use "Date" and "BU_ID" with quotes in PK definition
                    cur.execute(f"DROP TABLE IF EXISTS \"{table}\"") # Clean slate for migration
                    cur.execute(f"CREATE TABLE \"{table}\" ({', '.join(ddl)}, PRIMARY KEY (\"Date\", \"BU_ID\"))")
                    
                    # ── Fetch & Map Data (Allowing for SQLite column mismatches) ──
                    sl_rows = sl_conn.execute(f"SELECT * FROM \"{table}\"").fetchall()
                    if not sl_rows: continue
                    
                    placeholders = ", ".join(["%s"] * len(golden_cols))
                    cols_str = ", ".join([f'"{c}"' for c in golden_cols])
                    insert_sql = f"INSERT INTO \"{table}\" ({cols_str}) VALUES ({placeholders})"
                    
                    batch_data = []
                    for s_row in sl_rows:
                        r = dict(s_row)
                        pg_row = []
                        for c in golden_cols:
                            val = r.get(c)
                            # Apply defaults for missing SQLite columns
                            if val is None:
                                val = None if c in TEXT_COLS or c in NULLABLE_NUMERIC_COLS else 0.0
                            
                            # Apply Encryption
                            if c in ENCRYPTED_COLS:
                                val = encrypt(str(val))
                            pg_row.append(val)
                        batch_data.append(pg_row)
                    
                    cur.executemany(insert_sql, batch_data)
                pg_conn.commit()

        print(" [OK] Elite Migration Complete. PostgreSQL is now your Golden Source.")

    except Exception as e:
        print(f" [!] CRITICAL MIGRATION ERROR: {e}")
        pg_conn.rollback()
    finally:
        sl_conn.close()
        pg_conn.close()

if __name__ == "__main__":
    migrate()
