import json
from typing import List, Dict

class IntentAgent:
    def __init__(self, bedrock, model_id):
        self.bedrock = bedrock
        self.model_id = model_id

    def detect(self, query: str) -> str:
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
Classify the CFO's intent into ONE category:
- METRIC: Basic data lookups
- FORECAST: Future-looking queries
- DECISION: Strategic advice
- REASONING: Explanatory queries
- RISK: Security/Anomaly queries
- CONVERSATIONAL: Greetings, self-identification, or general chat.

Query: {query}
Category: <|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        try:
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({"prompt": prompt, "max_gen_len": 10, "temperature": 0.0})
            )
            return json.loads(response.get('body').read())['generation'].strip().upper()
        except: return "METRIC"

class MetricAgent:
    @staticmethod
    def compute(data: List[Dict]) -> Dict:
        if not data: return {}
        rev = sum(float(r.get('Net_Revenue', 0) or 0) for r in data)
        target = sum(float(r.get('Target_Revenue', 0) or 0) for r in data)
        ar = sum(float(r.get('Receivables', 0) or 0) for r in data)
        ap = sum(float(r.get('Payables', 0) or 0) for r in data)
        cash = sum(float(r.get('Net_Cash_Flow', 0) or 0) for r in data)
        
        # Calculate performance percentage
        perf_pct = round((rev / target * 100), 1) if target > 0 else 0
        
        return {
            "revenue": rev,
            "target": target,
            "performance_pct": perf_pct,
            "variance": round(rev - target, 1),
            "dso": round((ar / rev * 30), 1) if rev > 0 else 0,
            "ccc": round(((ar + (rev*0.1) - ap) / rev * 365), 1) if rev > 0 else 0,
            "burn_rate": round(ap - cash, 1) if ap > cash else 0
        }

class RiskAgent:
    @staticmethod
    def analyze(metrics: Dict) -> List[str]:
        risks = []
        if metrics.get("dso", 0) > 45: risks.append("DSO Spike: Receivables collection slowing down.")
        if metrics.get("burn_rate", 0) > 0: risks.append("Cash Leakage: Outflows exceeding liquidity threshold.")
        if metrics.get("revenue", 0) == 0: risks.append("Reporting Gap: No revenue detected in this period.")
        return risks

class TrustAgent:
    @staticmethod
    def evaluate(data: List[Dict]) -> Dict:
        if not data: return {"score": 0, "status": "No Data"}
        key_cols = ["Net_Revenue", "Receivables", "Payables", "Date"]
        valid_counts = 0
        total_fields = len(data) * len(key_cols)
        
        for r in data:
            for c in key_cols:
                if r.get(c) is not None and str(r.get(c)) != '0.0':
                    valid_counts += 1
        
        score = round((valid_counts / total_fields) * 100, 1)
        return {
            "score": score,
            "status": "High" if score > 80 else "Medium" if score > 50 else "Low"
        }

class ReasoningAgent:
    def __init__(self, bedrock, model_id):
        self.bedrock = bedrock
        self.model_id = model_id

    def think(self, query: str, metrics: Dict, risks: List[str], trust: Dict) -> str:
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Lead CFO reasoning engine. 
RULES:
1. Use ONLY the provided metrics. 
2. NEVER create hypothetical business units (like BU-A) or targets.
3. Be extremely concise (max 3-4 bullet points).
4. If data is missing, state it clearly instead of guessing.

METRICS: {json.dumps(metrics)}
RISKS: {json.dumps(risks)}
TRUST: {json.dumps(trust)}

Query: {query}
Reasoning: <|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        try:
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({"prompt": prompt, "max_gen_len": 300, "temperature": 0.1})
            )
            return json.loads(response.get('body').read())['generation'].strip()
        except: return "Strategic reasoning unavailable."
