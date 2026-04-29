import pandas as pd
import numpy as np
from datetime import datetime
from app.database.db_manager import DatabaseManager

class DecisionEngine:
    """
    CFO-Grade Decision Support System.
    Analyzes aggregated financial signals to generate actionable business recommendations.
    """

    def __init__(self):
        self.db = DatabaseManager()

    def generate_recommendations(self, bu_name: str, master_df: pd.DataFrame) -> list:
        """
        Analyzes the master data and returns a list of actionable insights/decisions.
        """
        if master_df.empty:
            return []

        # Focus on the most recent verified data point
        latest = master_df[master_df['Processing_Status'] == 'Verified'].iloc[-1] if 'Processing_Status' in master_df.columns else master_df.iloc[-1]
        
        recommendations = []
        
        # 1. AR Liquidity Logic (DSO)
        dso = latest.get('DSO', 0)
        if dso > 45:
            recommendations.append({
                "category": "Liquidity",
                "priority": "High",
                "insight": f"DSO is at {dso:.1f} days (Threshold: 45).",
                "action": "Initiate aggressive collection for top 5 overdue accounts to release working capital.",
                "impact": "Potential Cash Inflow increase of 15%.",
                "confidence": 0.88,
                "roi": 12.5
            })
        elif dso > 35:
            recommendations.append({
                "category": "Liquidity",
                "priority": "Medium",
                "insight": f"DSO creeping up to {dso:.1f} days.",
                "action": "Review credit terms for new customers and send 7-day payment reminders.",
                "impact": "Prevents bad debt accumulation.",
                "confidence": 0.75,
                "roi": 5.2
            })

        # 2. Cash Runway Logic
        runway = latest.get('Cash_Runway_Days', 90)
        if runway < 60:
            recommendations.append({
                "category": "Treasury",
                "priority": "Critical",
                "insight": f"Cash Runway dropped to {runway:.1f} days.",
                "action": "Immediate freeze on non-essential OpEx. Defer non-critical vendor payments by 15 days.",
                "impact": "Preserves core operational stability.",
                "confidence": 0.95,
                "roi": 22.0
            })

        # 3. Profitability Variance (vs Target)
        actual_ebitda = latest.get('EBITDA', 0)
        target_ebitda = latest.get('Target_EBITDA', 0)
        
        if target_ebitda > 0:
            variance = ((actual_ebitda - target_ebitda) / target_ebitda) * 100
            if variance < -15:
                recommendations.append({
                    "category": "Performance",
                    "priority": "High",
                    "insight": f"EBITDA is {abs(variance):.1f}% below target.",
                    "action": "Audit Variable Costs and Travel Expenses. Investigate COGS spike vs plan.",
                    "impact": "Aligns unit performance with Annual Operating Plan.",
                    "confidence": 0.82,
                    "roi": 18.5
                })

        # 4. Working Capital Efficiency
        payables = latest.get('Payables', 0)
        receivables = latest.get('Receivables', 0)
        if payables > receivables * 1.5:
             recommendations.append({
                "category": "Working Capital",
                "priority": "Medium",
                "insight": "Payables are 150% higher than Receivables.",
                "action": "Negotiate longer payment terms with strategic vendors to balance the cycle.",
                "impact": "Reduces dependency on short-term debt.",
                "confidence": 0.70,
                "roi": 8.0
            })

        # Add timestamp and BU context
        for r in recommendations:
            r['bu_id'] = bu_name
            r['created_at'] = datetime.now().isoformat()

        return recommendations

    def save_recommendations(self, recommendations: list):
        """Persists recommendations to the database."""
        if not recommendations:
            return
        
        for r in recommendations:
            try:
                self.db.execute_query(
                    "INSERT INTO recommendations (bu_id, category, priority, insight, action, impact, confidence, roi, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (r['bu_id'], r['category'], r['priority'], r['insight'], r['action'], r['impact'], r['confidence'], r['roi'], r['created_at'])
                )
            except Exception as e:
                print(f" [DecisionEngine] Failed to save recommendation: {e}")
