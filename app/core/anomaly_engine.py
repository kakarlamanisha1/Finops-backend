import pandas as pd
import numpy as np
from sklearn.ensemble import IsolationForest
from typing import List, Dict

class AnomalyEngine:
    """
    Enterprise-Grade Anomaly Detection Engine.
    Detects financial outliers, leakage, and suspicious transaction spikes.
    """
    
    def __init__(self, contamination: float = 0.05):
        self.contamination = contamination
        self.model = IsolationForest(contamination=contamination, random_state=42)

    def detect_anomalies(self, df: pd.DataFrame, metrics: List[str]) -> pd.DataFrame:
        """
        Runs Isolation Forest on selected financial metrics to identify outliers.
        """
        if df.empty or len(df) < 5:
            df['is_anomaly'] = False
            df['anomaly_score'] = 0.0
            return df

        # Prepare features for numeric stability
        X = df[metrics].fillna(0).copy()
        
        # Fit and predict
        # -1 for outliers, 1 for inliers
        preds = self.model.fit_predict(X)
        scores = self.model.decision_function(X)
        
        df['is_anomaly'] = (preds == -1)
        df['anomaly_score'] = np.abs(scores) # Higher is more anomalous
        
        return df

    def get_risk_insights(self, df: pd.DataFrame) -> List[Dict]:
        """
        Generates actionable risk insights from detected anomalies.
        """
        anomalies = df[df['is_anomaly'] == True].sort_values('anomaly_score', ascending=False)
        insights = []
        
        for _, row in anomalies.head(5).iterrows():
            metric_impacted = "Expenses" if row.get('OpEx', 0) > row.get('Net_Revenue', 0) else "Revenue"
            insights.append({
                "date": row['Date'].strftime('%Y-%m-%d') if hasattr(row['Date'], 'strftime') else str(row['Date']),
                "severity": "High" if row['anomaly_score'] > 0.1 else "Medium",
                "message": f"Unusual spike in {metric_impacted} detected ($ {row.get('amount', 0):,.0f})",
                "bu": row.get('Business_Unit', 'Unknown')
            })
            
        return insights
