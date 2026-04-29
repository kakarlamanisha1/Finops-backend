import pandas as pd
from datetime import datetime

class APEngine:
    """
    Analyzes Payables and upcoming obligations.
    """
    def compute(self, ap_df: pd.DataFrame):
        if ap_df.empty:
            return {"7_days": 0, "15_days": 0, "30_days": 0}

        # Handle due dates
        today = pd.Timestamp(datetime.today())
        # In the schema, ap_transactions has 'date', but some might have 'due_date' in extra_data
        # For now we use 'date' + 30 days as a proxy or if due_date exists
        ap_df['date'] = pd.to_datetime(ap_df['date'])
        
        # If 'due_date' isn't a column, check extra_data or assume 30 days
        if 'due_date' not in ap_df.columns:
            ap_df['due_date'] = ap_df['date'] + pd.Timedelta(days=30)
        else:
            ap_df['due_date'] = pd.to_datetime(ap_df['due_date'])

        ap_df["days_due"] = (ap_df["due_date"] - today).dt.days

        return {
            "7_days": float(ap_df[(ap_df["days_due"] <= 7) & (ap_df["days_due"] >= 0)]["amount"].sum()),
            "15_days": float(ap_df[(ap_df["days_due"] <= 15) & (ap_df["days_due"] >= 0)]["amount"].sum()),
            "30_days": float(ap_df[(ap_df["days_due"] <= 30) & (ap_df["days_due"] >= 0)]["amount"].sum())
        }
