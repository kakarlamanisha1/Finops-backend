import pandas as pd
import numpy as np

class ForecastEngine:
    """
    Simplified Revenue and Cash Flow forecasting.
    """
    def compute(self, gl_df: pd.DataFrame, periods: int = 3):
        if gl_df.empty:
            return []

        # Aggregate monthly revenue for trend analysis
        gl_df['month'] = pd.to_datetime(gl_df['date']).dt.to_period('M')
        monthly_rev = gl_df[gl_df['account_code'].str.contains('REV', case=False, na=False)].groupby('month')['amount'].sum()
        
        if len(monthly_rev) < 2:
            return [float(monthly_rev.iloc[-1]) if not monthly_rev.empty else 0.0] * periods

        # Simple trend calculation (percentage change)
        trend = monthly_rev.pct_change().rolling(window=3, min_periods=1).mean().iloc[-1]
        if pd.isna(trend) or trend > 0.5: trend = 0.02 # Clamp

        last_val = float(monthly_rev.iloc[-1])
        forecast = []
        
        for i in range(periods):
            last_val = last_val * (1 + trend)
            forecast.append(round(last_val, 2))
            
        return forecast
