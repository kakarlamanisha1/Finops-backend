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
    "Date", "BU_ID", "BU_Name", "Processing_Status",
    "Net_Revenue", "Target_Revenue", "Forecast_Revenue", "Revenue_vs_Target_Percentage",
    "COGS", "OpEx", "Fixed_Cost", "Variable_Cost", "Travel_Exp",
    "EBITDA", "EBITDA_Percentage", "Net_Profit", "Net_Profit_Percentage", "Margin_Bridge",
    "Cash_Inflow", "Cash_Outflow", "Net_Cash_Flow", "Liquidity_Status",
    "Receivables", "Payables", "Inventory", "Working_Capital",
    "DSO", "DPO", "Inventory_Days",
    "Forecast_Accuracy", "Variance_Amount", "Variance_Percentage",
    "Anomaly_Travel_Flag", "Travel_Z_Score", "Anomaly_Target_Gap_Flag", "Anomaly_EBITDA_High_Flag", "Anomaly_Structural_Flag",
    "Revenue_Growth_Percentage", "OCR_Confidence", "Data_Confidence_Score", "AI_Summary"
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

                # 4. AI Audit Trail (Security Compliance)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS chat_audit_log (
                        id SERIAL PRIMARY KEY,
                        query_type TEXT,
                        generated_sql TEXT,
                        execution_status TEXT,
                        latency_ms INTEGER,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                conn.commit()
                logger.info(" [DB] Core Intelligence & Security Tables Verified.")

    # ─── BU Lifecycle Management ──────────────────────────────────────────────

    def _get_prefix(self, bu_name: str) -> str:
        prefix = bu_name.lower().replace(" ", "_").replace("-", "_").strip()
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
                # 1. Raw Staging Table (Dynamic Mapping)
                raw_cols_list = []
                for c in RAW_COLUMNS:
                    if c == "Date":
                        raw_cols_list.append(f"\"{c}\" DATE")
                    elif c in ["BU_ID", "BU_Name", "Processing_Status"]:
                        raw_cols_list.append(f"\"{c}\" TEXT")
                    else:
                        # Financial data should store as NUMERIC for accuracy
                        raw_cols_list.append(f"\"{c}\" NUMERIC(18,2)")
                
                raw_cols_str = ", ".join(raw_cols_list)
                cur.execute(f"CREATE TABLE IF NOT EXISTS {prefix}_raw (id SERIAL PRIMARY KEY, {raw_cols_str}, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
                
                # 2. Insights & Forecasts (Structured Analytics)
                # Filter out Date and BU_ID from ana_cols because they are handled explicitly
                ana_cols_list = []
                for c in INSIGHTS_COLUMNS:
                    if c in ["Date", "BU_ID"]:
                        continue
                    if c in ["AI_Summary", "Liquidity_Status", "Processing_Status", "BU_Name"]:
                        ana_cols_list.append(f'"{c}" TEXT')
                    else:
                        ana_cols_list.append(f'"{c}" NUMERIC(18,2)')
                
                ana_cols = ", ".join(ana_cols_list)
                cur.execute(f"""
                    CREATE TABLE IF NOT EXISTS {prefix}_insights (
                        id SERIAL PRIMARY KEY, 
                        "Date" DATE, 
                        "BU_ID" TEXT, 
                        {ana_cols}, 
                        analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                cur.execute(f"""
                    CREATE TABLE IF NOT EXISTS {prefix}_forecasts (
                        id SERIAL PRIMARY KEY, 
                        "Date" DATE, 
                        "BU_ID" TEXT, 
                        {ana_cols}, 
                        forecast_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                
                # Add Unique constraint to insights for ON CONFLICT support
                cur.execute(f"ALTER TABLE {prefix}_insights DROP CONSTRAINT IF EXISTS {prefix}_unique_period")
                cur.execute(f"ALTER TABLE {prefix}_insights ADD CONSTRAINT {prefix}_unique_period UNIQUE (\"Date\", \"BU_ID\")")
                
                conn.commit()
        
        # After creating new tables, always sync the Master Views
        self.sync_unified_views()

    def sync_unified_views(self):
        """
        Dynamically rebuilds Group-Level Unified Views across all registered BUs.
        This provides a single point of entry for the AI to query all units without UNION ALL.
        """
        try:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT table_prefix FROM _bu_registry")
                    prefixes = [r[0] for r in cur.fetchall()]
                    
                    if not prefixes: return
                    
                    # Create Master Insights View
                    insights_union = " UNION ALL ".join([f'SELECT * FROM "{p}_insights"' for p in prefixes])
                    cur.execute(f"CREATE OR REPLACE VIEW group_insights_view AS {insights_union}")
                    
                    # Create Master Forecasts View
                    forecasts_union = " UNION ALL ".join([f'SELECT * FROM "{p}_forecasts"' for p in prefixes])
                    cur.execute(f"CREATE OR REPLACE VIEW group_forecasts_view AS {forecasts_union}")
                    
                    conn.commit()
            logger.info(" [DB] Unified Intelligence Views: SYNCHRONIZED")
        except Exception as e:
            logger.error(f" [DB] View Sync Failed (Possibly tables not ready yet): {e}")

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
                    
                    vals = []
                    for c in cols:
                        v = rec.get(c)
                        # CFO Precision: Handle NaN/None for Numeric/Date columns
                        if v is None or (isinstance(v, float) and v != v):
                            vals.append(None)
                        else:
                            vals.append(str(v))
                            
                    cur.execute(f"INSERT INTO {prefix}_raw ({col_str}) VALUES ({placeholders})", vals)
                
                cur.execute("UPDATE _bu_registry SET last_upload = CURRENT_TIMESTAMP WHERE bu_name = %s", (bu_name,))
                conn.commit()

    def fetch_raw(self, bu_name: str) -> List[Dict]:
        prefix = self._get_prefix(bu_name)
        with self._conn() as conn:
            from psycopg2.extras import RealDictCursor
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute(f"SELECT * FROM {prefix}_raw ORDER BY created_at DESC")
                return [dict(r) for r in cur.fetchall()]

    def upsert_insights(self, bu_name: str, records: List[Dict]):
        if not records: return
        prefix = self._get_prefix(bu_name)
        with self._conn() as conn:
            with conn.cursor() as cur:
                for rec in records:
                    # Filter for columns that actually exist in the insight schema
                    cols = [c for c in rec.keys() if c not in ["id", "created_at"]]
                    placeholders = ", ".join(["%s"] * len(cols))
                    col_str = ", ".join([f"\"{c}\"" for c in cols])
                    vals = [rec[c] for c in cols]
                    
                    # Conflict on (Date, BU_ID)
                    update_stmt = ", ".join([f'"{c}" = EXCLUDED."{c}"' for c in cols])
                    cur.execute(f"""
                        INSERT INTO {prefix}_insights ({col_str}) VALUES ({placeholders})
                        ON CONFLICT ("Date", "BU_ID") DO UPDATE SET
                        {update_stmt}
                    """, vals)
                conn.commit()

    def upsert_forecasts(self, bu_name: str, records: List[Dict]):
        if not records: return
        prefix = self._get_prefix(bu_name)
        with self._conn() as conn:
            with conn.cursor() as cur:
                # Clear existing projections to avoid stale forecasts
                cur.execute(f"DELETE FROM {prefix}_forecasts")
                for rec in records:
                    cols = [c for c in rec.keys() if c not in ["id", "created_at"]]
                    placeholders = ", ".join(["%s"] * len(cols))
                    col_str = ", ".join([f"\"{c}\"" for c in cols])
                    vals = [rec[c] for c in cols]
                    cur.execute(f"INSERT INTO {prefix}_forecasts ({col_str}) VALUES ({placeholders})", vals)
                conn.commit()

    def fetch_insights(self, bu_name: str) -> List[Dict]:
        prefix = self._get_prefix(bu_name)
        try:
            with self._conn() as conn:
                from psycopg2.extras import RealDictCursor
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(f"SELECT * FROM {prefix}_insights ORDER BY \"Date\" DESC")
                    return [dict(r) for r in cur.fetchall()]
        except Exception as e:
            logger.warning(f" [DB] Insights table not found for {bu_name}: {e}")
            return []

    def fetch_forecasts(self, bu_name: str) -> List[Dict]:
        prefix = self._get_prefix(bu_name)
        try:
            with self._conn() as conn:
                from psycopg2.extras import RealDictCursor
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(f"SELECT * FROM {prefix}_forecasts ORDER BY \"Date\" ASC")
                    return [dict(r) for r in cur.fetchall()]
        except Exception as e:
            logger.warning(f" [DB] Forecasts table not found for {bu_name}: {e}")
            return []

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
