import sqlite3
import os
import re
from typing import List, Dict, Any

# Absolute database path for the entire application (root data folder)
# __file__ is app/database/db_manager.py, so we go up 3 levels to reach the root
BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_PATH = os.path.join(BASE_DIR, "data", "finops.db")

# ─── Raw table columns ───────────────────────────────────────────────────────
RAW_COLUMNS = [
    "Date", "BU_ID", "BU_Name",
    "Net_Revenue", "Target_Revenue", "Forecast_Revenue",
    "COGS", "OpEx", "Fixed_Cost", "Variable_Cost", "Travel_Exp",
    "Cash_Inflow", "Cash_Outflow",
    "Receivables", "Payables", "Inventory",
    "Credit_Sales", "Credit_Purchases",
]

# ─── Insights table columns ───────────────────────────────────────────────────
INSIGHTS_COLUMNS = [
    "Date", "BU_ID", "Processing_Status",
    "Net_Revenue", "Target_Revenue", "Forecast_Revenue",
    "Revenue_vs_Target_Percentage",
    "EBITDA", "EBITDA_Percentage",
    "Net_Profit", "Net_Profit_Percentage", "Margin_Bridge",
    "Cash_Inflow", "Cash_Outflow", "Net_Cash_Flow", "Liquidity_Status",
    "Receivables", "Payables", "Inventory",
    "Working_Capital", "DSO", "DPO", "Inventory_Days",
    "COGS", "OpEx", "Fixed_Cost", "Variable_Cost", "Travel_Exp",
    "Anomaly_Travel_Flag",
    "Forecast_Accuracy", "Variance_Amount", "Variance_Percentage",
    "Risk_Severity", "Risk_Alert_Type", "Risk_Description",
    "Revenue_Growth_Percentage",
    "Scenario_Profit_Impact",
    "Data_Confidence_Score",
    "AI_Summary",
]


def _safe_table_name(bu_name: str) -> str:
    """Sanitize BU name into a safe SQLite table name prefix."""
    safe = re.sub(r"[^a-zA-Z0-9_]", "_", bu_name.strip()).lower()
    return safe


