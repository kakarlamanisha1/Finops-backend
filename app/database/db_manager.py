import os
import psycopg2
from psycopg2.extras import RealDictCursor
import json
import logging
import re
from typing import List, Dict, Any
import contextlib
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
    "Net_Revenue", "Target_Revenue", "Target_EBITDA", "Target_Cash", "Forecast_Revenue", "Revenue_vs_Target_Percentage",
    "Total_Expenses", "COGS", "OpEx", "Fixed_Cost", "Variable_Cost", "Travel_Exp",
    "EBITDA", "EBITDA_Percentage", "Net_Profit", "Net_Profit_Percentage", "Margin_Bridge",
    "Cash_Inflow", "Cash_Outflow", "Net_Cash_Flow", "Liquidity_Status",
 
    # --- New Level Architecture KPI Columns ---
    "Current_Ratio", "Quick_Ratio", "Cash_Runway_Days",
    "Cash_Conversion_Cycle", "Net_Working_Capital_Days",
    "Inventory_Turnover", "Asset_Turnover", "Expense_to_Rev_Percentage",
    "Debt_to_Equity_Ratio", "Interest_Coverage_Ratio", "Debt_Service_Coverage_Ratio",
    "Effective_Tax_Rate", "Tax_Payable", "Tax_Provision",
 
    "Receivables", "Payables", "Inventory", "Working_Capital", "DSO", "DPO", "DIO",
    "Customer_Count", "Active_Customers", "Churn_Rate_Percentage",
    "AR_Aging_30", "AR_Aging_60", "AR_Aging_90", "Collection_Efficiency_Pct",
    "AP_Aging_30", "AP_Aging_60", "AP_Aging_90", "Payment_Efficiency_Pct",
 
    "Forecast_Accuracy", "Variance_Amount", "Variance_Percentage", "Forecast_Lower", "Forecast_Upper", "Forecast_Uncertainty",
    "Anomaly_Travel_Flag", "Travel_Z_Score", "Anomaly_Target_Gap_Flag", "Anomaly_EBITDA_High_Flag", "Anomaly_Structural_Flag",
    "Revenue_Growth_Percentage", "OCR_Confidence", "Data_Confidence_Score", "AI_Summary", "Feature_Importance", "Risk_Severity",
    "IC_Elimination_AR", "IC_Elimination_AP", "is_anomaly", "anomaly_score"
]
 
