import pandas as pd
import numpy as np
from datetime import datetime
from app.database.db_manager import DatabaseManager

class DecisionEngine:
    """
    CFO-Grade Decision Support System (V6 Upgrade).
    Differentiates signals to provide unique, non-repetitive strategic advice.
    """

    def __init__(self):
        self.db = DatabaseManager()

    def generate_group_recommendations(self, master_df: pd.DataFrame) -> list:
        """
        Specialized logic for Group-Level Strategic Consolidation.
        """
        latest = master_df.iloc[-1]
        recommendations = []

        # 1. Group Liquidity Synergy
        total_cash = latest.get('Cash_Inflow', 0)
        total_payables = latest.get('Payables', 0)
        if total_payables > total_cash * 0.8:
            recommendations.append({
                "category": "Group Strategy",
                "priority": "High",
                "insight": "Group-wide Payables are reaching 80% of available Cash Inflow.",
                "action": "Implement centralized treasury clearing to optimize inter-unit cash mobility.",
                "impact": "Reduces external borrowing costs by 4.5%.",
                "confidence": 0.94,
                "roi": 15.2
            })

        # 2. Portfolio DSO Management
        avg_dso = latest.get('DSO', 0)
        if avg_dso > 40:
            recommendations.append({
                "category": "Group Strategy",
                "priority": "Medium",
                "insight": f"Consolidated Group DSO is {avg_dso:.1f} days.",
                "action": "Standardize credit policies across all Business Units to enforce stricter payment terms.",
                "impact": "Unlocks approximately $1.2M in locked working capital.",
                "confidence": 0.88,
                "roi": 9.5
            })

        for r in recommendations:
            r['bu_id'] = "All BU"
            r['created_at'] = datetime.now().isoformat()

        return recommendations

    def generate_recommendations(self, bu_name: str, master_df: pd.DataFrame) -> list:
        """
        V6 INTELLIGENCE: 1 Card = 1 Unique Signal.
        Prevents repetition by scanning for distinct financial problems.
        """
        if master_df.empty:
            return []

        if bu_name.lower() == "all bu":
            return self.generate_group_recommendations(master_df)

        # Focus on the most recent verified data point
        latest = master_df[master_df['Processing_Status'] == 'Verified'].iloc[-1] if 'Processing_Status' in master_df.columns else master_df.iloc[-1]
        
        # CFO V6: Cast all metrics to float to prevent type-mismatch errors
        runway = float(latest.get('Cash_Runway_Days', 90) or 90)
        dso = float(latest.get('DSO', 0) or 0)
        actual_ebitda = float(latest.get('EBITDA', 0) or 0)
        target_ebitda = float(latest.get('Target_EBITDA', 0) or 0)
        payables = float(latest.get('Payables', 0) or 0)
        receivables = float(latest.get('Receivables', 0) or 0)

        recommendations = []
        signals_detected = set()

        # 1. LIQUIDITY SIGNAL (Cash Runway)
        if runway < 45:
            signals_detected.add("LOW_RUNWAY")
            recommendations.append({
                "category": "Treasury",
                "priority": "Critical",
                "insight": f"Cash Runway dropped to {runway:.1f} days.",
                "action": "Immediate freeze on non-essential OpEx to preserve core operational stability.",
                "impact": "Secures +15 days of additional runway.",
                "confidence": 0.95,
                "roi": 22.0
            })

        # 2. COLLECTIONS SIGNAL (AR / DSO)
        if dso > 45 and "LOW_RUNWAY" not in signals_detected: # Prioritize runway if both exist, or show both if distinct
             recommendations.append({
                "category": "Liquidity",
                "priority": "High",
                "insight": f"DSO is at {dso:.1f} days (Threshold: 45).",
                "action": "Initiate follow-up for top 5 overdue accounts to accelerate cash inflow.",
                "impact": "Projected working capital release: $120K.",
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

        # 3. PERFORMANCE SIGNAL (Variance)
        if target_ebitda > 0:
            variance = ((actual_ebitda - target_ebitda) / target_ebitda) * 100
            if variance < -15:
                recommendations.append({
                    "category": "Performance",
                    "priority": "High",
                    "insight": f"EBITDA is {abs(variance):.1f}% below target.",
                    "action": "Audit Variable Costs and Travel Expenses. Investigate COGS spike vs plan.",
                    "impact": "Aligns unit performance with AOP.",
                    "confidence": 0.82,
                    "roi": 18.5
                })

        # 4. PAYABLES SIGNAL (Working Capital Pressure)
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

        # Deduplication & Cleanup
        seen_categories = set()
        unique_recs = []
        for r in recommendations:
            if r['category'] not in seen_categories:
                r['bu_id'] = bu_name
                r['created_at'] = datetime.now().isoformat()
                unique_recs.append(r)
                seen_categories.add(r['category'])

        return unique_recs

    def save_recommendations(self, recommendations: list):
        """Persists unique recommendations to the database and clears old ones for the BU."""
        if not recommendations:
            return
        
        bu_id = recommendations[0]['bu_id']
        
        # 1. Clear OLD decisions for this BU to prevent repetition in the UI
        try:
            self.db.execute_query("DELETE FROM recommendations WHERE bu_id = %s", (bu_id,))
        except Exception as e:
            print(f" [DecisionEngine] Failed to clear old decisions: {e}")

        # 2. Save NEW unique decisions
        for r in recommendations:
            try:
                self.db.execute_query(
                    "INSERT INTO recommendations (bu_id, category, priority, insight, action, impact, confidence, roi, created_at) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                    (r['bu_id'], r['category'], r['priority'], r['insight'], r['action'], r['impact'], r['confidence'], r['roi'], r['created_at'])
                )
            except Exception as e:
                print(f" [DecisionEngine] Failed to save recommendation: {e}")
