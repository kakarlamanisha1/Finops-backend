import sqlite3
import os
import re
import json
import time
import logging
from typing import List, Dict, Any, Optional
from cryptography.fernet import Fernet
import psycopg2
from psycopg2 import extras, sql
from dotenv import load_dotenv

# Load env in case it's not loaded yet
load_dotenv()

# Absolute database path for SQLite (deprecated but kept for migration)
import threading
from typing import List, Dict, Any

# Absolute database path
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_PATH = os.path.join(BASE_DIR, "data", "finops_v3.db") # V3 for clean start

_init_lock = threading.Lock()

# ─── Encryption Setup ────────────────────────────────────────────────────────
MASTER_KEY = os.getenv("FINOPS_MASTER_KEY")
if not MASTER_KEY:
    # Fallback to a temporary key if none provided (not recommended for production)
    logging.warning(" [!] FINOPS_MASTER_KEY not found in .env. Using insecure fallback.")
    _cipher = Fernet(Fernet.generate_key())
else:
    _cipher = Fernet(MASTER_KEY.encode())

def encrypt_val(val: Optional[str]) -> Optional[str]:
    if val is None or not str(val).strip(): return val
    return _cipher.encrypt(str(val).encode()).decode()

def decrypt_val(val: Optional[str]) -> Optional[str]:
    if val is None or not str(val).strip(): return val
    try:
        return _cipher.decrypt(str(val).encode()).decode()
    except Exception:
        return val # return as-is if decryption fails (likely not encrypted)

# ─── Column Definitions ──────────────────────────────────────────────────────
RAW_COLUMNS = [
    "Date", "BU_ID", "BU_Name",
    "Net_Revenue", "Target_Revenue", "Forecast_Revenue",
    "COGS", "OpEx", "Fixed_Cost", "Variable_Cost", "Travel_Exp",
    "Cash_Inflow", "Cash_Outflow",
    "Receivables", "Payables", "Inventory",
    "Credit_Sales", "Credit_Purchases",
]

# ─── Master Insights Table Columns ───────────────────────────────────────────
INSIGHTS_COLUMNS = [
    "Date", "BU_ID", "Processing_Status",
    "Net_Revenue", "Target_Revenue", "Forecast_Revenue",
    "Forecast_Lower", "Forecast_Upper", "Forecast_Uncertainty",
    "Forecast_Explanation", "Feature_Importance",
    "Revenue_vs_Target_Percentage",
    "EBITDA", "EBITDA_Percentage",
    "Net_Profit", "Net_Profit_Percentage", "Margin_Bridge",
    "Cash_Inflow", "Cash_Outflow", "Net_Cash_Flow", "Liquidity_Status",
    "Receivables", "Payables", "Inventory",
    "Working_Capital", "DSO", "DPO", "Inventory_Days",
    "COGS", "OpEx", "Fixed_Cost", "Variable_Cost", "Travel_Exp",
    "Anomaly_Travel_Flag", "Anomaly_Structural_Flag",
    "Forecast_Accuracy", "Variance_Amount", "Variance_Percentage",
    "Risk_Severity", "Risk_Alert_Type", "Risk_Description",
    "Revenue_Growth_Percentage", "Scenario_Profit_Impact",
    "Data_Confidence_Score", "OCR_Confidence", "AI_Summary"
]

COL_TYPES = {
    "Date": "TEXT", "BU_ID": "TEXT", "BU_Name": "TEXT", "Processing_Status": "TEXT",
    "Forecast_Explanation": "TEXT", "Feature_Importance": "TEXT",
    "Liquidity_Status": "TEXT", "Risk_Severity": "TEXT",
    "Risk_Alert_Type": "TEXT", "Risk_Description": "TEXT",
    "AI_Summary": "TEXT", "Anomaly_Travel_Flag": "INTEGER DEFAULT 0",
    "Anomaly_Structural_Flag": "INTEGER DEFAULT 0"
}

