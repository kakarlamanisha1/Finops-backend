import pandas as pd
import numpy as np
from app.database.db_manager import DatabaseManager

_db = DatabaseManager()

class MasterAggregator:
    """Consolidates metrics across ALL available Business Units for a global view."""

    def get_global_dashboard(self):
        """Fetches and merges all BU insights and forecasts into a single 'All BU' dataset."""
        bus = _db.list_bus()
        bus = [b for b in bus if b.lower() not in ('finsight_general', 'global_ingestion')]
        
        all_insights = []
        all_forecasts = []

        for bu in bus:
            ins = _db.fetch_insights(bu)
            forc = _db.fetch_forecasts(bu)
            if ins: all_insights.extend(ins)
            if forc: all_forecasts.extend(forc)

        if not all_insights:
            return []

        # 1. Process Historical Aggregation
        df_ins = pd.DataFrame(all_insights)
        df_global_ins = self._aggregate_dataframe(df_ins, "Verified")

        # 2. Process Forecast Aggregation
        df_forc = pd.DataFrame(all_forecasts)
        if not df_forc.empty:
            df_global_forc = self._aggregate_dataframe(df_forc, "Projected")
            # Combine history + future
            return pd.concat([df_global_ins, df_global_forc], ignore_index=True).to_dict(orient="records")
        
        return df_global_ins.to_dict(orient="records")

    def _aggregate_dataframe(self, df, status):
        """Sums absolute metrics and recalculates global margins across BUs."""
        df['Date'] = pd.to_datetime(df['Date'])
        
        # Absolute Metrics to Sum
        # NOTE: Working_Capital is NOT summed — it is a point-in-time balance sheet item.
        # It is recalculated from component sums: Receivables + Inventory - Payables.
        sum_cols = [
            'Net_Revenue', 'Target_Revenue', 'Forecast_Revenue', 
            'EBITDA', 'Net_Profit', 'Cash_Inflow', 'Cash_Outflow', 
            'Net_Cash_Flow', 'Receivables', 'Payables', 'Inventory', 
            'COGS', 'OpEx', 'Fixed_Cost', 
            'Variable_Cost', 'Travel_Exp'
        ]
        
        # Performance Metrics to Average
        avg_cols = ['Forecast_Accuracy', 'Data_Confidence_Score', 'OCR_Confidence']
        
        # Group by Date
        agg_rules = {c: 'sum' for c in sum_cols if c in df.columns}
        agg_rules.update({c: 'mean' for c in avg_cols if c in df.columns})
        
        global_df = df.groupby('Date').agg(agg_rules).reset_index()
        
        # ─── Recalculate Global Margins (V5 Elite - Forecast Aware) ──────────
        # Use the maximum of Actual or Forecast revenue as the base for percentages
        # We calculate this on the aggregated global_df to ensure month-level precision
        global_df['rev_base'] = global_df[['Net_Revenue', 'Forecast_Revenue']].max(axis=1).replace(0, np.nan)
        
        global_df['EBITDA_Percentage'] = (global_df['EBITDA'] / global_df['rev_base'] * 100).fillna(0)
        global_df['Net_Profit_Percentage'] = (global_df['Net_Profit'] / global_df['rev_base'] * 100).fillna(0)
        
        # Recalculate Global DSO/DPO (Consolidated Balance Sheet Logic)
        global_df['DSO'] = (global_df['Receivables'] / global_df['rev_base'] * 30).fillna(0)
        global_df['DPO'] = (global_df['Payables'] / (global_df['COGS'].replace(0, 1)) * 30).fillna(0)
        global_df['Inventory_Days'] = (global_df['Inventory'] / (global_df['COGS'].replace(0, 1)) * 30).fillna(0)
        
        # Recalculate Working Capital from component sums (not double-summed)
        global_df['Working_Capital'] = global_df['Receivables'] + global_df['Inventory'] - global_df['Payables']
        
        global_df = global_df.drop(columns=['rev_base'])
        
        # Global Metadata
        global_df['BU_Name'] = "All BU"
        global_df['BU_ID'] = "ALL"
        global_df['Processing_Status'] = status
        global_df['Date'] = global_df['Date'].dt.strftime('%Y-%m-%d')
        
        # High-level summary text
        global_df['AI_Summary'] = global_df.apply(self._generate_global_summary, axis=1)
        
        return global_df

    def _generate_global_summary(self, row):
        rev = row.get('Net_Revenue', 0)
        ebitda_pct = row.get('EBITDA_Percentage', 0)
        cf = row.get('Net_Cash_Flow', 0)
        
        def fmt(v):
            a = abs(v)
            if a >= 1_000_000: return f"${a/1_000_000:.2f}M"
            return f"${a/1_000:.0f}K"

        return (
            f"Group Consolidated View: Total Revenue {fmt(rev)} with an aggregated EBITDA of {ebitda_pct:.1f}%. "
            f"Consolidated liquidity position is {fmt(cf)}."
        )
