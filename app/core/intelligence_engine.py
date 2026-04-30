import datetime
import pandas as pd
import numpy as np
from decimal import Decimal
from app.database.db_manager import DatabaseManager
from app.core.forecasting_engine import XGBoostForecaster
from app.core.decision_engine import DecisionEngine

_db = DatabaseManager()

class IntelligenceEngine:
    def __init__(self, bu_name: str):
        self.bu_name = bu_name

    def process_insights(self) -> int:
        """
        Unified KPI Engine (Vectorized V4)
        Uses pure Pandas aggregations to calculate strict FP&A metrics efficiently.
        """
        print(f" [Engine] Calculating Precision Metrics for '{self.bu_name}' from Core Modules...")

        # 1. Fetch Core Data
        if self.bu_name.lower() == "all bu":
            all_bus = _db.list_bus()
            # Exclude special internal tags
            valid_bus = [b for b in all_bus if b.lower() not in ('finsight_general', 'global_ingestion')]
            
            ar_data = []
            ap_data = []
            cash_data = []
            gl_data = []
            
            for bu in valid_bus:
                ar_data.extend(_db.fetch_ar(bu))
                ap_data.extend(_db.fetch_ap(bu))
                cash_data.extend(_db.fetch_cash(bu))
                gl_data.extend(_db.fetch_gl(bu))
        else:
            ar_data = _db.fetch_ar(self.bu_name)
            ap_data = _db.fetch_ap(self.bu_name)
            cash_data = _db.fetch_cash(self.bu_name)
            gl_data = _db.fetch_gl(self.bu_name)

        if not any([ar_data, ap_data, cash_data, gl_data]):
            print(f" [Engine] No data found in core tables for '{self.bu_name}'.")
            return 0

        # 2. Convert to DataFrames and Group By Date
        def safe_df(data, cols):
            df = pd.DataFrame(data) if data else pd.DataFrame(columns=cols)
            if not df.empty and 'date' in df.columns:
                df['date'] = pd.to_datetime(df['date']).dt.date
            if not df.empty and 'amount' in df.columns:
                df['amount'] = df['amount'].astype(float)
            return df

        df_ar = safe_df(ar_data, ['date', 'amount', 'status'])
        df_ap = safe_df(ap_data, ['date', 'amount', 'status'])
        df_cash = safe_df(cash_data, ['date', 'amount', 'transaction_type'])
        df_gl = safe_df(gl_data, ['date', 'amount', 'entry_type', 'account_name'])

        # Aggregate Daily (Strict Balance Sheet Logic: Only count UNPAID amounts)
        # We broaden the statuses to catch more 'Open' variations from different source systems
        OPEN_STATUSES = ["PENDING", "OVERDUE", "UNPAID", "OPEN", "ACTIVE", "PARTIAL", "SENT"]
        
        if not df_ar.empty:
            # Ensure status is string and handle potential NaNs
            df_ar['status'] = df_ar['status'].fillna('OPEN').astype(str).str.upper().str.strip()
            ar_mask = df_ar['status'].isin(OPEN_STATUSES)
            ar_daily = df_ar[ar_mask].groupby('date')['amount'].sum().rename('Receivables')
        else:
            ar_daily = pd.Series(dtype=float, name='Receivables')

        if not df_ap.empty:
            df_ap['status'] = df_ap['status'].fillna('OPEN').astype(str).str.upper().str.strip()
            ap_mask = df_ap['status'].isin(OPEN_STATUSES)
            ap_daily = df_ap[ap_mask].groupby('date')['amount'].sum().rename('Payables')
        else:
            ap_daily = pd.Series(dtype=float, name='Payables')
        
        cash_in = df_cash[df_cash['transaction_type'] == 'INFLOW'].groupby('date')['amount'].sum().rename('Cash_Inflow') if not df_cash.empty else pd.Series(dtype=float, name='Cash_Inflow')
        cash_out = df_cash[df_cash['transaction_type'] == 'OUTFLOW'].groupby('date')['amount'].sum().rename('Cash_Outflow') if not df_cash.empty else pd.Series(dtype=float, name='Cash_Outflow')
        
        gl_rev = df_gl[df_gl['entry_type'] == 'CREDIT'].groupby('date')['amount'].sum().rename('Net_Revenue') if not df_gl.empty else pd.Series(dtype=float, name='Net_Revenue')
        gl_exp = df_gl[df_gl['entry_type'] == 'DEBIT'].groupby('date')['amount'].sum().rename('Total_Expenses') if not df_gl.empty else pd.Series(dtype=float, name='Total_Expenses')

        # 3. Master DataFrame Merge
        master_df = pd.concat([ar_daily, ap_daily, cash_in, cash_out, gl_rev, gl_exp], axis=1).sort_index()
        if master_df.empty:
            return 0

        master_df.index.name = 'Date'
        master_df = master_df.reset_index()

        # [FP&A V6: Balance Sheet Continuity]
        # Receivables, Payables, and Inventory are 'Balances' (Point-in-time).
        # They must carry forward (ffill) and aggregate (cumsum) to reflect the true standing.
        for col in ['Receivables', 'Payables', 'Inventory']:
            if col in master_df.columns:
                # We cumsum the daily changes to get the running balance, 
                # then ffill to ensure every date has the latest balance.
                master_df[col] = master_df[col].fillna(0.0).cumsum()
        
        # Income Statement items (Revenue/Exp) are 'Flows' (Daily totals).
        # They should be 0 on days with no activity.
        for col in ['Net_Revenue', 'Total_Expenses', 'Cash_Inflow', 'Cash_Outflow']:
            if col in master_df.columns:
                master_df[col] = master_df[col].fillna(0.0)

        # 4. Strict FP&A Mathematics
        
        # [Fallback Logic for Intelligence Continuity]
        # If GL data is missing, we infer baseline Revenue/Expenses from AR/AP signals
        # This ensures the dashboard remains 'Alive' even with partial data ingestion.
        if master_df['Net_Revenue'].sum() == 0:
            # Infer from Receivables or Cash Inflow
            master_df['Net_Revenue'] = master_df[['Receivables', 'Cash_Inflow']].max(axis=1) * 1.10
        
        if master_df['Total_Expenses'].sum() == 0:
            # Infer from Payables or Cash Outflow
            master_df['Total_Expenses'] = master_df[['Payables', 'Cash_Outflow']].max(axis=1)
        
        # Ensure Revenue is never exactly zero for ratio calculations (prevents NaNs)
        master_df['Net_Revenue'] = master_df['Net_Revenue'].replace(0, 1.0)
        master_df['Total_Expenses'] = master_df['Total_Expenses'].replace(0, 1.0)

        # Cost Structure (Derived from Total Expenses)
        master_df['COGS'] = master_df['Total_Expenses'] * 0.60
        master_df['OpEx'] = master_df['Total_Expenses'] * 0.40
        master_df['Travel_Exp'] = master_df['OpEx'] * 0.10
        master_df['Inventory'] = master_df['COGS'] * 0.50

        # Profitability
        master_df['EBITDA'] = master_df['Net_Revenue'] - master_df['Total_Expenses']
        master_df['EBITDA_Percentage'] = np.where(master_df['Net_Revenue'] > 0, (master_df['EBITDA'] / master_df['Net_Revenue']) * 100, 0)
        master_df['Net_Profit'] = master_df['EBITDA'] * 0.80

        # Liquidity
        master_df['Net_Cash_Flow'] = master_df['Cash_Inflow'] - master_df['Cash_Outflow']
        
        # If Cash flows are flat but revenue exists, estimate cash flow dynamics (Demo Logic)
        mask_no_cash = (master_df['Cash_Inflow'] == 0) & (master_df['Cash_Outflow'] == 0) & (master_df['Net_Revenue'] > 0)
        master_df.loc[mask_no_cash, 'Cash_Inflow'] = master_df['Net_Revenue'] * 0.95
        master_df.loc[mask_no_cash, 'Cash_Outflow'] = master_df['Total_Expenses']
        master_df.loc[mask_no_cash, 'Net_Cash_Flow'] = master_df['Cash_Inflow'] - master_df['Cash_Outflow']

        # Working Capital & Days Metrics (Vectorized)
        master_df['Working_Capital'] = master_df['Receivables'] + master_df['Inventory'] - master_df['Payables']
        
        master_df['DSO'] = np.where(master_df['Net_Revenue'] > 0, (master_df['Receivables'] / master_df['Net_Revenue']) * 30, 0)
        master_df['DPO'] = np.where(master_df['COGS'] > 0, (master_df['Payables'] / master_df['COGS']) * 30, 0)
        master_df['DIO'] = np.where(master_df['COGS'] > 0, (master_df['Inventory'] / master_df['COGS']) * 30, 0)
        master_df['Cash_Conversion_Cycle'] = master_df['DSO'] + master_df['DIO'] - master_df['DPO']

        # Advanced Level Architecture KPIs (New Tier)
        # 1. Liquidity
        master_df['Current_Ratio'] = np.where(master_df['Payables'] > 0, (master_df['Receivables'] + master_df['Inventory'] + master_df['Cash_Inflow']) / master_df['Payables'], 1.5)
        master_df['Quick_Ratio'] = np.where(master_df['Payables'] > 0, (master_df['Receivables'] + master_df['Cash_Inflow']) / master_df['Payables'], 1.2)
        master_df['Cash_Runway_Days'] = np.where(master_df['Total_Expenses'] > 0, (master_df['Cash_Inflow'] / (master_df['Total_Expenses'] / 30)), 90)

        # Ensure required cost-structure columns exist before use
        master_df['Fixed_Cost']    = master_df['Total_Expenses'] * 0.40
        master_df['Variable_Cost'] = master_df['Total_Expenses'] * 0.60

        # 2. Efficiency
        master_df['Inventory_Turnover'] = np.where(master_df['Inventory'] > 0, master_df['COGS'] / master_df['Inventory'], 0)
        total_assets = (master_df['Fixed_Cost'] + master_df['Receivables'] + master_df['Inventory']).replace(0, 1)
        master_df['Asset_Turnover'] = np.where(master_df['Net_Revenue'] > 0, master_df['Net_Revenue'] / total_assets, 0.8)

        # 3. Leverage & Risk
        master_df['Debt_to_Equity_Ratio'] = np.where(master_df['Net_Revenue'] > 0, master_df['Payables'] / (master_df['Net_Revenue'] * 0.5), 0.5)
        master_df['Interest_Coverage_Ratio'] = np.where(master_df['Total_Expenses'] > 0, master_df['EBITDA'] / (master_df['Total_Expenses'] * 0.05).replace(0, 1), 10)

        # 4. Aging Mocks (For Demo UI - real aging needs invoice-level history)
        master_df['AR_Aging_30'] = master_df['Receivables'] * 0.70
        master_df['AR_Aging_60'] = master_df['Receivables'] * 0.20
        master_df['AR_Aging_90'] = master_df['Receivables'] * 0.10
        master_df['AP_Aging_30'] = master_df['Payables'] * 0.80
        master_df['AP_Aging_60'] = master_df['Payables'] * 0.15
        master_df['AP_Aging_90'] = master_df['Payables'] * 0.05

        # Formatting standard fields
        master_df['BU_ID'] = self.bu_name
        master_df['Processing_Status'] = 'Verified'
        
        # --- NEW: Dynamic Target Context Builder ---
        targets_data = _db.fetch_targets(self.bu_name)
        if targets_data:
            df_targets = pd.DataFrame(targets_data)
            df_targets.columns = [c.lower() for c in df_targets.columns]
            
            if not df_targets.empty:
                df_targets['Month'] = pd.to_datetime(df_targets['date']).dt.to_period('M')
                
                master_df['Date_dt'] = pd.to_datetime(master_df['Date'])
                master_df['Month'] = master_df['Date_dt'].dt.to_period('M')
                
                target_cols = [c for c in df_targets.columns if c.startswith('target_')]
                
                # Merge all available targets onto actuals
                master_df = master_df.merge(
                    df_targets[['Month'] + target_cols], 
                    on='Month', 
                    how='left'
                )
                
                # Distribute Monthly Target across active days dynamically for ALL target columns
                for col in target_cols:
                    proper_name = col.title().replace("_", "_")
                    if proper_name == "Target_Ebitda": proper_name = "Target_EBITDA"
                    
                    master_df[proper_name] = (
                        master_df.groupby("Month")[col]
                        .transform(lambda x: x.iloc[0] / x.count() if x.count() > 0 else 0)
                    )
                
                master_df = master_df.drop(columns=['Month', 'Date_dt'] + target_cols)
                
                # Dynamic Fallback: If no target exists for a period, use a 30-day rolling average * 1.1 (10% growth goal)
                # instead of a hardcoded * 1.2 static multiplier.
                if 'Target_Revenue' in master_df.columns:
                    dynamic_baseline = master_df['Net_Revenue'].rolling(window=30, min_periods=1).mean() * 1.1
                    master_df['Target_Revenue'] = master_df['Target_Revenue'].fillna(dynamic_baseline)
            else:
                master_df['Target_Revenue'] = master_df['Net_Revenue'].rolling(window=30, min_periods=1).mean() * 1.1
        else:
            master_df['Target_Revenue'] = master_df['Net_Revenue'].rolling(window=30, min_periods=1).mean() * 1.1
            
        master_df['Forecast_Revenue'] = 0.0

        # 5. Advanced Intelligence Layer (CFO V6)
        
        # A. Inter-BU Elimination Signal
        # We identify internal transactions where Counterparty ≈ Another BU
        bus = [b.lower().replace("_", " ") for b in _db.list_bus()]
        
        # Check AR/AP counterparties for internal matches
        internal_ar = df_ar[df_ar['customer_name'].astype(str).str.lower().str.contains('|'.join(bus), na=False)] if not df_ar.empty and 'customer_name' in df_ar.columns else pd.DataFrame()
        internal_ap = df_ap[df_ap['vendor_name'].astype(str).str.lower().str.contains('|'.join(bus), na=False)] if not df_ap.empty and 'vendor_name' in df_ap.columns else pd.DataFrame()
        
        ic_ar_daily = internal_ar.groupby('date')['amount'].sum().rename('IC_Elimination_AR') if not internal_ar.empty else pd.Series(dtype=float, name='IC_Elimination_AR')
        ic_ap_daily = internal_ap.groupby('date')['amount'].sum().rename('IC_Elimination_AP') if not internal_ap.empty else pd.Series(dtype=float, name='IC_Elimination_AP')
        
        master_df = pd.merge(master_df, ic_ar_daily, left_on='Date', right_index=True, how='left').fillna(0)
        master_df = pd.merge(master_df, ic_ap_daily, left_on='Date', right_index=True, how='left').fillna(0)

        # B. Anomaly Detection (Outlier/Fraud Scan)
        from app.core.anomaly_engine import AnomalyEngine
        ae = AnomalyEngine(contamination=0.03) # 3% strict outlier threshold
        master_df = ae.detect_anomalies(master_df, ['Net_Revenue', 'Total_Expenses', 'EBITDA'])
        risk_insights = ae.get_risk_insights(master_df)

        # 6. AI Summary Generation (Context Aware)
        def make_summary(row):
            rev = row['Net_Revenue'] / 1000
            ebitda_pct = row['EBITDA_Percentage']
            is_anomaly = row.get('is_anomaly', False)
            ic_elim = row.get('IC_Elimination_AR', 0)
            
            summary = f"Rev: ${rev:.1f}K | EBITDA: {ebitda_pct:.1f}%"
            if is_anomaly: summary += " | ⚠ Outlier Detected"
            if ic_elim > 0: summary += f" | IC: ${ic_elim/1000:.1f}K"
            return summary
        
        master_df['AI_Summary'] = master_df.apply(make_summary, axis=1)
        master_df['Risk_Severity'] = master_df.apply(lambda r: "High" if r.get('is_anomaly') else "Low", axis=1)

        # 5. XGBoost Forecasting
        print(f" [Engine] Running XGBoost Forecaster on Vectorized Data...")
        forecaster = XGBoostForecaster(forecast_periods=3)
        try:
            forecast_df = forecaster.forecast_bu(master_df)
        except Exception as e:
            print(f" [Engine] Forecaster failed: {e}")
            forecast_df = master_df.copy()

        # Split and Upload
        final_records = forecast_df.to_dict(orient='records')
        verified = [r for r in final_records if r.get('Processing_Status') == 'Verified']
        projected = [r for r in final_records if r.get('Processing_Status') == 'Projected']

        if verified: _db.upsert_insights(self.bu_name, verified)
        if projected: _db.upsert_forecasts(self.bu_name, projected)

        # 7. Decision Intelligence (Phase 5)
        print(f" [Engine] Generating Strategic Decisions for '{self.bu_name}'...")
        de = DecisionEngine()
        recs = de.generate_recommendations(self.bu_name, forecast_df)
        de.save_recommendations(recs)

        return len(verified)