class DatabaseManager:
    """
    Single-DB architecture: one finops.db, dynamic tables per BU.

    Table naming:
        Raw data  → {bu}_raw        e.g. sales_raw
        Insights  → {bu}_insights   e.g. sales_insights
    """

    def __init__(self):
        os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
        self._init_db()

    # ─── Connection ──────────────────────────────────────────────────────────

    def _conn(self):
        conn = sqlite3.connect(DB_PATH, timeout=30.0)
        conn.row_factory = sqlite3.Row
        # Ensure WAL mode
        conn.execute("PRAGMA journal_mode=WAL;")
        
        # ─── Self-Healing Bootstrap ───
        # Ensure the registry exists on every connection attempt
        conn.execute("""
            CREATE TABLE IF NOT EXISTS _bu_registry (
                bu_name      TEXT PRIMARY KEY,
                table_prefix TEXT NOT NULL,
                created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                last_upload  TIMESTAMP,
                last_analyse TIMESTAMP
            )
        """)
        conn.commit()
        return conn

    # ─── Bootstrap ───────────────────────────────────────────────────────────

    def _init_db(self):
        """Create the metadata registry table on first run."""
        with self._conn() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS _bu_registry (
                    bu_name      TEXT PRIMARY KEY,
                    table_prefix TEXT NOT NULL,
                    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    last_upload  TIMESTAMP,
                    last_analyse TIMESTAMP
                )
            """)
            conn.commit()
            print(f" [DB] Initialized at: {DB_PATH}")

    # ─── Registry helpers ─────────────────────────────────────────────────────

    def register_bu(self, bu_name: str):
        prefix = _safe_table_name(bu_name)
        with self._conn() as conn:
            conn.execute("""
                INSERT INTO _bu_registry (bu_name, table_prefix, last_upload)
                VALUES (?, ?, CURRENT_TIMESTAMP)
                ON CONFLICT(bu_name) DO UPDATE SET last_upload = CURRENT_TIMESTAMP
            """, (bu_name, prefix))
            conn.commit()
        return prefix

    def mark_analysed(self, bu_name: str):
        with self._conn() as conn:
            conn.execute("""
                UPDATE _bu_registry SET last_analyse = CURRENT_TIMESTAMP WHERE bu_name = ?
            """, (bu_name,))
            conn.commit()

    def list_bus(self) -> List[str]:
        """Return all registered BU names (ones with raw data uploaded)."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT bu_name FROM _bu_registry ORDER BY bu_name"
            ).fetchall()
        return [r["bu_name"] for r in rows]

    def list_analysed_bus(self) -> List[str]:
        """Return BU names that have been analysed (insights table exists)."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT bu_name FROM _bu_registry WHERE last_analyse IS NOT NULL ORDER BY bu_name"
            ).fetchall()
        return [r["bu_name"] for r in rows]

    def get_prefix(self, bu_name: str) -> str | None:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT table_prefix FROM _bu_registry WHERE bu_name = ?", (bu_name,)
            ).fetchone()
        return row["table_prefix"] if row else None

    # ─── Table creation ───────────────────────────────────────────────────────

    def _ensure_raw_table(self, prefix: str):
        """Create {prefix}_raw table if it doesn't exist."""
        table = f"{prefix}_raw"
        cols_ddl = ",\n    ".join(
            f"{c} TEXT" if c in ("Date", "BU_ID", "BU_Name") else f"{c} REAL DEFAULT 0.0"
            for c in RAW_COLUMNS
        )
        with self._conn() as conn:
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    {cols_ddl},
                    Created_At TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (Date, BU_ID)
                )
            """)
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{prefix}_raw_date ON {table} (Date)")
            conn.commit()
        return table

    def _ensure_insights_table(self, prefix: str):
        """Create {prefix}_insights table if it doesn't exist."""
        table = f"{prefix}_insights"
        return self._create_structured_table(prefix, table)

    def _ensure_forecasts_table(self, prefix: str):
        """Create {prefix}_forecasts table if it doesn't exist."""
        table = f"{prefix}_forecasts"
        return self._create_structured_table(prefix, table)

    def _create_structured_table(self, prefix: str, table: str):
        """Internal helper to create identical schema for insights/forecasts."""
        type_map = {
            "Date": "TEXT", "BU_ID": "TEXT", "Processing_Status": "TEXT",
            "Liquidity_Status": "TEXT", "Risk_Severity": "TEXT",
            "Risk_Alert_Type": "TEXT", "Risk_Description": "TEXT",
            "AI_Summary": "TEXT", "Anomaly_Travel_Flag": "INTEGER DEFAULT 0",
        }
        cols_ddl = ",\n    ".join(
            f"{c} {type_map.get(c, 'REAL DEFAULT 0.0')}"
            for c in INSIGHTS_COLUMNS
        )
        with self._conn() as conn:
            conn.execute(f"""
                CREATE TABLE IF NOT EXISTS {table} (
                    {cols_ddl},
                    PRIMARY KEY (Date, BU_ID)
                )
            """)
            conn.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_date ON {table} (Date)")
            conn.commit()
        return table

    # ─── Write operations ─────────────────────────────────────────────────────

    def upsert_raw(self, bu_name: str, records: List[Dict[str, Any]]):
        """Upsert raw uploaded rows into {bu}_raw table."""
        if not records:
            return
        prefix = self.register_bu(bu_name)
        table  = self._ensure_raw_table(prefix)

        cols  = [c for c in RAW_COLUMNS if c in records[0]]
        ph    = ", ".join([f":{c}" for c in cols])
        col_list = ", ".join(cols)
        sql   = f"INSERT OR REPLACE INTO {table} ({col_list}) VALUES ({ph})"

        with self._conn() as conn:
            conn.executemany(sql, records)
            conn.commit()

    def upsert_insights(self, bu_name: str, records: List[Dict[str, Any]]):
        """Upsert computed insight rows into {bu}_insights table (Verified only)."""
        if not records:
            return
        
        # Safety Filter: Only allow Verified status here
        verified_only = [r for r in records if r.get('Processing_Status') == 'Verified']
        if not verified_only:
            return

        prefix = self.get_prefix(bu_name) or _safe_table_name(bu_name)
        table  = self._ensure_insights_table(prefix)
        
        # Cleanup: Remove any accidental "Projected" rows that might have leaked in before
        with self._conn() as conn:
            conn.execute(f"DELETE FROM {table} WHERE Processing_Status = 'Projected'")
            conn.commit()

        self._batch_upsert(table, verified_only)
        self.mark_analysed(bu_name)

    def upsert_forecasts(self, bu_name: str, records: List[Dict[str, Any]]):
        """Upsert projected AI forecasting rows into {bu}_forecasts table."""
        if not records:
            return
        prefix = self.get_prefix(bu_name) or _safe_table_name(bu_name)
        table  = self._ensure_forecasts_table(prefix)
        self._batch_upsert(table, records)

    def _batch_upsert(self, table: str, records: List[Dict[str, Any]]):
        """Internal helper for bulk upserting dicts to a table."""
        cols     = list(records[0].keys())
        ph       = ", ".join([f":{c}" for c in cols])
        col_list = ", ".join(cols)
        sql      = f"INSERT OR REPLACE INTO {table} ({col_list}) VALUES ({ph})"

        with self._conn() as conn:
            conn.executemany(sql, records)
            conn.commit()

    # ─── Read operations ──────────────────────────────────────────────────────

    def fetch_raw(self, bu_name: str) -> List[Dict]:
        """Fetch raw rows for a BU ordered chronologically."""
        prefix = self.get_prefix(bu_name)
        if not prefix:
            return []
        table = f"{prefix}_raw"
        with self._conn() as conn:
            rows = conn.execute(
                f"SELECT * FROM {table} ORDER BY Date ASC"
            ).fetchall()
        return [dict(r) for r in rows]

    def fetch_insights(self, bu_name: str) -> List[Dict]:
        """Fetch insight rows (Verified) for a BU, newest first."""
        prefix = self.get_prefix(bu_name)
        if not prefix:
            return []
        return self._fetch_ordered(f"{prefix}_insights")

    def fetch_forecasts(self, bu_name: str) -> List[Dict]:
        """Fetch forecast rows (Projected) for a BU, newest first."""
        prefix = self.get_prefix(bu_name)
        if not prefix:
            return []
        return self._fetch_ordered(f"{prefix}_forecasts")

    def _fetch_ordered(self, table: str) -> List[Dict]:
        """Internal helper for ordered selection."""
        with self._conn() as conn:
            # Check table exists first
            exists = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name=?", (table,)
            ).fetchone()
            if not exists:
                return []
            rows = conn.execute(
                f"SELECT * FROM {table} ORDER BY Date DESC"
            ).fetchall()
        return [dict(r) for r in rows]
