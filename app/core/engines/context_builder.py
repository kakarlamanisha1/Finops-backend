import pandas as pd
from app.database.db_manager import DatabaseManager

class FinancialContextBuilder:
    def __init__(self, db_manager: DatabaseManager = None):
        self.db = db_manager or DatabaseManager()

    def build_context(self, bu_id: str):
        """
        Gathers raw data from all 4 modular pillars and aggregates into a unified context.
        """
        # Fetch raw data from DB
        gl_entries = self.db.fetch_gl(bu_id)
        ar_tx = self.db.fetch_ar(bu_id)
        ap_tx = self.db.fetch_ap(bu_id)
        cash_tx = self.db.fetch_cash(bu_id)

        # Convert to DataFrames
        gl_df = pd.DataFrame(gl_entries)
        ar_df = pd.DataFrame(ar_tx)
        ap_df = pd.DataFrame(ap_tx)
        cash_df = pd.DataFrame(cash_tx)

        # Ensure numeric types
        if not gl_df.empty:
            gl_df['amount'] = pd.to_numeric(gl_df['amount'], errors='coerce').fillna(0)
        if not ar_df.empty:
            ar_df['amount'] = pd.to_numeric(ar_df['amount'], errors='coerce').fillna(0)
        if not ap_df.empty:
            ap_df['amount'] = pd.to_numeric(ap_df['amount'], errors='coerce').fillna(0)
        if not cash_df.empty:
            cash_df['amount'] = pd.to_numeric(cash_df['amount'], errors='coerce').fillna(0)

        # Build Context structure
        context = {
            "bu_id": bu_id,
            "gl": gl_df,
            "ar": ar_df,
            "ap": ap_df,
            "cash": cash_df,
            "summary": self._generate_summary(gl_df, ar_df, ap_df, cash_df)
        }
        
        return context

    def _generate_summary(self, gl, ar, ap, cash):
        """Standardized outputs for all engines."""
        revenue = 0
        expenses = 0
        receivables = 0
        payables = 0
        cash_in = 0
        cash_out = 0

        if not gl.empty:
            # Simple heuristic: filter by account name/code if possible, 
            # for now following the user's requested structure logic
            revenue = gl[gl['account_code'].str.contains('REV', case=False, na=False)]['amount'].sum()
            expenses = gl[gl['account_code'].str.contains('EXP', case=False, na=False)]['amount'].sum()

        if not ar.empty:
            receivables = ar[ar['status'].isin(['PENDING', 'OVERDUE'])]['amount'].sum()

        if not ap.empty:
            payables = ap[ap['status'].isin(['PENDING', 'OVERDUE'])]['amount'].sum()

        if not cash.empty:
            cash_in = cash[cash['transaction_type'].str.contains('INFLOW|RECEIPT', case=False, na=False)]['amount'].sum()
            cash_out = cash[cash['transaction_type'].str.contains('OUTFLOW|PAYMENT', case=False, na=False)]['amount'].sum()

        return {
            "revenue": float(revenue),
            "expenses": float(expenses),
            "receivables": float(receivables),
            "payables": float(payables),
            "cash_in": float(cash_in),
            "cash_out": float(cash_out)
        }
