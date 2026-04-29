from .context_builder import FinancialContextBuilder
from .cash_engine import CashEngine
from .ar_engine import AREngine
from .ap_engine import APEngine
from .kpi_engine import KPIEngine
from .trust_engine import TrustEngine
from .decision_engine import DecisionEngine
from .forecast_engine import ForecastEngine

class MasterIntelligence:
    def __init__(self):
        self.builder = FinancialContextBuilder()
        self.cash = CashEngine()
        self.ar = AREngine()
        self.ap = APEngine()
        self.kpi = KPIEngine()
        self.trust = TrustEngine()
        self.decision = DecisionEngine()
        self.forecast = ForecastEngine()

    def run_analysis(self, bu_id: str):
        # 1. Build Context
        context = self.builder.build_context(bu_id)
        summary = context["summary"]

        # 2. Run Domain Engines
        cash_results = self.cash.compute(summary)
        ar_results = self.ar.compute(context["ar"])
        ap_results = self.ap.compute(context["ap"])
        kpi_results = self.kpi.compute(summary)
        
        # 3. Run Trust & QA
        trust_score = self.trust.compute_score(context)
        qa_issues = self.trust.run_qa_rules(summary)

        # 4. Forecast
        projections = self.forecast.compute(context["gl"])

        # 5. Generate Decisions
        actions = self.decision.generate(summary, kpi_results, cash_results, trust_score)

        return {
            "bu_id": bu_id,
            "summary": summary,
            "kpis": kpi_results,
            "cash": cash_results,
            "ar": ar_results,
            "ap": ap_results,
            "trust": {
                "score": trust_score,
                "issues": qa_issues
            },
            "forecast": projections,
            "actions": actions
        }
