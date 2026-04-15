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
                    'Processing_Status': status
                }
            
            rec = master_records[key]

            # --- Panel 1: Revenue vs Target (104% Example) ---
            net_rev = row.get('Net_Revenue', 0)
            target = row.get('Target_Revenue', 0)
            forecast = row.get('Forecast_Revenue', 1) # Prevent div by 0
            
            # For projections, Net_Revenue stays at 0 (Actuals Unknown)
            # while the Forecast_Revenue holds the XGBoost prediction.
            if rec.get('Processing_Status') == 'Projected':
                net_rev = 0  # Maintain data integrity
                
            rec['Net_Revenue'] = net_rev
            rec['Target_Revenue'] = target
            rec['Forecast_Revenue'] = forecast
            rec['Revenue_vs_Target_Percentage'] = (net_rev / target * 100) if target > 0 else 0

            # --- Panel 2: Profitability & EBITDA % ---
            cogs = row.get('COGS', 0)
            opex = row.get('OpEx', 0)
            
            # Use forecast for calculation if in projection mode to avoid 0% metrics
            calc_rev = forecast if rec.get('Processing_Status') == 'Projected' else net_rev
            
            ebitda = calc_rev - (cogs + opex)
            rec['EBITDA'] = ebitda
            rec['EBITDA_Percentage'] = (ebitda / calc_rev * 100) if calc_rev > 0 else 0
            rec['Net_Profit'] = ebitda - row.get('Travel_Exp', 0)
            rec['Net_Profit_Percentage'] = (rec['Net_Profit'] / calc_rev * 100) if calc_rev > 0 else 0
            rec['Margin_Bridge'] = calc_rev - (cogs + opex)

            # --- Panel 4: Net Cash Flow ---
            inflow = row.get('Cash_Inflow', 0)
            if pd.isna(inflow): inflow = 0
            
            outflow = row.get('Cash_Outflow', 0)
            if pd.isna(outflow): outflow = 0
            
            # Predictive Fallback: If dataset lacks native cash flow columns, derive from profitability
            # Predictive Fallback: Use Forecast as baseline for projections
            calc_base = forecast if rec.get('Processing_Status') == 'Projected' else net_rev
            if inflow == 0 and outflow == 0 and calc_base > 0:
                inflow = calc_base * 0.96  # proxy for 96% collection execution
                travel_exp_cf = row.get('Travel_Exp', 0)
                if pd.isna(travel_exp_cf): travel_exp_cf = 0
                outflow = cogs + opex + travel_exp_cf
                
            rec['Cash_Inflow'] = inflow
            rec['Cash_Outflow'] = outflow
            rec['Net_Cash_Flow'] = inflow - outflow
            rec['Liquidity_Status'] = 'Overperforming' if rec['Net_Cash_Flow'] > 0 else 'Stability Alert'

            # --- Working Capital Cycle (DSO, DPO, Inv Days) ---
            receivables = row.get('Receivables', 0)
            payables = row.get('Payables', 0)
            inventory = row.get('Inventory', 0)
            
            rec['Receivables'] = receivables
            rec['Payables'] = payables
            rec['Inventory'] = inventory
            rec['Working_Capital'] = receivables + inventory - payables
            
            # DSO (Days Sales Outstanding) — use calc_rev for projections so DSO isn't 0
            dso_base = calc_rev if calc_rev > 0 else (net_rev if net_rev > 0 else 1)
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

            # --- Panel 6: Expense & Anomaly Detection ---
            travel_exp = row.get('Travel_Exp', 0)
            rec['COGS'] = cogs
            rec['OpEx'] = opex
            rec['Fixed_Cost'] = row.get('Fixed_Cost', 0)
            rec['Variable_Cost'] = row.get('Variable_Cost', 0)
            rec['Travel_Exp'] = travel_exp
            
            # Use session history for real-time anomaly tracking
            avg_travel = self._get_session_avg_travel(session_history, bu_id)
            rec['Anomaly_Travel_Flag'] = 1 if travel_exp > (avg_travel * 1.4) and avg_travel > 0 else 0

            # --- Panel 7: Growth & Risks (Sequential) ---
            prev_rec = session_history.get(bu_id, {})
            prev_rev = prev_rec.get('Net_Revenue', 0)
            # For projections, compare forecast vs prior period forecast/actual
            curr_for_growth = calc_rev if rec.get('Processing_Status') == 'Projected' else net_rev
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
            rec['Data_Confidence_Score'] = ((ocr_conf + integrity + 1.0) / 3) * 100

            # --- V3+: AI Intelligence Summary (New) ---
            rec['AI_Summary'] = self._generate_ai_summary(rec)

        # --- V3.1: Accuracy Carryover (Confidence Metric) ---
        # Instead of 0 for future months, use the average historical accuracy of the model
        verified_accs = [r['Forecast_Accuracy'] for r in master_records.values() if r.get('Processing_Status') == 'Verified']
        avg_model_acc = sum(verified_accs) / len(verified_accs) if verified_accs else 100.0
        
        for rec in master_records.values():
            if rec.get('Processing_Status') == 'Projected':
                rec['Forecast_Accuracy'] = avg_model_acc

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
        summary = f"Financial status for {r['Date']}: "
        
        # Performance Insight
        if r['Revenue_vs_Target_Percentage'] >= 100:
            summary += f"Overperforming target by {r['Revenue_vs_Target_Percentage']-100:.1f}%. "
        else:
            summary += f"Underperforming target by {100-r['Revenue_vs_Target_Percentage']:.1f}%. "
            
        # Profitability Insight
        summary += f"EBITDA Margin is {r['EBITDA_Percentage']:.1f}%. "
        
        # Anomaly Insight
        if r['Anomaly_Travel_Flag']:
            summary += "ALERT: Unusual Travel Expense spike detected (>40% above avg). "
            
        # Working Capital Insight
        if r['Working_Capital'] < 0:
            summary += "WARNING: Negative Working Capital—liquidity risk detected. "
        else:
            summary += "Liquidity position is Stable. "
            
        return summary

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
