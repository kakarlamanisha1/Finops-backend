import pandas as pd

class TrustEngine:
    """
    Computes Data Confidence Score and runs QA rules.
    """
    def compute_score(self, context: dict):
        # 1. Completeness: Check for nulls in key dataframes
        completeness_scores = []
        for key in ['gl', 'ar', 'ap', 'cash']:
            df = context[key]
            if not df.empty:
                score = df.notnull().mean().mean()
                completeness_scores.append(score)
            else:
                completeness_scores.append(0.5) # Neutral if empty but expected

        avg_completeness = sum(completeness_scores) / len(completeness_scores)
        
        # 2. Validation & Reconciliation (Mocked for now as per user plan)
        validation = 0.95
        reconciliation = 0.88

        score = (
            avg_completeness * 0.4 +
            validation * 0.3 +
            reconciliation * 0.3
        )

        return round(score * 100, 2)

    def run_qa_rules(self, summary: dict):
        issues = []

        # Rule 1: Revenue vs Receivables sanity check
        if summary["receivables"] > summary["revenue"] * 2:
            issues.append("Receivables are significantly higher than monthly revenue (Potential collection risk)")

        # Rule 2: Cash Inflow check
        if summary["cash_in"] == 0 and summary["revenue"] > 0:
            issues.append("No cash inflow recorded despite having revenue (Potential data gap)")

        # Rule 3: Payable vs Expense sanity
        if summary["payables"] > summary["expenses"] * 3:
            issues.append("Payables balance looks unusually high relative to expenses")

        return issues
