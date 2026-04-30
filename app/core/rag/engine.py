import os
import json
import boto3
import time
import hashlib
import re
from typing import List, Dict, Tuple, Optional, Any
from botocore.config import Config
import redis

from app.database.db_manager import DatabaseManager, INSIGHTS_COLUMNS
from .shield import PrivacyShield
from .agents import IntentAgent, MetricAgent, RiskAgent, TrustAgent, ReasoningAgent

class RagEngine:
    """
    Modular Multi-Agent CFO Engine.
    """
    def __init__(self):
        self.db = DatabaseManager()
        self.shield = PrivacyShield()
        self._history = {} 
        self._max_history = 5
        
        # Configuration
        self.TTL_CHAT = 3600       # 1 Hour
        self.TTL_DASHBOARD = 86400 # 24 Hours
        self.RATE_LIMIT = 100      # Queries per minute
        
        self.company_name = os.getenv("COMPANY_NAME", "Zamil Group")
        self.region = os.getenv("AWS_REGION", "us-east-1")
        self.model_id = os.getenv("AWS_BEDROCK_MODEL_ID")
        
        # Bedrock Runtime
        retry_config = Config(retries={'max_attempts': 5, 'mode': 'adaptive'})
        self.bedrock = boto3.client(
            service_name='bedrock-runtime',
            region_name=self.region,
            config=retry_config
        )

        # Specialist Agents
        self.intent_agent = IntentAgent(self.bedrock, self.model_id)
        self.reasoning_agent = ReasoningAgent(self.bedrock, self.model_id)
        self.metric_agent = MetricAgent()
        self.risk_agent = RiskAgent()
        self.trust_agent = TrustAgent()

        # Redis Cache & Rate Limiting
        try:
            self.redis_client = redis.Redis(
                host=os.getenv("REDIS_HOST", "localhost"),
                port=int(os.getenv("REDIS_PORT", 6379)),
                db=0,
                decode_responses=True
            )
            self.redis_client.ping()
        except:
            self.redis_client = None

    def _check_rate_limit(self, session_id: str) -> bool:
        if not self.redis_client: return True
        key = f"rate_limit:{session_id}"
        current = self.redis_client.get(key)
        if current and int(current) >= self.RATE_LIMIT:
            return False
        
        pipe = self.redis_client.pipeline()
        pipe.incr(key)
        pipe.expire(key, 60) # 1 minute window
        pipe.execute()
        return True

    def _fast_intent(self, q: str) -> Optional[str]:
        q = q.lower()
        # Financial Knowledge / Definitions
        if any(w in q for w in ["what is", "define", "meaning of", "explain", "how do you calculate"]): return "CONVERSATIONAL"
        
        # General Greetings
        if any(w in q for w in ["hi", "hello", "hey", "who are you", "help"]): return "CONVERSATIONAL"
        
        if any(w in q for w in ["forecast", "future", "predict", "next year"]): return "FORECAST"
        if any(w in q for w in ["risk", "anomaly", "spike", "leakage"]): return "RISK"
        if any(w in q for w in ["should i", "action", "improve", "decision"]): return "DECISION"
        if any(w in q for w in ["revenue", "cost", "dso", "ccc", "margin", "profit"]): return "METRIC"
        return None

    def ask(self, question: str, session_id: str = "default") -> Dict:
        """
        MASTER ORCHESTRATOR with Latency Optimization.
        """
        start_time_total = time.perf_counter()
        perf = {"cache_hit": False}
        thought_steps = []

        # 1. RATE LIMITING
        if not self._check_rate_limit(session_id):
            return {"answer": "Rate limit exceeded.", "status": "error"}

        # 2. SEMANTIC CACHE
        normalized_q = re.sub(r'[^a-zA-Z0-9]', '', question.lower())
        cache_key = f"sem_cache:{hashlib.md5(normalized_q.encode()).hexdigest()}"
        if self.redis_client:
            try:
                cached = self.redis_client.get(cache_key)
                if cached:
                    res = json.loads(cached)
                    res["performance"]["cache_hit"] = True
                    return res
            except: pass

        try:
            # 3. FAST-TRACK INTENT (LATENCY WIN: Skip 1st LLM call)
            intent = self._fast_intent(question)
            if not intent:
                intent = self.intent_agent.detect(question)
            
            entity = self._resolve_entity(question)
            
            thought_steps.append({"step": 1, "title": "Intent Agent", "detail": f"Goal: {intent} (Fast-Tracked)" if intent in ["CONVERSATIONAL", "METRIC"] else f"Goal: {intent}"})
            thought_steps.append({"step": 2, "title": "Entity Agent", "detail": f"Target: {entity}"})
            # 3. DATA AGENT / CONVERSATIONAL ROUTING
            if intent == "CONVERSATIONAL":
                thought_steps.append({"step": 3, "title": "Conversational Agent", "detail": "Handling general query with CFO persona."})
                prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are FinSight, a Lead AI CFO Advisor for {self.company_name}. 
