import pandas as pd
import numpy as np
import xgboost as xgb
from datetime import timedelta

class XGBoostForecaster:
    def __init__(self, forecast_periods=3):
        self.forecast_periods = forecast_periods
        self.model = xgb.XGBRegressor(
            n_estimators=100,
            learning_rate=0.05,
            max_depth=5,
            objective='reg:squarederror'
        )

    def _prepare_features(self, df):
        """Standardises date features and generates lags for supervised learning."""
        df = df.copy()
        df['Date'] = pd.to_datetime(df['Date'])
        df = df.sort_values('Date')
        
        # Date Features
        df['month'] = df['Date'].dt.month
        df['quarter'] = df['Date'].dt.quarter
        df['year'] = df['Date'].dt.year
        
        # Lag Features (Previous month revenue is a strong predictor)
        # For multiple BUs, grouping is essential
        df['target_lag_1'] = df.groupby('BU_ID')['Net_Revenue'].shift(1)
        
        # Handle drivers if available
        # COGS and OpEx are often correlated with Revenue
        df['cogs_lag_1'] = df.groupby('BU_ID')['COGS'].shift(1)
        
        return df.dropna(subset=['target_lag_1'])

    def forecast_bu(self, df_bu):
        """Trains on a single BU's history and projects future months."""
        if len(df_bu) < 2:
            # Not enough data to train, return original with basic growth
            print(f" [Forecaster] Insufficient data for BU '{df_bu['BU_Name'].iloc[0]}' (count={len(df_bu)}). Skipping ML.")
            return df_bu

        prepared_df = self._prepare_features(df_bu)
        
        if len(prepared_df) < 1:
            return df_bu

        # Define Features and Target
        features = ['month', 'quarter', 'target_lag_1', 'cogs_lag_1']
        X = prepared_df[features]
        y = prepared_df['Net_Revenue']

        # Train Model
        self.model.fit(X, y)

        # ─── Backfill: Apply model to historical data for accuracy tracking ───
        # This allows the dashboard to show AI Accuracy for past months
        df_bu['Forecast_Revenue'] = df_bu.apply(
            lambda row: float(self.model.predict(pd.DataFrame([{
                'month': pd.to_datetime(row['Date']).month,
                'quarter': pd.to_datetime(row['Date']).quarter,
                'target_lag_1': df_bu[df_bu['Date'] < row['Date']]['Net_Revenue'].iloc[-1] if not df_bu[df_bu['Date'] < row['Date']].empty else row['Net_Revenue'],
                'cogs_lag_1': df_bu[df_bu['Date'] < row['Date']]['COGS'].iloc[-1] if not df_bu[df_bu['Date'] < row['Date']].empty else row['COGS']
            }]))[0]) if len(df_bu[df_bu['Date'] < row['Date']]) > 0 else row['Forecast_Revenue'],
            axis=1
        )

        # ─── Inference: Projecting into the Future ───
        last_row = df_bu.sort_values('Date').iloc[-1].copy()
        projections = []
        
        current_date = pd.to_datetime(last_row['Date'])
        last_net_rev = last_row['Net_Revenue']
        last_cogs = last_row['COGS']

        for i in range(1, self.forecast_periods + 1):
            next_date = current_date + pd.DateOffset(months=1)
            
            # Create feature vector for next month
            X_next = pd.DataFrame([{
                'month': next_date.month,
                'quarter': next_date.quarter,
                'target_lag_1': last_net_rev,
                'cogs_lag_1': last_cogs
            }])
            
            pred_revenue = float(self.model.predict(X_next)[0])
            
            # Construct projection row
            proj_row = last_row.copy()
            proj_row['Date'] = next_date.strftime('%Y-%m-%d')
            proj_row['Net_Revenue'] = 0  # It's a forecast, not historical
            proj_row['Forecast_Revenue'] = pred_revenue
            proj_row['Processing_Status'] = 'Projected'
            proj_row['AI_Summary'] = f"AI Projection: Estimated revenue for {next_date.strftime('%B %Y')} is ${pred_revenue:,.2f}."
            
            # --- Forecast all other financial metrics based on revenue scaling ---
            # Using ratio of projected revenue vs the most recent actual revenue
            base_rev = last_row['Net_Revenue'] if last_row['Net_Revenue'] > 0 else 1
            scale_factor = pred_revenue / base_rev
            
            proj_row['COGS'] = last_row['COGS'] * scale_factor
            proj_row['OpEx'] = last_row['OpEx'] * scale_factor
            proj_row['Variable_Cost'] = last_row['Variable_Cost'] * scale_factor
            proj_row['Travel_Exp'] = last_row['Travel_Exp'] * scale_factor
            proj_row['Receivables'] = last_row['Receivables'] * scale_factor
            proj_row['Payables'] = last_row['Payables'] * scale_factor
            proj_row['Inventory'] = last_row['Inventory'] * scale_factor
            
            # Cash flows usually scale with operations
            proj_row['Cash_Inflow'] = last_row['Cash_Inflow'] * scale_factor
            proj_row['Cash_Outflow'] = last_row['Cash_Outflow'] * scale_factor
            
            # Fixed costs and Targets generally stay flat over short-term periods
            proj_row['Fixed_Cost'] = last_row['Fixed_Cost']
            proj_row['Target_Revenue'] = last_row['Target_Revenue']
            
            projections.append(proj_row)
            
            # Setup for next iteration
            current_date = next_date
            last_net_rev = pred_revenue
            last_cogs = proj_row['COGS']

        return pd.concat([df_bu, pd.DataFrame(projections)], ignore_index=True)
