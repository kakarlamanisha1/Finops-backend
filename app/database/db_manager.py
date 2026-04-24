import os
import psycopg2
from psycopg2.extras import RealDictCursor
import json
import logging
from typing import List, Dict, Any
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger("DatabaseManager")

# ─── Master Insights Table Columns ───────────────────────────────────────────
RAW_COLUMNS = [
    "Date", "BU_Name", "BU_ID", "Net_Revenue", "Target_Revenue", "Forecast_Revenue",
    "COGS", "OpEx", "Travel_Exp", "Fixed_Cost", "Variable_Cost",
    "Receivables", "Payables", "Inventory", "Cash_Inflow", "Cash_Outflow",
    "Credit_Sales", "Credit_Purchases", "_source_file"
]

INSIGHTS_COLUMNS = [
    "Date", "BU_ID", "Processing_Status",
    "Net_Revenue", "Target_Revenue", "Forecast_Revenue",
    "Profit_Margin", "OpEx_Ratio", "Liquidity_Index", "Risk_Score",
    "Anomaly_Detected", "Confidence_Interval"
]

class DatabaseManager:
    """
    Enterprise PostgreSQL Intelligence Manager.
    Handles all persistent storage for FinOps records and AI analytics.
    """
    _instance = None

    def __new__(cls):
        if not cls._instance:
            cls._instance = super(DatabaseManager, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        
        self.host = os.getenv("POSTGRES_HOST")
        self.db_name = os.getenv("POSTGRES_DB", "finops")
        self.user = os.getenv("POSTGRES_USER", "admin")
        self.password = os.getenv("POSTGRES_PASSWORD", "password123")
        self.port = os.getenv("POSTGRES_PORT", "5432")

        if not self.host:
            logger.error(" [!] POSTGRES_HOST is missing in .env. Connectivity will fail.")
        
        self._init_db()
        self._initialized = True

    def _conn(self):
        """Creates a fresh connection to the PostgreSQL instance."""
        return psycopg2.connect(
            host=self.host,
            database=self.db_name,
            user=self.user,
            password=self.password,
            port=self.port
        )

    def _init_db(self):
        """Initializes the core control tables (Registry, History, Ingestion Queue)."""
        logger.info(f" [DB] Initializing PostgreSQL Store: {self.db_name}@{self.host}")
        with self._conn() as conn:
            with conn.cursor() as cur:
                # 1. Business Unit Registry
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

                # 2. Ingestion Trackers (Emails/Uploads)
                cur.execute("""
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

                # 3. Conversational Memory
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS chat_history (
                        id SERIAL PRIMARY KEY,
                        session_id VARCHAR(255) NOT NULL,
                        question TEXT NOT NULL,
                        answer TEXT NOT NULL,
                        timestamp TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                conn.commit()
                logger.info(" [DB] Core PostgreSQL Tables Verified.")

    # ─── BU Lifecycle Management ──────────────────────────────────────────────

    def _get_prefix(self, bu_name: str) -> str:
        prefix = bu_name.lower().replace(" ", "_").strip()
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO _bu_registry (bu_name, table_prefix) VALUES (%s, %s) ON CONFLICT (bu_name) DO NOTHING",
                    (bu_name, prefix)
                )
                conn.commit()
        
        self._create_bu_tables(prefix)
        return prefix

    def _create_bu_tables(self, prefix: str):
        """Creates the raw/insights/forecasts tables for a specific Business Unit."""
        with self._conn() as conn:
            with conn.cursor() as cur:
                # Raw Table
                raw_cols = ", ".join([f"\"{c}\" TEXT" for c in RAW_COLUMNS])
                cur.execute(f"CREATE TABLE IF NOT EXISTS {prefix}_raw (id SERIAL PRIMARY KEY, {raw_cols}, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
                
                # Insights & Forecasts (Structured Analytics)
                if prefix != "finsight_general":
                    ana_cols = ", ".join([f"\"{c}\" REAL" if c not in ["Date", "BU_ID", "Processing_Status"] else f"\"{c}\" TEXT" for c in INSIGHTS_COLUMNS])
                    cur.execute(f"CREATE TABLE IF NOT EXISTS {prefix}_insights (id SERIAL PRIMARY KEY, {ana_cols}, analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
                    cur.execute(f"CREATE TABLE IF NOT EXISTS {prefix}_forecasts (id SERIAL PRIMARY KEY, {ana_cols}, forecast_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
                
                conn.commit()

    # ─── Data Operations (CRUD) ───────────────────────────────────────────────

    def upsert_raw(self, bu_name: str, records: List[Dict]):
        if not records: return
        prefix = self._get_prefix(bu_name)
        with self._conn() as conn:
            with conn.cursor() as cur:
                for rec in records:
                    cols = [c for c in RAW_COLUMNS if c in rec]
                    placeholders = ", ".join(["%s"] * len(cols))
                    col_str = ", ".join([f"\"{c}\"" for c in cols])
                    vals = [str(rec[c]) for c in cols]
                    cur.execute(f"INSERT INTO {prefix}_raw ({col_str}) VALUES ({placeholders})", vals)
                
                cur.execute("UPDATE _bu_registry SET last_upload = CURRENT_TIMESTAMP WHERE bu_name = %s", (bu_name,))
                conn.commit()

    def fetch_raw(self, bu_name: str) -> List[Dict]:
        prefix = self._get_prefix(bu_name)
        with self._conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(f"SELECT * FROM {prefix}_raw ORDER BY created_at DESC")
                return [dict(r) for r in cur.fetchall()]

    # ─── Ingestion Logging ───────────────────────────────────────────────────

    def log_extraction(self, id, file_name, origin, subject, sender, records, status, error=None):
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO Email_data_Extracter (
                        id, source_file, source_type, source_origin, 
                        email_subject, email_sender, record_count, status, error_message,
                        processed_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP)
                    ON CONFLICT(id) DO UPDATE SET
                        status = EXCLUDED.status,
                        record_count = EXCLUDED.record_count,
                        error_message = EXCLUDED.error_message,
                        processed_at = CURRENT_TIMESTAMP
                """, (id, file_name, 'finance_doc', origin, subject, sender, records, status, error))
                conn.commit()

    def list_bus(self) -> List[str]:
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT bu_name FROM _bu_registry ORDER BY bu_name")
                return [r[0] for r in cur.fetchall()]

    # ─── Chat History Store ───────────────────────────────────────────────────

    def save_chat(self, session_id: str, question: str, answer: str):
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO chat_history (session_id, question, answer) VALUES (%s, %s, %s)",
                    (session_id, question, answer)
                )
                conn.commit()

    def clear_history(self, session_id: str):
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM chat_history WHERE session_id = %s", (session_id,))
                conn.commit()
