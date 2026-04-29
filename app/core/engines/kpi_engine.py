class KPIEngine:
    """
    Computes standardized financial KPIs like DSO, DPO, and Working Capital.
    """
    def compute(self, summary: dict):
        revenue = summary["revenue"]
        receivables = summary["receivables"]
        payables = summary["payables"]
        expenses = summary["expenses"]

        # DSO (Days Sales Outstanding) = (Receivables / Revenue) * 30
        dso = (receivables / revenue) * 30 if revenue > 0 else 0
        
        # DPO (Days Payables Outstanding) = (Payables / Expenses) * 30
        dpo = (payables / expenses) * 30 if expenses > 0 else 0

        return {
            "dso": round(dso, 2),
            "dpo": round(dpo, 2),
            "working_capital": round(receivables - payables, 2),
            "net_margin": round((revenue - expenses) / revenue, 4) if revenue > 0 else 0
        }