TEXT_COLS = {
    "Date", "BU_ID", "BU_Name", "Processing_Status", "Forecast_Explanation",
    "Feature_Importance", "Liquidity_Status", "Risk_Severity",
    "Risk_Alert_Type", "Risk_Description", "AI_Summary",
}

NULLABLE_NUMERIC_COLS = {
    "Forecast_Accuracy", "Data_Confidence_Score", "OCR_Confidence",
}

ENCRYPTED_COLS = {"BU_Name", "BU_ID"} # Sensitive identifiers

def _safe_table_name(bu_name: str) -> str:
    """Sanitize BU name into a safe table name prefix."""
    safe = re.sub(r"[^a-zA-Z0-9_]", "_", bu_name.strip()).lower()
    return safe

class DatabaseManager:
    _instance = None

    def __new__(cls):
        if cls._instance is None:
            with _init_lock:
                if cls._instance is None:
                    cls._instance = super(DatabaseManager, cls).__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        self.use_postgres = os.getenv("POSTGRES_HOST") is not None
        if not self.use_postgres:
            os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        if getattr(self, '_initialized', False): return
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        self._init_db()
        self._initialized = True

    def _conn(self):
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self):
        print(f" [DB] Initializing Core: {DB_PATH}")
        try:
            with self._conn() as conn:
                conn.execute("PRAGMA journal_mode=WAL")
                conn.execute("PRAGMA synchronous=NORMAL")
                
                # 1. Primary Registry
                conn.execute("""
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
                
                # 2. Email Extraction Queue
                conn.execute("""
                    CREATE TABLE IF NOT EXISTS Email_data_Extracter (
                        id              TEXT PRIMARY KEY,
                        source_file     TEXT NOT NULL,
                        source_type     TEXT NOT NULL,
                        source_origin   TEXT NOT NULL DEFAULT 'upload',
                        email_subject   TEXT,
                        email_sender    TEXT,
                        email_received  TEXT,
                        bu_hint         TEXT,
                        raw_payload     TEXT,
                        record_count    INTEGER DEFAULT 0,
                        status          TEXT NOT NULL DEFAULT 'PENDING',
                        error_message   TEXT,
                        staged_at       TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        processed_at    TIMESTAMP
                    )
                """)
                conn.commit()
                print(" [DB] Core Tables Verified.")
        except Exception as e:
            print(f" [!] DB CRITICAL ERROR: {e}")
            raise
        self._migrate()

    def _migrate_table(self, table_name: str):
        REQUIRED = [
            ("Anomaly_Structural_Flag", "INTEGER DEFAULT 0"),
            ("Forecast_Lower", "REAL DEFAULT 0.0"),
            ("Forecast_Upper", "REAL DEFAULT 0.0"),
            ("Forecast_Uncertainty", "REAL DEFAULT 0.0"),
            ("Forecast_Explanation", "TEXT"),
            ("Feature_Importance", "TEXT"),
        ]
        if self.use_postgres:
            # Postgres migration check would be different via information_schema
            pass
        else:
            with self._conn() as conn:
                try:
                    cursor = conn.execute(f"PRAGMA table_info(\"{table_name}\")")
                    existing = [c[1] for c in cursor.fetchall()]
                    for col, ctype in REQUIRED:
                        if col not in existing:
                            conn.execute(f"ALTER TABLE \"{table_name}\" ADD COLUMN \"{col}\" {ctype}")
                except Exception as e:
                    logging.error(f" [DB] Migration error: {e}")
                conn.commit()

    def _migrate(self):
        if not self.use_postgres:
            with self._conn() as conn:
                cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND (name LIKE '%_insights' OR name LIKE '%_forecasts')")
                for row in cursor.fetchall():
                    self._migrate_table(row[0])

    def register_bu(self, bu_name: str):
        prefix = _safe_table_name(bu_name)
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO _bu_registry (bu_name, table_prefix, last_upload)
                        VALUES (%s, %s, CURRENT_TIMESTAMP)
                        ON CONFLICT(bu_name) DO UPDATE SET last_upload = CURRENT_TIMESTAMP
                    """, (bu_name, prefix))
                conn.commit()
        else:
            with self._conn() as conn:
                conn.execute("""
                    INSERT INTO _bu_registry (bu_name, table_prefix, last_upload)
                    VALUES (?, ?, CURRENT_TIMESTAMP)
                    ON CONFLICT(bu_name) DO UPDATE SET last_upload = CURRENT_TIMESTAMP
                """, (bu_name, prefix))
                conn.commit()
        
        self._create_structured_table(f"{prefix}_raw", RAW_COLUMNS, "Date, BU_ID")
        
        # Only create insights/forecasts for actual Business Units, not the General Inbox
        if prefix != "finsight_general":
            self._create_structured_table(f"{prefix}_insights", INSIGHTS_COLUMNS, "Date, BU_ID")
            self._create_structured_table(f"{prefix}_forecasts", INSIGHTS_COLUMNS, "Date, BU_ID")
        
        return prefix

    def _create_structured_table(self, table_name: str, cols: List[str], pk: str):
        ddl = []
        for c in cols:
            ctype = COL_TYPES.get(c, "REAL DEFAULT 0.0")
            if c in pk.split(", "): ctype = "TEXT"
            # Postgres types
            if self.use_postgres:
                if ctype == "REAL DEFAULT 0.0": ctype = "DOUBLE PRECISION DEFAULT 0.0"
                if ctype == "INTEGER DEFAULT 0": ctype = "INTEGER DEFAULT 0"
            ddl.append(f"\"{c}\" {ctype}")
        
        sql_stm = f"CREATE TABLE IF NOT EXISTS \"{table_name}\" ({', '.join(ddl)}, PRIMARY KEY ({pk}))"
        
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql_stm)
                conn.commit()
        else:
            with self._conn() as conn:
                conn.execute(sql_stm)
                conn.commit()
            self._migrate_table(table_name)

    def upsert_raw(self, bu_name: str, records: List[Dict]):
        prefix = self.register_bu(bu_name)
        table = f"{prefix}_raw"
        
        prepared_records = []
        for r in records:
            row = {}
            for c in RAW_COLUMNS:
                val = r.get(c, 0)
                if c in ENCRYPTED_COLS:
                    val = encrypt_val(str(val))
                row[c] = val
            prepared_records.append(row)

        if self.use_postgres:
            self._batch_upsert_postgres(table, prepared_records, RAW_COLUMNS, ["Date", "BU_ID"])
        else:
            cols_str = ", ".join([f'"{c}"' for c in RAW_COLUMNS])
            ph = ", ".join(["?"] * len(RAW_COLUMNS))
            with self._conn() as conn:
                sql_stm = f"INSERT OR REPLACE INTO \"{table}\" ({cols_str}) VALUES ({ph})"
                conn.executemany(sql_stm, [[r.get(c, 0) for c in RAW_COLUMNS] for r in prepared_records])
                conn.commit()

    def _batch_upsert_postgres(self, table: str, records: List[Dict], cols: List[str], pks: List[str]):
        if not records: return
        cols_str = ", ".join([f'"{c}"' for c in cols])
        placeholders = ", ".join(["%s"] * len(cols))
        
        update_parts = []
        for c in cols:
            if c not in pks:
                update_parts.append(f'"{c}" = EXCLUDED."{c}"')
        update_str = ", ".join(update_parts)
        
        sql_stm = f"""
            INSERT INTO "{table}" ({cols_str})
            VALUES ({placeholders})
            ON CONFLICT ({", ".join([f'"{p}"' for p in pks])})
            DO UPDATE SET {update_str}
        """
        
        with self._conn() as conn:
            with conn.cursor() as cur:
                data = [[r.get(c) for c in cols] for r in records]
                cur.executemany(sql_stm, data)
            conn.commit()

    def upsert_insights(self, bu_name: str, records: List[Dict]):
        prefix = _safe_table_name(bu_name)
        self._batch_upsert(f"{prefix}_insights", records)
        self.mark_analysed(bu_name)

    def upsert_forecasts(self, bu_name: str, records: List[Dict]):
        prefix = _safe_table_name(bu_name)
        self._batch_upsert(f"{prefix}_forecasts", records)

    def _batch_upsert(self, table: str, records: List[Dict]):
        if not records: return
        
        prepared = []
        for r in records:
            row = {}
            for c in INSIGHTS_COLUMNS:
                val = r.get(c)
                if val is None:
                    val = None if c in TEXT_COLS or c in NULLABLE_NUMERIC_COLS else 0
                if c in ENCRYPTED_COLS:
                    val = encrypt_val(str(val))
                row[c] = val
            prepared.append(row)

        if self.use_postgres:
            self._batch_upsert_postgres(table, prepared, INSIGHTS_COLUMNS, ["Date", "BU_ID"])
        else:
            cols_str = ", ".join([f'"{c}"' for c in INSIGHTS_COLUMNS])
            ph = ", ".join(["?"] * len(INSIGHTS_COLUMNS))
            with self._conn() as conn:
                sql_stm = f"INSERT OR REPLACE INTO \"{table}\" ({cols_str}) VALUES ({ph})"
                data = [[r.get(c) for c in INSIGHTS_COLUMNS] for r in prepared]
                conn.executemany(sql_stm, data)
                conn.commit()

    def _process_rows(self, rows) -> List[Dict]:
        results = []
        for r in rows:
            d = dict(r)
            for c in ENCRYPTED_COLS:
                if c in d:
                    d[c] = decrypt_val(d[c])
            results.append(d)
        return results

    def fetch_raw(self, bu_name: str) -> List[Dict]:
        prefix = _safe_table_name(bu_name)
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                    try:
                        cur.execute(f"SELECT * FROM \"{prefix}_raw\" ORDER BY \"Date\" ASC")
                        rows = cur.fetchall()
                        return self._process_rows(rows)
                    except: return []
        else:
            with self._conn() as conn:
                try:
                    rows = conn.execute(f"SELECT * FROM \"{prefix}_raw\" ORDER BY Date ASC").fetchall()
                    return self._process_rows(rows)
                except: return []

    def fetch_insights(self, bu_name: str) -> List[Dict]:
        prefix = _safe_table_name(bu_name)
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                    try:
                        cur.execute(f"SELECT * FROM \"{prefix}_insights\" ORDER BY \"Date\" DESC")
                        rows = cur.fetchall()
                        return self._process_rows(rows)
                    except: return []
        else:
            with self._conn() as conn:
                try:
                    rows = conn.execute(f"SELECT * FROM \"{prefix}_insights\" ORDER BY Date DESC").fetchall()
                    return self._process_rows(rows)
                except: return []

    def fetch_forecasts(self, bu_name: str) -> List[Dict]:
        prefix = _safe_table_name(bu_name)
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                    try:
                        cur.execute(f"SELECT * FROM \"{prefix}_forecasts\" ORDER BY \"Date\" DESC")
                        rows = cur.fetchall()
                        return self._process_rows(rows)
                    except: return []
        else:
            with self._conn() as conn:
                try:
                    rows = conn.execute(f"SELECT * FROM \"{prefix}_forecasts\" ORDER BY Date DESC").fetchall()
                    return self._process_rows(rows)
                except: return []

    def mark_analysed(self, bu_name: str, accuracy=0.0, meta=None):
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        UPDATE _bu_registry SET last_analyse = CURRENT_TIMESTAMP, 
                        last_accuracy = %s, performance_metadata = %s WHERE bu_name = %s
                    """, (accuracy, json.dumps(meta or {}), bu_name))
                conn.commit()
        else:
            with self._conn() as conn:
                conn.execute("""
                    UPDATE _bu_registry SET last_analyse = CURRENT_TIMESTAMP, 
                    last_accuracy = ?, performance_metadata = ? WHERE bu_name = ?
                """, (accuracy, json.dumps(meta or {}), bu_name))
                conn.commit()

    def list_bus(self) -> List[str]:
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT bu_name FROM _bu_registry ORDER BY bu_name")
                    return [r[0] for r in cur.fetchall()]
        else:
            with self._conn() as conn:
                rows = conn.execute("SELECT bu_name FROM _bu_registry ORDER BY bu_name").fetchall()
                return [r[0] for r in rows]

    def save_chat(self, session_id: str, question: str, answer: str):
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO chat_history (session_id, question, answer)
                        VALUES (%s, %s, %s)
                    """, (session_id, question, answer))
                conn.commit()
        else:
            with self._conn() as conn:
                conn.execute("""
                    INSERT INTO chat_history (session_id, question, answer)
                    VALUES (?, ?, ?)
                """, (session_id, question, answer))
                conn.commit()

    def get_recent_chat(self, session_id: str, limit: int = 3) -> List[Dict]:
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                    try:
                        cur.execute("""
                            SELECT question as q, answer as a FROM chat_history 
                            WHERE session_id = %s ORDER BY timestamp ASC
                        """, (session_id,))
                        rows = cur.fetchall()
                    except: return []
        else:
            with self._conn() as conn:
                try:
                    rows = conn.execute("""
                        SELECT question as q, answer as a FROM chat_history 
                        WHERE session_id = ? ORDER BY timestamp ASC
                    """, (session_id,)).fetchall()
                except: return []
        
        formatted = [{"q": r["q"], "a": r["a"]} for r in rows]
        return formatted[-limit:] if formatted else []

    def delete_chat_history(self, session_id: str):
        if self.use_postgres:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM chat_history WHERE session_id = %s", (session_id,))
                conn.commit()
        else:
            with self._conn() as conn:
                conn.execute("DELETE FROM chat_history WHERE session_id = ?", (session_id,))
                conn.commit()
        with self._conn() as conn:
            rows = conn.execute("SELECT bu_name FROM _bu_registry ORDER BY bu_name").fetchall()
            return [r[0] for r in rows]

    def list_analysed_bus(self) -> List[str]:
        with self._conn() as conn:
            rows = conn.execute("SELECT bu_name FROM _bu_registry WHERE last_analyse IS NOT NULL ORDER BY bu_name").fetchall()
            return [r[0] for r in rows]

    def log_extraction(self, id, file_name, origin, subject, sender, records, status, error=None):
        """Logs an ingestion event to the Email_data_Extracter table."""
        with self._conn() as conn:
            try:
                conn.execute("""
                    INSERT INTO Email_data_Extracter (
                        id, source_file, source_type, source_origin, 
                        email_subject, email_sender, record_count, status, error_message,
                        raw_payload, staged_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '', CURRENT_TIMESTAMP)
                    ON CONFLICT(id) DO UPDATE SET
                        status = excluded.status,
                        record_count = excluded.record_count,
                        error_message = excluded.error_message,
                        processed_at = CURRENT_TIMESTAMP
                """, (id, file_name, 'finance_doc', origin, subject, sender, records, status, error))
                conn.commit()
            except Exception as e:
                print(f" [DB] Failed to log extraction: {e}")

    def fetch_ingestion_logs(self) -> List[Dict]:
        """Returns all file extractions and their status, newest first."""
        with self._conn() as conn:
            try:
                rows = conn.execute("""
                    SELECT source_file, email_subject, email_sender, email_received, 
                           record_count, status, staged_at, processed_at, error_message
                    FROM Email_data_Extracter 
                    ORDER BY staged_at DESC
                """).fetchall()
                return [dict(r) for r in rows]
            except Exception as e:
                print(f" [DB] Error fetching logs: {e}")
                return []
