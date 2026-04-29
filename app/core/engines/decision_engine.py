class DecisionEngine:
    """
    Generates actionable CFO recommendations based on engine outputs.
    """
    def generate(self, context_summary: dict, kpi: dict, cash: dict, trust_score: float):
        actions = []

        # 1. Collection Actions
        if kpi["dso"] > 45:
            actions.append({
                "category": "Liquidity",
                "priority": "High",
                "action": "Initiate follow-up on overdue AR customers to reduce DSO."
            })

        # 2. Cash Management
        if cash["cash_balance"] < 0:
            actions.append({
                "category": "Treasury",
                "priority": "Critical",
                "action": "Negative cash flow detected. Review OpEx and delay non-essential payments."
            })
        elif cash["risk_level"] == "MEDIUM":
            actions.append({
                "category": "Treasury",
                "priority": "Medium",
                "action": "Maintain cash reserves; monitor upcoming large payables."
            })

        # 3. Data Integrity
        if trust_score < 80:
            actions.append({
                "category": "Data Trust",
                "priority": "High",
                "action": "Review data quality and completeness before making strategic decisions."
            })

        # 4. Working Capital
        if kpi["working_capital"] < 0:
             actions.append({
                "category": "Working Capital",
                "priority": "Medium",
                "action": "Working capital is negative. Review short-term liability structure."
            })

        return actions
