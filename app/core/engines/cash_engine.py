class CashEngine:
    """
    Computes liquidity and cash risk metrics.
    """
    def compute(self, summary: dict):
        net_flow = summary["cash_in"] - summary["cash_out"]
        
        results = {
            "net_cash_flow": round(net_flow, 2),
            "cash_balance": round(net_flow, 2), # Simplified, usually would start from opening balance
            "expected_inflow": summary["receivables"],
            "expected_outflow": summary["payables"],
            "risk_level": self._evaluate_risk(net_flow)
        }
        return results

    def _evaluate_risk(self, cash_balance):
        if cash_balance < 0:
            return "HIGH"
        elif cash_balance < 100000:
            return "MEDIUM"
        return "LOW"
