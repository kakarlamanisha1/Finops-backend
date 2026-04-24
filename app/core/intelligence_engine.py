import datetime
import pandas as pd
from app.database.db_manager import DatabaseManager
from app.core.forecasting_engine import XGBoostForecaster

_db = DatabaseManager()   # single shared instance

class IntelligenceEngine:
    def __init__(self, bu_name: str):
        self.bu_name = bu_name

    def process_insights(self, df: pd.DataFrame):
        """Advanced 'CFO-Level' Intelligence Engine (Zamil V3) with XGBoost."""
        master_records = {} 

        print(f" [Engine] Calculating Precision Metrics for '{self.bu_name}' (V3)...")

        # Fetch Historical Meta + Sort DF by Date for Sequential Growth
        historical_data = self._fetch_historical_data()
        hist_df = pd.DataFrame(historical_data)
        
        # Combine historical with current batch for better training
        full_df = pd.concat([hist_df, df], ignore_index=True) if not hist_df.empty else df
        full_df = full_df.drop_duplicates(subset=['Date', 'BU_ID'], keep='last')

        # --- UNIFIED SANITIZER (V4.0) ---
        # 1. Date Sanitization (Fixes '<' not supported between str and datetime)
        date_cols = ['Date']
        for col in date_cols:
            if col in full_df.columns:
                # Convert to datetime then extract date object for consistent comparison
                full_df.loc[:, col] = pd.to_datetime(full_df[col], errors='coerce').dt.date
        
        # 2. Numeric Sanitizer (V3.2)
        # Ensure all financial columns are numbers, not strings
        numeric_cols = [
            'Net_Revenue', 'Target_Revenue', 'Forecast_Revenue', 'COGS', 'OpEx', 
            'Travel_Exp', 'Fixed_Cost', 'Variable_Cost', 'Receivables', 'Payables', 
            'Inventory', 'Cash_Inflow', 'Cash_Outflow', 'OCR_Confidence'
        ]
        for col in numeric_cols:
            if col in full_df.columns:
                full_df.loc[:, col] = pd.to_numeric(full_df[col], errors='coerce').fillna(0.0)

        # 3. Meta Field Resiliency
        meta_cols = {'OCR_Confidence': 1.0, 'Manual_Adjustment': 0.0, 'Target_Revenue': 0.0}
        for col, val in meta_cols.items():
            if col in full_df.columns:
                full_df.loc[:, col] = full_df[col].fillna(val)
            else:
                full_df.loc[:, col] = val
        
        # Use XGBoost to project future revenue
        print(f" [Engine] Running XGBoost Forecaster...")
        forecaster = XGBoostForecaster(forecast_periods=3)
        df = forecaster.forecast_bu(full_df)
        
        df = df.sort_values(by='Date')

        # Local cache for session-based growth (within this batch)
        session_history = {r['BU_ID']: r for r in historical_data}

        for _, row in df.iterrows():
            date_key = row.get('Date', '2000-01-01')
            bu_id = row.get('BU_ID', 'N/A')
            key = (date_key, bu_id)

            if key not in master_records:
                status = row.get('Processing_Status')
                if pd.isna(status) or status is None:
                    status = 'Verified'
                
                master_records[key] = {
                    'Date': date_key,
                    'BU_ID': bu_id,
                    'BU_Name': row.get('BU_Name', self.bu_name),
                    'Processing_Status': status
                }
            
            rec = master_records[key]

            # --- Panel 1: Revenue vs Target (CFO-Grade Variance) ---
            net_rev = row.get('Net_Revenue', 0)
            target = row.get('Target_Revenue', 0)
            forecast = row.get('Forecast_Revenue', 1) 
            
            # For projections, use forecast as basis for summary/KPIs to avoid 0% metrics
            active_rev = forecast if rec.get('Processing_Status') == 'Projected' else net_rev
                
            rec['Net_Revenue'] = net_rev
            rec['Target_Revenue'] = target
            rec['Forecast_Revenue'] = forecast
            rec['Revenue_vs_Target_Percentage'] = (active_rev / target * 100) if target > 0 else 0

            # --- Panel 2: Profitability & EBITDA % ---
            cogs = float(row.get('COGS', 0) or 0)
            opex = float(row.get('OpEx', 0) or 0)
            travel_exp_raw = row.get('Travel_Exp', 0)
            travel_exp = float(travel_exp_raw) if (travel_exp_raw is not None and travel_exp_raw == travel_exp_raw) else 0.0

            # EBITDA = Revenue - COGS - OpEx (Travel is NOT part of EBITDA)
            ebitda = active_rev - (cogs + opex)
            rec['EBITDA'] = ebitda
            rec['EBITDA_Percentage'] = (ebitda / active_rev * 100) if active_rev > 0 else 0

            # Net Profit = EBITDA - Travel Expenses
            rec['Net_Profit'] = ebitda - travel_exp
            rec['Net_Profit_Percentage'] = (rec['Net_Profit'] / active_rev * 100) if active_rev > 0 else 0
            rec['Margin_Bridge'] = rec['Net_Profit']

            # --- Panel 4: Net Cash Flow ---
            inflow_raw  = row.get('Cash_Inflow', 0)
            outflow_raw = row.get('Cash_Outflow', 0)
            inflow  = float(inflow_raw)  if (inflow_raw  is not None and inflow_raw  == inflow_raw)  else 0.0
            outflow = float(outflow_raw) if (outflow_raw is not None and outflow_raw == outflow_raw) else 0.0

            # Predictive Fallback: derive cash flow from profitability if raw columns are absent
            calc_base = forecast if rec.get('Processing_Status') == 'Projected' else net_rev
            if inflow == 0 and outflow == 0 and calc_base > 0:
                inflow  = calc_base * 0.96          # 96% collection execution proxy
                outflow = cogs + opex + travel_exp  # already NaN-safe from above

            rec['Cash_Inflow']    = inflow
            rec['Cash_Outflow']   = outflow
            rec['Net_Cash_Flow']  = inflow - outflow
            rec['Liquidity_Status'] = 'Overperforming' if rec['Net_Cash_Flow'] > 0 else 'Stability Alert'

            # --- Working Capital Cycle (DSO, DPO, Inv Days) ---
            receivables = row.get('Receivables', 0)
            payables = row.get('Payables', 0)
            inventory = row.get('Inventory', 0)
            
            rec['Receivables'] = receivables
            rec['Payables'] = payables
            rec['Inventory'] = inventory
            rec['Working_Capital'] = receivables + inventory - payables
            
            # DSO (Days Sales Outstanding) — use active_rev for projections so DSO isn't 0
            dso_base = active_rev if active_rev > 0 else (net_rev if net_rev > 0 else 1)
            rec['DSO'] = (receivables / dso_base * 30)
            # DPO (Days Payables Outstanding)
            rec['DPO'] = (payables / (cogs if cogs > 0 else 1) * 30)
            # Inventory Days
            rec['Inventory_Days'] = (inventory / (cogs if cogs > 0 else 1) * 30)

            # --- Panel 5: Forecast Accuracy (V3.1 — Clamped + NaN Safe) ---
            if rec.get('Processing_Status') == 'Projected':
                # Placeholder — will be replaced by avg_model_acc after the loop
                rec['Forecast_Accuracy'] = 0.0
                rec['Variance_Amount'] = 0.0
                rec['Variance_Percentage'] = 0.0
            else:
                f_net = float(net_rev) if net_rev == net_rev else 0.0
                f_fc  = float(forecast) if forecast == forecast else 0.0
                abs_err = abs(f_net - f_fc)
                raw_acc = 100 - (abs_err / f_fc * 100) if f_fc > 0 else 100.0
                # Clamp between 0 and 100, protect against NaN
                rec['Forecast_Accuracy'] = max(0.0, min(100.0, raw_acc)) if raw_acc == raw_acc else 100.0
                rec['Variance_Amount'] = f_net - f_fc
                rec['Variance_Percentage'] = (rec['Variance_Amount'] / f_fc * 100) if f_fc > 0 else 0.0

            # --- Panel 6: Statistical Anomaly Detection (Z-Score) ---
            rec['COGS'] = cogs
            rec['OpEx'] = opex
            rec['Fixed_Cost'] = row.get('Fixed_Cost', 0)
            rec['Variable_Cost'] = row.get('Variable_Cost', 0)
            rec['Travel_Exp'] = travel_exp
            
            # Use Statistics from History to detect Outliers
            bu_hist = hist_df[hist_df['BU_ID'] == bu_id].copy() if not hist_df.empty else pd.DataFrame()
            
            # 1. Travel Spend (Z-Score > 2.5 is a 99% Outlier)
            if not bu_hist.empty and len(bu_hist) > 3:
                travel_mean = bu_hist['Travel_Exp'].mean()
                travel_std  = bu_hist['Travel_Exp'].std()
                if travel_std > 0:
                    z_travel = (travel_exp - travel_mean) / travel_std
                    rec['Anomaly_Travel_Flag'] = 1 if z_travel > 2.5 else 0
                    rec['Travel_Z_Score'] = round(z_travel, 2)
                else:
                    rec['Anomaly_Travel_Flag'] = 0
            else:
                # Fallback to 40% rule if no history exists
                avg_travel = self._get_session_avg_travel(session_history, bu_id)
                rec['Anomaly_Travel_Flag'] = 1 if travel_exp > (avg_travel * 1.4) and avg_travel > 0 else 0

            # 2. Revenue / Target Gap (Historical Deviation)
            rec['Anomaly_Target_Gap_Flag'] = 1 if active_rev < (target * 0.92) else 0

            # 3. EBITDA Sanity Check (Z-Score on Margin)
            if not bu_hist.empty and len(bu_hist) > 3:
                eb_mean = bu_hist['EBITDA_Percentage'].mean()
                eb_std  = bu_hist['EBITDA_Percentage'].std()
                if eb_std > 0:
                    z_eb = (rec['EBITDA_Percentage'] - eb_mean) / eb_std
                    # Flag if margin is way higher or lower than usual
                    rec['Anomaly_EBITDA_High_Flag'] = 1 if abs(z_eb) > 2.5 else 0
                else:
                    rec['Anomaly_EBITDA_High_Flag'] = 0
            else:
                rec['Anomaly_EBITDA_High_Flag'] = 1 if rec['EBITDA_Percentage'] > 45 else 0
            
            # 4. Structural Outlier (Cost-to-Rev imbalance)
            rec['Anomaly_Structural_Flag'] = 1 if (opex + cogs) > (active_rev * 1.15) and active_rev > 0 else 0 



            # --- Panel 7: Growth & Risks (Sequential) ---
            prev_rec = session_history.get(bu_id, {})
            prev_rev = prev_rec.get('Net_Revenue', 0)
            # For projections, compare forecast vs prior period forecast/actual
            curr_for_growth = active_rev if rec.get('Processing_Status') == 'Projected' else net_rev
            prev_for_growth = prev_rec.get('Forecast_Revenue', prev_rev) if prev_rec.get('Processing_Status') == 'Projected' else prev_rev
            if prev_for_growth > 0:
                rec['Revenue_Growth_Percentage'] = ((curr_for_growth - prev_for_growth) / prev_for_growth) * 100
            else:
                rec['Revenue_Growth_Percentage'] = 0.0

            # Update Session History for the next row
            session_history[bu_id] = rec

            # --- Panel 10: AI Data Confidence ---
            ocr_conf = row.get('OCR_Confidence', 1.0)
            integrity = 1.0 if (net_rev > 0 and cogs > 0) else 0.5
            rec['OCR_Confidence'] = float(ocr_conf)   # stored so formatter can read per-source scores
            rec['Data_Confidence_Score'] = ((ocr_conf + integrity + 1.0) / 3) * 100

            # --- V3+: AI Intelligence Summary (New) ---
            rec['AI_Summary'] = self._generate_ai_summary(rec)

        # Sync insights to respective tables (Verified vs Projected)
        final_list = list(master_records.values())
        
        verified_records = [r for r in final_list if r.get('Processing_Status') == 'Verified']
        projected_records = [r for r in final_list if r.get('Processing_Status') == 'Projected']

        if verified_records:
            print(f" [Engine] Storing {len(verified_records)} historical records into '{self.bu_name.lower().replace(' ', '_')}_insights'.")
            _db.upsert_insights(self.bu_name, verified_records)
            
        if projected_records:
            print(f" [Engine] Storing {len(projected_records)} future projections into '{self.bu_name.lower().replace(' ', '_')}_forecasts'.")
            _db.upsert_forecasts(self.bu_name, projected_records)

    def _generate_ai_summary(self, r):
        """
        Diagnostic AI Summary (Bridge Logic):
        Links Revenue → EBITDA → Cash Flow to explain the 'Why' behind the numbers.
        """
        status    = r.get('Processing_Status', 'Verified')
        is_proj   = status == 'Projected'
        rev_pct   = r.get('Revenue_vs_Target_Percentage', 0)
        ebitda_pct = r.get('EBITDA_Percentage', 0)
        ebitda_abs = r.get('EBITDA', 0)
        net_rev   = r.get('Net_Revenue', 0) or r.get('Forecast_Revenue', 0)
        target    = r.get('Target_Revenue', 0)
        cash_flow = r.get('Net_Cash_Flow', 0)
        wc        = r.get('Working_Capital', 0)
        recv      = r.get('Receivables', 0)
        payb      = r.get('Payables', 0)
        dso       = r.get('DSO', 0)
        variance  = net_rev - target

        def fmt(v):
            s = "-" if v < 0 else "+"
            a = abs(v)
            if a >= 1_000_000: return f"{s}${a/1_000_000:.2f}M"
            return f"{s}${a/1_000:.0f}K"

        parts = []

        # 1. Revenue & Strategy Bridge
        prefix = "Projection:" if is_proj else "Actuals:"
        if rev_pct >= 100:
            parts.append(
                f"{prefix} Revenue is tracking {rev_pct - 100:.1f}% above target "
                f"({fmt(variance)} favorable variance)."
            )
        else:
            parts.append(
                f"{prefix} Revenue is {100 - rev_pct:.1f}% below target "
                f"({fmt(variance)} gap vs {fmt(target)[1:]} budget)."
            )

        # 2. Profitability Bridge (Linking Revenue to Cost Control)
        if ebitda_pct >= 20:
            note = "Margins are healthy, reflecting strong OpEx discipline"
        else:
            note = "Margin compression identified — overhead review recommended"
        
        parts.append(
            f"EBITDA is {ebitda_pct:.1f}% (${abs(ebitda_abs)/1_000:.0f}K) — {note}."
        )

        # 3. Liquidity Bridge (Linking Profit to Cash)
        # Explain why cash != profit
        cash_diff = cash_flow - ebitda_abs
        if abs(cash_diff) > (ebitda_abs * 0.1): # 10% variance threshold
            reason = "strong collections" if cash_diff > 0 else f"high Receivables (DSO: {dso:.0f} days)"
            parts.append(
                f"Net Cash Flow is {fmt(cash_flow)} — the gap vs EBITDA is driven by {reason}."
            )
        else:
            parts.append(f"Net Cash Flow of {fmt(cash_flow)} is closely aligned with operational profit.")

        # 4. Critical Alerts
        if r.get('Anomaly_Travel_Flag'):
            parts.append(f"⚠ Alert: Travel spend is significantly above historical benchmarks.")

        if wc < 0:
            parts.append(f"⚠ Warning: Negative Working Capital (${wc/1_000:.0f}K) suggests a looming liquidity crunch.")

        return " ".join(parts)

    def _fetch_historical_data(self):
        """Retrieves past insights to fuel Growth and Anomaly calculations."""
        try:
            return _db.fetch_insights(self.bu_name)
        except:
            return []

    def _get_session_avg_travel(self, history, bu_id):
        # Simplest: check most recent or compute rolling (using full history for better results)
        if bu_id in history: return history[bu_id].get('Travel_Exp', 0)
        return 0

    def _get_prev_revenue(self, data, bu_id, current_date):
        # Simplest lookback: Most recent record before current_date
        past_rows = [r for r in data if r['BU_ID'] == bu_id and r['Date'] < current_date]
        if not past_rows: return 0
        return past_rows[0].get('Net_Revenue', 0)
