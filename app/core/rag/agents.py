import json
from typing import List, Dict, Optional

class IntentAgent:
    def __init__(self, bedrock, model_id):
        self.bedrock = bedrock
        self.model_id = model_id

    def detect(self, query: str) -> str:
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
Classify the CFO's intent into ONE category:
- METRIC: Basic data lookups (Revenue, DSO, Cash Flow, AR, AP)
- FORECAST: Future-looking queries or trends
- DECISION: Strategic advice or recommendations
- RISK: Security, anomalies, or financial red flags
- CONVERSATIONAL: Greetings, help, or non-financial chat.

Query: {query}
Category: <|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        try:
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({"prompt": prompt, "max_gen_len": 10, "temperature": 0.0})
            )
            return json.loads(response.get('body').read())['generation'].strip().upper()
        except: return "METRIC"

class MetricEngine:
    """Deterministic Python logic for calculating KPIs from database rows."""
    @staticmethod
    def compute(data: List[Dict]) -> Dict:
        if not data: return {}
        
        # Polymorphic detection: Are we looking at Transactions or Insights?
        is_transaction = "amount" in data[0]
        
        if is_transaction:
            total_val = sum(float(r.get('amount', 0) or 0) for r in data)
            count = len(data)
            return {
                "total_value": round(total_val, 2),
                "count": count,
                "avg_value": round(total_val / count, 2) if count > 0 else 0,
                "type": "transactional"
            }

        # Insight Summary Math
        rev = sum(float(r.get('Net_Revenue', 0) or 0) for r in data)
        target = sum(float(r.get('Target_Revenue', 0) or 0) for r in data)
        ar = sum(float(r.get('Receivables', 0) or 0) for r in data)
        ap = sum(float(r.get('Payables', 0) or 0) for r in data)
        inflow = sum(float(r.get('Cash_Inflow', 0) or 0) for r in data)
        outflow = sum(float(r.get('Cash_Outflow', 0) or 0) for r in data)
        
        return {
            "revenue": round(rev, 2),
            "target": round(target, 2),
            "variance": round(rev - target, 2),
            "performance_pct": round((rev / target * 100), 1) if target > 0 else 0,
            "dso": round((ar / rev * 30), 1) if rev > 0 else 0,
            "cash_flow": round(inflow - outflow, 2),
            "ar": round(ar, 2),
            "ap": round(ap, 2),
            "type": "summary"
        }

class ReasoningEngine:
    """Hard-coded financial rules. NO LLM reasoning yet."""
    @staticmethod
    def analyze(metrics: Dict) -> List[str]:
        insights = []
        if not metrics: return ["No financial metrics available for this period."]
        
        if metrics.get("dso", 0) > 45: insights.append("DSO Alert: Receivables collection exceeds 45-day target.")
        if metrics.get("cash_flow", 0) < 0: insights.append("Liquidity Warning: Negative net cash flow detected.")
        if metrics.get("performance_pct", 100) < 90: insights.append("Revenue Gap: Performance is below 90% of target.")
        
        if not insights: insights.append("Financial position is stable based on current data.")
        return insights

class TrustEngine:
    """Numeric data quality evaluation."""
    @staticmethod
    def evaluate(data: List[Dict]) -> Dict:
        if not data: return {"score": 0, "status": "No Data"}
        
        key_fields = ["Net_Revenue", "Receivables", "Payables", "Date"]
        valid_cells = 0
        total_cells = len(data) * len(key_fields)
        
        for r in data:
            for f in key_fields:
                if r.get(f) is not None and str(r.get(f)) != '0.0':
                    valid_cells += 1
                    
        score = round((valid_cells / total_cells) * 100, 1) if total_cells > 0 else 0
        return {
            "score": score,
            "level": "HIGH" if score > 85 else "MEDIUM" if score > 60 else "LOW"
        }

class ResponseAgent:
    """Final narrator. Strictly grounded to the provided evidence payload."""
    def __init__(self, bedrock, model_id):
        self.bedrock = bedrock
        self.model_id = model_id

    def generate(self, query: str, metrics: Dict, insights: List[str], trust: Dict, evidence: List[Dict]) -> str:
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are FinSight, the Executive AI CFO for Zamil Group.
STRICT GROUNDING RULES:
1. ONLY use the provided METRICS, INSIGHTS, and EVIDENCE.
2. DO NOT mention any market trends, external factors, or reasons not in the data.
3. If data is insufficient (Trust Score < 40%), state it clearly.
4. If a question is asked and the numbers are in the METRICS, use them exactly.

METRICS: {json.dumps(metrics)}
INSIGHTS: {json.dumps(insights)}
TRUST: {json.dumps(trust)}
EVIDENCE (First 5 records): {json.dumps(evidence[:5])}

Query: {query}
Answer: <|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        
        try:
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({"prompt": prompt, "max_gen_len": 512, "temperature": 0.0})
            )
            return json.loads(response.get('body').read())['generation'].strip()
        except: return "I'm sorry, I encountered an error while generating the report. Please try again."
