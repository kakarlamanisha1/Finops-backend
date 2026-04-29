from datetime import datetime
import pandas as pd

class AREngine:
    """
    Analyzes Receivables health, aging, and collection efficiency.
    """
    def compute(self, ar_df: pd.DataFrame):
        if ar_df.empty:
            return {
                "aging": {"0-30": 0, "30-60": 0, "60-90": 0, "90+": 0},
                "collection_efficiency": 0.0
            }

        # Aging Analysis
        today = pd.Timestamp(datetime.today())
        ar_df['date'] = pd.to_datetime(ar_df['date'])
        ar_df['days_overdue'] = (today - ar_df['date']).dt.days

        def bucket(days):
            if days <= 30: return "0-30"
            elif days <= 60: return "30-60"
            elif days <= 90: return "60-90"
            return "90+"

        ar_df["bucket"] = ar_df["days_overdue"].apply(bucket)
        aging_dict = ar_df.groupby("bucket")["amount"].sum().to_dict()
        
        # Ensure all buckets exist
        for b in ["0-30", "30-60", "60-90", "90+"]:
            if b not in aging_dict:
                aging_dict[b] = 0.0

        # Collection Efficiency
        total_amount = ar_df["amount"].sum()
        paid_amount = ar_df[ar_df["status"] == "PAID"]["amount"].sum()
        efficiency = round(paid_amount / total_amount, 2) if total_amount > 0 else 1.0

        return {
            "aging": aging_dict,
            "collection_efficiency": efficiency
        }
