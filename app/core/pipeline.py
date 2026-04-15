import pandas as pd
import os
from app.database.db_manager import DatabaseManager
from app.core.intelligence_engine import IntelligenceEngine

db = DatabaseManager()   # single shared instance, single DB


class FinancialPipeline:
    def __init__(self):
        self.column_mapping = {
            'Date': 'Date',
            'BU_ID': 'BU_ID',
            'BU_Name': 'BU_Name',
            'Net_Revenue': 'Net_Revenue',
            'Target_Revenue': 'Target_Revenue',
            'Forecast_Revenue': 'Forecast_Revenue',
            'COGS': 'COGS',
            'OpEx': 'OpEx',
            'Fixed_Cost': 'Fixed_Cost',
            'Variable_Cost': 'Variable_Cost',
            'Cash_Inflow': 'Cash_Inflow',
            'Cash_Outflow': 'Cash_Outflow',
            'Receivables': 'Receivables',
            'Payables': 'Payables',
            'Inventory': 'Inventory',
            'Credit_Sales': 'Credit_Sales',
            'Credit_Purchases': 'Credit_Purchases',
            'Travel_Exp': 'Travel_Exp',
        }

    # ─── Data Cleaning ────────────────────────────────────────────────────────

    def refine_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """Self-healing cleaner for the 18-column schema."""
        df = df.rename(columns=self.column_mapping)

        # Ensure all required columns exist with safe defaults
        required = {
            'Date': '2000-01-01', 'BU_ID': 'N/A', 'BU_Name': 'Unknown',
            'Net_Revenue': 0.0, 'Target_Revenue': 0.0, 'Forecast_Revenue': 0.0,
            'COGS': 0.0, 'OpEx': 0.0, 'Fixed_Cost': 0.0, 'Variable_Cost': 0.0,
            'Cash_Inflow': 0.0, 'Cash_Outflow': 0.0, 'Receivables': 0.0,
            'Payables': 0.0, 'Inventory': 0.0, 'Credit_Sales': 0.0,
            'Credit_Purchases': 0.0, 'Travel_Exp': 0.0,
        }
        for col, default in required.items():
            if col not in df.columns:
                df[col] = default

        # Clean string columns
        for col in ['BU_ID', 'BU_Name']:
            df[col] = df[col].astype(str).str.strip().replace('nan', 'Unknown')

        # Standardise dates
        df['Date'] = pd.to_datetime(df['Date'], errors='coerce') \
                       .dt.strftime('%Y-%m-%d') \
                       .fillna('2000-01-01')

        # Strip currency symbols and convert to float
        numeric_cols = [
            'Net_Revenue', 'Target_Revenue', 'Forecast_Revenue',
            'COGS', 'OpEx', 'Fixed_Cost', 'Variable_Cost',
            'Cash_Inflow', 'Cash_Outflow', 'Receivables', 'Payables',
            'Inventory', 'Credit_Sales', 'Credit_Purchases', 'Travel_Exp',
        ]
        for col in numeric_cols:
            df[col] = pd.to_numeric(
                df[col].astype(str).str.replace(r'[$,SAR\s]', '', regex=True),
                errors='coerce'
            ).fillna(0.0)

        # De-duplicate: keep latest row per (Date, BU_ID)
        return df.drop_duplicates(subset=['Date', 'BU_ID'], keep='last')

    # ─── Upload ───────────────────────────────────────────────────────────────

    def run(self, file_path: str) -> int:
        """
        Ingest a CSV/Excel file into finops.db.
        - Detects BU_Name from the file.
        - If {bu_name}_raw table exists → upserts (update or insert).
        - If new BU → creates {bu_name}_raw table automatically.
        Returns the count of stored rows.
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(file_path)

        df = pd.read_excel(file_path) if file_path.endswith(('.xlsx', '.xls')) else pd.read_csv(file_path)
        df = self.refine_data(df)

        if 'BU_Name' not in df.columns:
            return 0

        total = 0
        for bu_name, group_df in df.groupby('BU_Name'):
            bu_name = str(bu_name).strip()
            if not bu_name or bu_name.lower() == 'nan':
                continue

            records = group_df.to_dict(orient='records')
            print(f" [Upload] BU='{bu_name}' → {len(records)} rows (upsert into {bu_name.lower().replace(' ', '_')}_raw)")
            db.upsert_raw(bu_name, records)
            total += len(records)

        return total

    # ─── Analyse ─────────────────────────────────────────────────────────────

    def analyse_business(self, bu_name: str) -> int:
        """
        Run the Intelligence Engine for a specific BU.
        Reads from {bu}_raw, writes computed insights to {bu}_insights.
        """
        print(f" [*] Analysing: '{bu_name}'")

        raw_data = db.fetch_raw(bu_name)
        if not raw_data:
            raise ValueError(f"No raw data found for '{bu_name}'. Upload data first.")

        df = pd.DataFrame(raw_data)
        engine = IntelligenceEngine(bu_name)
        engine.process_insights(df)

        return len(df)

    # ─── List ─────────────────────────────────────────────────────────────────

    def list_available_bus(self) -> list:
        """Lists all BUs that have raw data (can be analysed)."""
        return db.list_bus()

    def list_analysed_bus(self) -> list:
        """Lists all BUs that have completed insights."""
        return db.list_analysed_bus()