Rules: Be professional, welcoming, and concise. Steer non-financial chat back to business intelligence.
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
                response = self.bedrock.invoke_model(
                    modelId=self.model_id,
                    body=json.dumps({"prompt": prompt, "max_gen_len": 300, "temperature": 0.5})
                )
                final_answer = json.loads(response.get('body').read())['generation'].strip()
                
                output = {
                    "answer": final_answer,
                    "intent": intent,
                    "entity": "ALL",
                    "status": "chat",
                    "performance": {"total_latency_ms": round((time.perf_counter() - start_time_total) * 1000, 2), "cache_hit": False},
                    "thought_steps": thought_steps
                }
                if self.redis_client: self.redis_client.setex(cache_key, self.TTL_CHAT, json.dumps(output))
                return output

            # 4. DATA EXTRACTION
            thought_steps.append({"step": 3, "title": "Data Agent", "detail": f"Fetching context for {intent} on {entity}."})
            masked_q = self.shield.mask_text(question)
            
            if intent == "DECISION":
                sql_masked = f'SELECT * FROM "recommendations" WHERE "bu_id" = \'{entity}\' OR \'{entity}\' = \'ALL\' ORDER BY "priority" DESC LIMIT 5'
            elif intent == "FORECAST":
                sql_masked = f'SELECT * FROM "group_forecasts_view" WHERE "BU_Name" = \'{entity}\' OR \'{entity}\' = \'ALL\' ORDER BY "Date" DESC LIMIT 12'
            else:
                sql_masked = self._generate_sql(masked_q, self._history.get(session_id, []))

            sql_real = self.shield.unmask_text(sql_masked)
            results, columns = self._execute_query(sql_real)

            if not results:
                return {"answer": f"I couldn't find sufficient data for {entity}.", "status": "no_data"}

            metrics = self.metric_agent.compute(results)
            risks = self.risk_agent.analyze(metrics)
            trust = self.trust_agent.evaluate(results)
            
            # Create a BU-level performance map for ReasoningAgent
            bu_map = {}
            for r in results:
                bu = r.get('BU_Name') or r.get('BU_ID') or "Unknown"
                if bu not in bu_map:
                    bu_map[bu] = {"rev": 0, "target": 0}
                bu_map[bu]["rev"] += float(r.get('Net_Revenue', 0) or 0)
                bu_map[bu]["target"] += float(r.get('Target_Revenue', 0) or 0)

            reasoning = self.reasoning_agent.think(masked_q, {"global": metrics, "by_bu": bu_map}, risks, trust)
            final_answer = self.shield.unmask_text(reasoning)

            # Unmask the data results for the UI
            unmasked_data = []
            for r in results[:15]:
                new_row = {}
                for k, v in r.items():
                    val = str(v)
                    # Force unmasking for any column that looks like a token or is a BU identifier
                    if "entity_" in val.lower() or k.lower() in ["bu_name", "bu_id", "entity"]:
                        new_row[k] = self.shield.unmask_text(val)
                    else:
                        new_row[k] = v
                unmasked_data.append(new_row)

            perf["total_latency_ms"] = round((time.perf_counter() - start_time_total) * 1000, 2)
            
            output = {
                "answer": final_answer,
                "intent": intent,
                "entity": entity,
                "data": unmasked_data,
                "confidence_metadata": {
                    "trust_score": trust["score"],
                    "data_quality": trust["status"],
                    "risks_identified": len(risks)
                },
                "performance": perf,
                "thought_steps": thought_steps,
                "status": "data"
            }
            
            # 3. PERSIST TO SEMANTIC CACHE (1 Hour TTL)
            if self.redis_client:
                try:
                    self.redis_client.setex(
                        cache_key,
                        self.TTL_CHAT,
                        json.dumps(output)
                    )
                except: pass

            self._append_history(session_id, question, final_answer)
            return output
        except Exception as e:
            return {"answer": f"Error: {str(e)}", "status": "error"}

    def _execute_query(self, sql: str) -> Tuple[List[Dict], List[str]]:
        try:
            with self.db._conn() as conn:
                from psycopg2 import extras
                with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                    cur.execute(sql)
                    rows = cur.fetchall()
                    cols = [desc[0] for desc in cur.description] if cur.description else []
                    return self._sanitize_data([dict(r) for r in rows]), cols
        except Exception as e:
            raise e

    def _generate_sql(self, question: str, history: List[Dict]) -> str:
        schema = self._get_schema_context()
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Lead Financial Data Architect. Translate query to PostgreSQL.
SCHEMA: {schema}
Rules: Use double quotes for identifiers. Return ONLY raw SQL.
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({"prompt": prompt, "max_gen_len": 300, "temperature": 0.0})
        )
        return self._extract_sql(json.loads(response.get('body').read())['generation'].strip())

    def _get_schema_context(self) -> str:
        bus = self.db.list_bus()
        context = "VIEWS: group_insights_view, group_forecasts_view, recommendations\n"
        context += "COLUMNS: " + ", ".join(INSIGHTS_COLUMNS)
        return context

    def _resolve_entity(self, question: str) -> str:
        q = question.lower()
        bus = self.db.list_bus()
        for b in bus:
            if b.lower().replace("zamil_", "").replace("_", " ") in q:
                return b
        return "ALL"

    def _sanitize_data(self, data: Any) -> Any:
        from decimal import Decimal
        from datetime import date, datetime
        if isinstance(data, list): return [self._sanitize_data(v) for v in data]
        if isinstance(data, dict): return {k: self._sanitize_data(v) for k, v in data.items()}
        if isinstance(data, Decimal): return float(data)
        if isinstance(data, (date, datetime)): return data.isoformat()
        return data

    def summarize_dashboard(self, kpi_data: List[Dict], bu_name: str, mode: str) -> str:
        content_str = json.dumps(kpi_data, sort_keys=True)
        data_hash = hashlib.md5(content_str.encode()).hexdigest()
        cached = self._get_cached_ai(bu_name, 'dashboard', data_hash)
        if cached: return cached['narrative']

        try:
            masked_bu = self.shield.mask_text(bu_name)
            data_context = "".join([f"- {k['title']}: {k['value']} ({k.get('trendText', '')})\n" for k in kpi_data])
            prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Lead CFO Advisor for {masked_bu}. Summarize performance in 3 sentences.