class DatabaseManager:
    """
    Enterprise PostgreSQL Intelligence Manager.
    Handles all persistent storage for FinOps records and AI analytics.
    """
    _instance = None
    _initialized = False
    _prefix_cache = set()
 
    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(DatabaseManager, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance
 
    def __init__(self):
        if self._initialized:
            return
       
        # Docker-aware host resolution
        env_host = os.getenv("POSTGRES_HOST")
        if env_host == "localhost" or not env_host:
            # If we are in Docker, 'localhost' won't work. Fallback to service name.
            self.host = "finops-db"
        else:
            self.host = env_host
 
        self.db_name = os.getenv("POSTGRES_DB")
        self.user = os.getenv("POSTGRES_USER")
        self.password = os.getenv("POSTGRES_PASSWORD")
        self.port = os.getenv("POSTGRES_PORT") or "5432"
 
        if not os.getenv("POSTGRES_HOST"):
            logger.warning(" [!] POSTGRES_HOST was missing. Defaulting to 'finops-db' for Docker compatibility.")
       
        self._init_db()
        self._initialized = True
 
    @contextlib.contextmanager
    def _conn(self):
        """Creates a fresh connection to the PostgreSQL instance."""
        conn = psycopg2.connect(
            host=self.host,
            database=self.db_name,
            user=self.user,
            password=self.password,
            port=self.port
        )
        try:
            yield conn
        finally:
            conn.close()
 
    def execute_query(self, sql: str, params: tuple = None):
        """Execute a raw SQL query with automatic connection management."""
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                conn.commit()
 
    def execute_query_fetch(self, sql: str, params: tuple = None) -> List[tuple]:
        """Execute a SELECT query and return all results."""
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                return cur.fetchall()
 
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
 
                # 4b. Target Table (Financial Planning & Analysis)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS targets (
                        Date DATE,
                        BU_Name TEXT,
                        Target_Revenue NUMERIC(18, 2),
                        Target_EBITDA NUMERIC(18, 2),
                        Target_Cash NUMERIC(18, 2),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (Date, BU_Name)
                    )
                """)
 
                # 5. BUSINESS UNIT REGISTRY (Hierarchy Root)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS dim_business_units (
                        bu_id VARCHAR(50) PRIMARY KEY,
                        bu_name VARCHAR(100) NOT NULL,
                        parent_bu_id VARCHAR(50),
                        level INTEGER DEFAULT 1,
                        region VARCHAR(50),
                        currency VARCHAR(10) DEFAULT 'USD',
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
 
                # 6. CHART OF ACCOUNTS (Categorization Bridge)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS dim_accounts (
                        account_code VARCHAR(100) PRIMARY KEY,
                        account_name VARCHAR(150) NOT NULL,
                        account_type VARCHAR(50), -- Revenue, Expense, Asset, Liability
                        sub_type VARCHAR(100),
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
 
                # 7. Unified Modular Tables (Advanced Architecture V5)
                # These store ALL BU data in single tables for massive scalability.
 
                # General Ledger (Backbone)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS gl_entries (
                        id SERIAL PRIMARY KEY,
                        bu_id VARCHAR(50) NOT NULL,
                        group_id VARCHAR(50) DEFAULT 'Zamil',
                        date DATE NOT NULL,
                        account_code VARCHAR(100),
                        account_name TEXT,
                        amount NUMERIC(18, 2) NOT NULL,
                        entry_type VARCHAR(20), -- DEBIT / CREDIT
                        description TEXT,
                        extra_data JSONB,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        CONSTRAINT gl_unique UNIQUE (bu_id, date, account_code, amount, entry_type, description)
                    )
                """)
 
                # Accounts Receivable (AR List)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS ar_transactions (
                        id SERIAL PRIMARY KEY,
                        bu_id VARCHAR(50) NOT NULL,
                        invoice_number VARCHAR(100),
                        customer_name TEXT,
                        date DATE NOT NULL,
                        due_date DATE,
                        amount NUMERIC(18, 2),
                        status VARCHAR(20), -- PAID / OVERDUE / PENDING
                        extra_data JSONB,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        CONSTRAINT ar_unique UNIQUE (bu_id, invoice_number, date, amount)
                    )
                """)
 
                # Accounts Payable (AP List)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS ap_transactions (
                        id SERIAL PRIMARY KEY,
                        bu_id VARCHAR(50) NOT NULL,
                        bill_number VARCHAR(100),
                        vendor_name TEXT,
                        date DATE NOT NULL,
                        amount NUMERIC(18, 2),
                        status VARCHAR(20),
                        extra_data JSONB,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        CONSTRAINT ap_unique UNIQUE (bu_id, bill_number, date, amount)
                    )
                """)
 
                # Cash & Treasury (Cash Flow)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS cash_transactions (
                        id SERIAL PRIMARY KEY,
                        bu_id VARCHAR(50) NOT NULL,
                        date DATE NOT NULL,
                        transaction_type VARCHAR(50), -- OPERATING / INVESTING / FINANCING
                        amount NUMERIC(18, 2),
                        balance NUMERIC(18, 2),
                        description TEXT,
                        extra_data JSONB,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        CONSTRAINT cash_unique UNIQUE (bu_id, date, amount, description)
                    )
                """)
 
                # 7b. Migration: Unique constraints are already included in the CREATE TABLE statements above.
                # No additional ALTER TABLE needed here to avoid transaction rollbacks.
 
 
                # 8. Global Serving Tables (New Unified Architecture)
                ana_cols_list = []
                for c in INSIGHTS_COLUMNS:
                    if c in ["Date", "BU_ID"]:
                        continue
                    if c in ["AI_Summary", "Liquidity_Status", "Processing_Status", "BU_Name", "Feature_Importance", "Risk_Severity"]:
                        ana_cols_list.append(f'"{c}" TEXT')
                    elif c in ["is_anomaly", "Anomaly_Travel_Flag", "Anomaly_Target_Gap_Flag", "Anomaly_EBITDA_High_Flag", "Anomaly_Structural_Flag"]:
                        ana_cols_list.append(f'"{c}" BOOLEAN DEFAULT FALSE')
                    else:
                        ana_cols_list.append(f'"{c}" NUMERIC(18,2)')
               
                ana_cols = ", ".join(ana_cols_list)
               
                cur.execute(f"""
                    CREATE TABLE IF NOT EXISTS group_insights (
                        id SERIAL PRIMARY KEY,
                        "Date" DATE,
                        "BU_ID" TEXT,
                        {ana_cols},
                        analyzed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        CONSTRAINT group_insights_unique_period UNIQUE ("Date", "BU_ID")
                    )
                """)
                cur.execute(f"""
                    CREATE TABLE IF NOT EXISTS group_forecasts (
                        id SERIAL PRIMARY KEY,
                        "Date" DATE,
                        "BU_ID" TEXT,
                        {ana_cols},
                        forecast_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
 
                # 9. Recommendations (Decision Intelligence)
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS recommendations (
                        id SERIAL PRIMARY KEY,
                        bu_id TEXT NOT NULL,
                        category TEXT,
                        priority TEXT,
                        insight TEXT,
                        action TEXT,
                        impact TEXT,
                        confidence NUMERIC(4, 2) DEFAULT 0.0,
                        roi NUMERIC(10, 2) DEFAULT 0.0,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                """)
                # Migration: Add columns if they don't exist
                cur.execute("ALTER TABLE recommendations ADD COLUMN IF NOT EXISTS confidence NUMERIC(4, 2) DEFAULT 0.0")
                cur.execute("ALTER TABLE recommendations ADD COLUMN IF NOT EXISTS roi NUMERIC(10, 2) DEFAULT 0.0")
 
                # 10. Database Views for RAG and Frontend Compatibility
                cur.execute("CREATE OR REPLACE VIEW group_insights_view AS SELECT * FROM group_insights")
                cur.execute("CREATE OR REPLACE VIEW group_forecasts_view AS SELECT * FROM group_forecasts")
 
                # 11. Schema Migrations (Robust migration using SAVEPOINTs)
                migrations = [
                    "ALTER TABLE group_insights ADD COLUMN IF NOT EXISTS \"Target_EBITDA\" NUMERIC(18, 2) DEFAULT 0.0",
                    "ALTER TABLE group_insights ADD COLUMN IF NOT EXISTS \"Target_Cash\" NUMERIC(18, 2) DEFAULT 0.0",
                    "ALTER TABLE group_forecasts ADD COLUMN IF NOT EXISTS \"Target_EBITDA\" NUMERIC(18, 2) DEFAULT 0.0",
                    "ALTER TABLE group_forecasts ADD COLUMN IF NOT EXISTS \"Target_Cash\" NUMERIC(18, 2) DEFAULT 0.0",
                    "ALTER TABLE dim_business_units ADD COLUMN IF NOT EXISTS parent_bu_id VARCHAR(50)",
                    "ALTER TABLE dim_business_units ADD COLUMN IF NOT EXISTS level INTEGER DEFAULT 1",
                    "ALTER TABLE group_insights ALTER COLUMN is_anomaly TYPE BOOLEAN USING (is_anomaly::text::boolean)",
                    "ALTER TABLE group_forecasts ALTER COLUMN is_anomaly TYPE BOOLEAN USING (is_anomaly::text::boolean)"
                ]
 
                for stmt in migrations:
                    try:
                        cur.execute(f"SAVEPOINT migration_item; {stmt}; RELEASE SAVEPOINT migration_item;")
                    except Exception as e:
                        cur.execute("ROLLBACK TO SAVEPOINT migration_item;")
                        logger.debug(f" [DB] Migration skipped ({stmt}): {e}")
 
                conn.commit()
                logger.info(" [DB] Core Intelligence & Advanced Modular Tables Verified.")
 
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
        return prefix
 
 
    # ─── Data Operations (CRUD) ───────────────────────────────────────────────
 
    def upsert_insights(self, bu_name: str, records: List[Dict]):
        if not records: return
        self._get_prefix(bu_name)  # Auto-register BU in registry
        with self._conn() as conn:
            with conn.cursor() as cur:
                for rec in records:
                    cols = [c for c in rec.keys() if c not in ["id", "created_at", "analyzed_at"]]
                    placeholders = ", ".join(["%s"] * len(cols))
                    col_str = ", ".join([f"\"{c}\"" for c in cols])
                    vals = [rec[c] for c in cols]
                   
                    # Conflict on (Date, BU_ID)
                    update_stmt = ", ".join([f'"{c}" = EXCLUDED."{c}"' for c in cols])
                    cur.execute(f"""
                        INSERT INTO group_insights ({col_str}) VALUES ({placeholders})
                        ON CONFLICT ("Date", "BU_ID") DO UPDATE SET
                        {update_stmt}
                    """, vals)
                conn.commit()
 
    def upsert_targets(self, records: List[Dict]):
        """Upserts financial targets (AOP) for BUs."""
        if not records: return
        sql = """
            INSERT INTO targets ("date", "bu_name", "target_revenue", "target_ebitda", "target_cash")
            VALUES (%(date)s, %(bu_id)s, %(target_revenue)s, %(target_ebitda)s, %(target_cash)s)
            ON CONFLICT ("date", "bu_name") DO UPDATE SET
                "target_revenue" = EXCLUDED.target_revenue,
                "target_ebitda" = EXCLUDED.target_ebitda,
                "target_cash" = EXCLUDED.target_cash,
                created_at = CURRENT_TIMESTAMP
        """
        with self._conn() as conn:
            with conn.cursor() as cur:
                for row in records:
                    cur.execute(sql, row)
                conn.commit()
 
    def upsert_forecasts(self, bu_name: str, records: List[Dict]):
        if not records: return
        with self._conn() as conn:
            with conn.cursor() as cur:
                # Clear existing projections to avoid stale forecasts for this BU
                cur.execute("DELETE FROM group_forecasts WHERE \"BU_ID\" = %s", (bu_name,))
                for rec in records:
                    cols = [c for c in rec.keys() if c not in ["id", "created_at", "forecast_at"]]
                    placeholders = ", ".join(["%s"] * len(cols))
                    col_str = ", ".join([f"\"{c}\"" for c in cols])
                    vals = [rec[c] for c in cols]
                    cur.execute(f"INSERT INTO group_forecasts ({col_str}) VALUES ({placeholders})", vals)
                conn.commit()
 
    def fetch_insights(self, bu_name: str) -> List[Dict]:
        try:
            with self._conn() as conn:
                from psycopg2.extras import RealDictCursor
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute("SELECT * FROM group_insights WHERE \"BU_ID\" = %s ORDER BY \"Date\" DESC", (bu_name,))
                    return [dict(r) for r in cur.fetchall()]
        except Exception as e:
            logger.warning(f" [DB] Insights table fetch failed for {bu_name}: {e}")
            return []
 
    def fetch_all_insights(self, limit: int = 20) -> List[Dict]:
        try:
            with self._conn() as conn:
                from psycopg2.extras import RealDictCursor
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute("SELECT * FROM group_insights ORDER BY \"Date\" DESC LIMIT %s", (limit,))
                    return [dict(r) for r in cur.fetchall()]
        except Exception as e:
            logger.warning(f" [DB] Global insights fetch failed: {e}")
            return []
 
    def fetch_forecasts(self, bu_name: str) -> List[Dict]:
        try:
            with self._conn() as conn:
                from psycopg2.extras import RealDictCursor
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute("SELECT * FROM group_forecasts WHERE \"BU_ID\" = %s ORDER BY \"Date\" ASC", (bu_name,))
                    return [dict(r) for r in cur.fetchall()]
        except Exception as e:
            logger.warning(f" [DB] Forecasts table fetch failed for {bu_name}: {e}")
            return []
 
 
    # ─── Unified Modular Data Access ──────────────────────────────────────────
 
    def upsert_gl(self, entries: List[Dict]):
        if not entries: return
        with self._conn() as conn:
            with conn.cursor() as cur:
                for row in entries:
                    cols = [c for c in row.keys() if c != 'id']
                    col_str = ", ".join([f'"{c}"' for c in cols])
                    placeholders = ", ".join(["%s"] * len(cols))
                    vals = [json.dumps(row[c]) if isinstance(row[c], (dict, list)) else row[c] for c in cols]
                    cur.execute(f"""
                        INSERT INTO gl_entries ({col_str}) VALUES ({placeholders})
                        ON CONFLICT DO NOTHING
                    """, vals)
                conn.commit()
 
    def fetch_gl(self, bu_name: str) -> List[Dict]:
        with self._conn() as conn:
            from psycopg2.extras import RealDictCursor
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if str(bu_name).lower() in ("all", "all bu", "zamil_group"):
                    cur.execute("SELECT * FROM gl_entries ORDER BY date ASC")
                else:
                    cur.execute("SELECT * FROM gl_entries WHERE bu_id = %s ORDER BY date ASC", (bu_name,))
                return [dict(r) for r in cur.fetchall()]
 
    def fetch_targets(self, bu_name: str) -> List[Dict]:
        with self._conn() as conn:
            from psycopg2.extras import RealDictCursor
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("SELECT * FROM targets WHERE BU_Name = %s ORDER BY Date ASC", (bu_name,))
                return [dict(r) for r in cur.fetchall()]
 
    def upsert_ar(self, transactions: List[Dict]):
        if not transactions: return
        with self._conn() as conn:
            with conn.cursor() as cur:
                for row in transactions:
                    cols = [c for c in row.keys() if c != 'id']
                    col_str = ", ".join([f'"{c}"' for c in cols])
                    placeholders = ", ".join(["%s"] * len(cols))
                    vals = [json.dumps(row[c]) if isinstance(row[c], (dict, list)) else row[c] for c in cols]
                    cur.execute(f"""
                        INSERT INTO ar_transactions ({col_str}) VALUES ({placeholders})
                        ON CONFLICT DO NOTHING
                    """, vals)
                conn.commit()
 
    def fetch_ar(self, bu_name: str) -> List[Dict]:
        with self._conn() as conn:
            from psycopg2.extras import RealDictCursor
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if str(bu_name).lower() in ("all", "all bu", "zamil_group"):
                    cur.execute("SELECT * FROM ar_transactions ORDER BY date ASC")
                else:
                    cur.execute("SELECT * FROM ar_transactions WHERE bu_id = %s ORDER BY date ASC", (bu_name,))
                return [dict(r) for r in cur.fetchall()]
 
    def upsert_ap(self, transactions: List[Dict]):
        if not transactions: return
        with self._conn() as conn:
            with conn.cursor() as cur:
                for row in transactions:
                    cols = [c for c in row.keys() if c != 'id']
                    col_str = ", ".join([f'"{c}"' for c in cols])
                    placeholders = ", ".join(["%s"] * len(cols))
                    vals = [json.dumps(row[c]) if isinstance(row[c], (dict, list)) else row[c] for c in cols]
                    cur.execute(f"""
                        INSERT INTO ap_transactions ({col_str}) VALUES ({placeholders})
                        ON CONFLICT DO NOTHING
                    """, vals)
                conn.commit()
 
    def fetch_ap(self, bu_name: str) -> List[Dict]:
        with self._conn() as conn:
            from psycopg2.extras import RealDictCursor
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if str(bu_name).lower() in ("all", "all bu", "zamil_group"):
                    cur.execute("SELECT * FROM ap_transactions ORDER BY date ASC")
                else:
                    cur.execute("SELECT * FROM ap_transactions WHERE bu_id = %s ORDER BY date ASC", (bu_name,))
                return [dict(r) for r in cur.fetchall()]
 
    def upsert_cash(self, transactions: List[Dict]):
        if not transactions: return
        with self._conn() as conn:
            with conn.cursor() as cur:
                for row in transactions:
                    cols = [c for c in row.keys() if c != 'id']
                    col_str = ", ".join([f'"{c}"' for c in cols])
                    placeholders = ", ".join(["%s"] * len(cols))
                    vals = [json.dumps(row[c]) if isinstance(row[c], (dict, list)) else row[c] for c in cols]
                    cur.execute(f"""
                        INSERT INTO cash_transactions ({col_str}) VALUES ({placeholders})
                        ON CONFLICT DO NOTHING
                    """, vals)
                conn.commit()
 
    def fetch_cash(self, bu_name: str) -> List[Dict]:
        with self._conn() as conn:
            from psycopg2.extras import RealDictCursor
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                if str(bu_name).lower() in ("all", "all bu", "zamil_group"):
                    cur.execute("SELECT * FROM cash_transactions ORDER BY date ASC")
                else:
                    cur.execute("SELECT * FROM cash_transactions WHERE bu_id = %s ORDER BY date ASC", (bu_name,))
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
    def fetch_modular_snapshot(self, bu_id: str) -> dict:
        """
        Gathers a consolidated snapshot from the 4 modular pillars for a BU.
        Aggregates GL, AR, AP, and CASH for high-precision KPI computation.
        """
        conn = self._conn()
        cur = conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor)
       
        try:
            # Aggregate GL metrics (Revenue, COGS, OpEx)
            cur.execute("""
                SELECT
                    SUM(CASE WHEN account_code = 'REV_100' THEN amount ELSE 0 END) as Net_Revenue,
                    SUM(CASE WHEN account_code = 'EXP_200' THEN amount ELSE 0 END) as COGS,
                    SUM(CASE WHEN account_code = 'EXP_300' THEN amount ELSE 0 END) as OpEx,
                    MAX(date) as Date
                FROM gl_entries WHERE bu_id = %s
            """, (bu_id,))
            gl = cur.fetchone()
           
            # Aggregate AR metrics (Receivables, Aging)
            cur.execute("""
                SELECT
                    SUM(amount) as Receivables,
                    AVG(CASE WHEN due_date IS NOT NULL THEN CURRENT_DATE - due_date ELSE 0 END) as DSO,
                    SUM(CASE WHEN due_date IS NOT NULL AND (CURRENT_DATE - due_date) > 60 THEN amount ELSE 0 END) as Overdue_60
                FROM ar_transactions WHERE bu_id = %s
            """, (bu_id,))
            ar = cur.fetchone()
           
            # Aggregate CASH metrics
            cur.execute("""
                SELECT
                    SUM(amount) as Net_Cash_Flow
                FROM cash_transactions WHERE bu_id = %s
            """, (bu_id,))
            cash = cur.fetchone()
           
            return {**(gl or {}), **(ar or {}), **(cash or {})}
        finally:
            conn.close()
 
    def resolve_bu_id(self, bu_name: str) -> str:
        """
        Enterprise-Grade BU Resolution:
        1. Normalizes names (Zamil Construction -> Zamil_Construction)
        2. Checks if input is already a known ID (BU001)
        3. Checks if name matches a known BU_Name
        4. Auto-creates a new stable ID if no match found
        """
        if not bu_name or str(bu_name).lower() in ["null", "none", "nan", "", "n/a"]:
            return "ZAMIL_GROUP"
       
        if str(bu_name).lower() == "all bu":
            return "All BU"
       
        # Normalize: Spaces to Underscores, Trim, etc.
        clean_name = str(bu_name).strip().replace(" ", "_")
       
        try:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    # [GATE 1] Exact ID Match (Input is already 'BU001')
                    cur.execute("SELECT bu_id FROM dim_business_units WHERE bu_id = %s", (clean_name,))
                    row = cur.fetchone()
                    if row: return row[0]
 
                    # [GATE 2] Case-Insensitive Name Match
                    cur.execute("SELECT bu_id FROM dim_business_units WHERE LOWER(bu_name) = LOWER(%s) OR LOWER(bu_name) = LOWER(%s)",
                                (clean_name, clean_name.replace("_", " ")))
                    row = cur.fetchone()
                    if row: return row[0]
 
                    # [GATE 4] NEW ENTITY CREATION
                    # Generate New ID
                    cur.execute("SELECT bu_id FROM dim_business_units WHERE bu_id LIKE 'BU%' ORDER BY bu_id DESC LIMIT 1")
                    last_id = cur.fetchone()
                    if last_id:
                        num_part = re.sub(r'\D', '', last_id[0])
                        num = int(num_part) + 1 if num_part else 1
                        new_id = f"BU{num:03d}"
                    else:
                        new_id = "BU001"
                   
                    # Ensure ZAMIL_GROUP root exists
                    try:
                        cur.execute("INSERT INTO dim_business_units (bu_id, bu_name) VALUES ('ZAMIL_GROUP', 'Zamil Group') ON CONFLICT DO NOTHING")
                    except: pass
                   
                    # Auto-Insert
                    cur.execute("""
                        INSERT INTO dim_business_units (bu_id, bu_name, parent_bu_id, level)
                        VALUES (%s, %s, 'ZAMIL_GROUP', 1)
                    """, (new_id, clean_name))
                    conn.commit()
                    return new_id
        except Exception as e:
            logger.error(f" [DB] BU Resolution failed for {bu_name}: {e}")
            return "ZAMIL_GROUP"
 
    def fetch_recursive_children(self, parent_id: str) -> List[str]:
        """Returns the list of all descendant BU_IDs using recursive CTE."""
        try:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        WITH RECURSIVE bu_tree AS (
                            SELECT bu_id FROM dim_business_units WHERE bu_id = %s
                            UNION ALL
                            SELECT d.bu_id FROM dim_business_units d
                            JOIN bu_tree bt ON d.parent_bu_id = bt.bu_id
                        )
                        SELECT bu_id FROM bu_tree
                    """, (parent_id,))
                    return [r[0] for r in cur.fetchall()]
        except: return [parent_id]
 
    def list_bus(self) -> List[str]:
        """Returns the list of human-readable BU names for UI registry."""
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT bu_name FROM dim_business_units ORDER BY bu_id")
                res = [r[0] for r in cur.fetchall()]
            conn.close()
            return res
 
    def get_all_bu_ids(self) -> List[str]:
        """Returns the machine-readable BU IDs."""
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT bu_id FROM dim_business_units ORDER BY bu_id")
                res = [r[0] for r in cur.fetchall()]
            conn.close()
            return res
 
 
 
 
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
 
    def is_extraction_processed(self, extraction_id: str) -> bool:
        """Checks if a document has already been successfully processed."""
        try:
            with self._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        "SELECT status FROM Email_data_Extracter WHERE id = %s",
                        (extraction_id,)
                    )
                    row = cur.fetchone()
                    return row is not None and row[0] == 'COMPLETED'
        except:
            return False
 
    def fetch_ingestion_logs(self, limit: int = 100) -> List[Dict[str, Any]]:
        """Retrieves history of processed financial documents."""
        with self._conn() as conn:
            with conn.cursor(cursor_factory=RealDictCursor) as cur:
                cur.execute("""
                    SELECT * FROM Email_data_Extracter
                    ORDER BY processed_at DESC
                    LIMIT %s
                """, (limit,))
                return [dict(r) for r in cur.fetchall()]
 