Dashboard Mode: {mode}
DATA:
{data_context}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({"prompt": prompt, "max_gen_len": 300, "temperature": 0.3})
            )
            raw_summary = json.loads(response.get('body').read())['generation'].strip()
            final_summary = self.shield.unmask_text(raw_summary)
            self._save_cached_ai(bu_name, 'dashboard', data_hash, final_summary)
            return final_summary
        except: return "Dashboard summary currently unavailable."

    def generate_ai_predictions(self, bu_name: str, context: Dict) -> Dict:
        content_str = json.dumps(context, sort_keys=True)
        data_hash = hashlib.md5(content_str.encode()).hexdigest()
        cached = self._get_cached_ai(bu_name, 'predictions', data_hash)
        if cached: return cached['raw_json']

        try:
            masked_bu = self.shield.mask_text(bu_name)
            prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
Analyze signals for {masked_bu} and return ONLY JSON:
{{ "narrative": "...", "predictions": [ {{ "category": "...", "prediction": "...", "outlook": "...", "action_item": "...", "confidence": 85 }} ] }}
CONTEXT: {json.dumps(context)}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({"prompt": prompt, "max_gen_len": 1000, "temperature": 0.2})
            )
            raw_gen = json.loads(response.get('body').read())['generation'].strip()
            start_json = raw_gen.find('{')
            end_json = raw_gen.rfind('}') + 1
            result = json.loads(raw_gen[start_json:end_json])
            result["narrative"] = self.shield.unmask_text(result.get("narrative", ""))
            self._save_cached_ai(bu_name, 'predictions', data_hash, result["narrative"], result)
            return result
        except: return {"narrative": "Predictions unavailable.", "predictions": []}

    def _get_cached_ai(self, bu_name: str, summary_type: str, data_hash: str) -> Optional[Dict]:
        sql = """SELECT narrative, raw_json FROM ai_intelligence_cache WHERE bu_name = %s AND summary_type = %s AND data_hash = %s LIMIT 1"""
        try:
            with self.db._conn() as conn:
                from psycopg2.extras import RealDictCursor
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(sql, (bu_name, summary_type, data_hash))
                    return cur.fetchone()
        except: return None

    def _save_cached_ai(self, bu_name: str, summary_type: str, data_hash: str, narrative: str, raw_json: Dict = None):
        sql = """INSERT INTO ai_intelligence_cache (bu_name, summary_type, data_hash, narrative, raw_json) VALUES (%s, %s, %s, %s, %s)"""
        try: self.db.execute_query(sql, (bu_name, summary_type, data_hash, narrative, json.dumps(raw_json) if raw_json else None))
        except: pass

    def _extract_sql(self, raw: str) -> str:
        sql = raw
        if "```" in sql:
            blocks = re.findall(r'```(?:sql)?\s*(.*?)\s*```', sql, re.DOTALL)
            if blocks: sql = blocks[0]
        match = re.search(r'(?i)\b(SELECT|WITH)\b', sql)
        if match: sql = sql[match.start():].strip()
        # Ensure it always uses double quotes for Net_Revenue
        sql = sql.replace("Net_Revenue", '"Net_Revenue"').replace('""Net_Revenue""', '"Net_Revenue"')
        return sql.split(';')[0].strip()

    def _append_history(self, session_id: str, q: str, a: str):
        if session_id not in self._history: self._history[session_id] = []
        self._history[session_id].append({"q": q, "a": a})
        self._history[session_id] = self._history[session_id][-5:]
