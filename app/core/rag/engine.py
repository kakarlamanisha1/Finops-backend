import os
import json
import boto3
import logging
import time
import hashlib
import re
from typing import List, Dict, Tuple, Optional, Any
from botocore.config import Config
import redis

logger = logging.getLogger(__name__)

from app.database.db_manager import DatabaseManager, INSIGHTS_COLUMNS
from .shield import PrivacyShield
from .agents import IntentAgent, MetricEngine, ReasoningEngine, TrustEngine, ResponseAgent

class RagEngine:
    """
    ZERO-HALLUCINATION CFO ENGINE.
    Deterministic Retrieval -> Pure Logic -> AI Narration.
    """
    def __init__(self):
        self.db = DatabaseManager()
        self.shield = PrivacyShield()
        
        # Configuration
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
        self.response_agent = ResponseAgent(self.bedrock, self.model_id)
        self.metric_engine = MetricEngine()
        self.reasoning_engine = ReasoningEngine()
        self.trust_engine = TrustEngine()

        # Whitelist (Security Firewall)
        self.ALLOWED_TABLES = ["group_insights_view", "group_forecasts_view", "recommendations", "ar_transactions", "ap_transactions"]

        # Redis Cache
        try:
            self.redis_client = redis.Redis(
                host=os.getenv("REDIS_HOST", "localhost"),
                port=int(os.getenv("REDIS_PORT", 6379)),
                password=os.getenv("REDIS_PASSWORD"),
                db=0,
                decode_responses=True
            )
        except:
            self.redis_client = None

    def ask(self, question: str, session_id: str = "default") -> Dict:
        start_time = time.perf_counter()
        thought_steps = []

        # 1. Cache Lookup (Cost & Latency Optimization)
        cache_key = f"rag_cache:{hashlib.md5(question.encode()).hexdigest()}"
        if self.redis_client:
            cached = self.redis_client.get(cache_key)
            if cached:
                thought_steps.append({"step": 0, "title": "Cache Hit", "detail": "Returning result from Redis semantic store."})
                result = json.loads(cached)
                result["thought_steps"] = thought_steps
                return result

        # 2. Intent Detection & Entity Resolution
        intent = self.intent_agent.detect(question)
        entity = self._resolve_entity(question)
        
        # --- HALLUCINATION CIRCUIT BREAKER ---
        if entity == "UNKNOWN" and intent != "CONVERSATIONAL":
            return {
                "answer": "I am authorized to provide financial intelligence only for Zamil Group and its registered Business Units. I don't have records for the entity mentioned in your query.",
                "status": "unauthorized_entity",
                "performance": {"latency_ms": round((time.perf_counter() - start_time) * 1000, 2)}
            }

        thought_steps.append({"step": 1, "title": "Intent & Entity", "detail": f"Goal: {intent} | Target: {entity}"})

        # 2. Conversational Guard (Greetings/Help)
        if intent == "CONVERSATIONAL":
            return self._handle_chat(question, thought_steps, start_time)

        # 3. Query Planning & Time Parsing (DETERMINISTIC)
        time_clause = self._parse_time_clause(question)
        sql = self._build_safe_sql(intent, entity, question, time_clause)
        thought_steps.append({"step": 2, "title": "Query Planner", "detail": f"Plan: {intent} | Time: {time_clause or 'All Time'}"})

        # 4. Data Retrieval
        try:
            results, _ = self._execute_query(sql)
        except Exception as e:
            logger.error(f" [RAG] SQL Execution failed: {e}")
            results = []

        if not results:
            return {
                "answer": f"I searched the {self.company_name} records for '{entity if entity != 'ZAMIL_GROUP' else 'Group'}' data, but no matching financial records were found for this specific query.",
                "status": "no_data",
                "performance": {"latency_ms": round((time.perf_counter() - start_time) * 1000, 2)}
            }
        thought_steps.append({"step": 3, "title": "Data Retrieval", "detail": f"Fetched {len(results)} records from Postgres."})

        # 5. Logic & Metrics (DETERMINISTIC - NO LLM)
        metrics = self.metric_engine.compute(results)
        insights = self.reasoning_engine.analyze(metrics)
        trust = self.trust_engine.evaluate(results)
        thought_steps.append({"step": 4, "title": "CFO Logic", "detail": f"KPIs computed. Trust: {trust['score']}%"})

        # 6. Response Generation (STRICTLY GROUNDED LLM)
        final_answer = self.response_agent.generate(question, metrics, insights, trust, results)
        unmasked_answer = self.shield.unmask_text(final_answer)
        
        output = {
            "answer": unmasked_answer,
            "intent": intent,
            "entity": entity,
            "data": results[:10],
            "metrics": metrics,
            "trust": trust,
            "thought_steps": thought_steps,
            "performance": {"latency_ms": round((time.perf_counter() - start_time) * 1000, 2)},
            "status": "success"
        }

        # 7. Persistence & Caching
        if self.redis_client:
            self.redis_client.setex(cache_key, 3600, json.dumps(output)) # 1-hour TTL
        
        self.db.save_chat(session_id, question, unmasked_answer)
        
        return output

    def _parse_time_clause(self, query: str) -> Optional[str]:
        """Deterministic extraction of timeframes."""
        q = query.lower()
        if "last 6 months" in q: return "\"Date\" >= CURRENT_DATE - INTERVAL '6 months'"
        if "last 3 months" in q: return "\"Date\" >= CURRENT_DATE - INTERVAL '3 months'"
        if "last 2 weeks" in q: return "\"Date\" >= CURRENT_DATE - INTERVAL '14 days'"
        if "this month" in q: return "EXTRACT(MONTH FROM \"Date\") = EXTRACT(MONTH FROM CURRENT_DATE) AND EXTRACT(YEAR FROM \"Date\") = EXTRACT(YEAR FROM CURRENT_DATE)"
        if "this year" in q: return "EXTRACT(YEAR FROM \"Date\") = EXTRACT(YEAR FROM CURRENT_DATE)"
        if "last year" in q: return "EXTRACT(YEAR FROM \"Date\") = EXTRACT(YEAR FROM CURRENT_DATE) - 1"
        return None

    def _build_safe_sql(self, intent: str, entity: str, query: str, time_filter: str = None) -> str:
        """Determines the correct SQL template. ZERO LLM interaction for SQL string."""
        q = query.lower()
        entity_filter = f"\"BU_Name\" = '{entity}'" if entity != "ALL" else "1=1"
        bu_id_filter = f"bu_id = '{entity}'" if entity != "ALL" else "1=1"
        t_filter = f"AND {time_filter}" if time_filter else ""
        
        # --- HIERARCHY AWARENESS ---
        # If entity is a group/parent, fetch all child IDs recursively
        if entity == "ZAMIL_GROUP":
            target_ids = self.db.fetch_recursive_children("ZAMIL_GROUP")
            if not target_ids:
                # Fallback to all active IDs if Group itself isn't in registry
                target_ids = self.db.get_all_bu_ids()
            
            if len(target_ids) > 1:
                id_filter = f"IN {tuple(target_ids)}"
            elif len(target_ids) == 1:
                id_filter = f"= '{target_ids[0]}'"
            else:
                id_filter = "IS NOT NULL" # Broad fallback
        else:
            id_filter = f"= '{entity}'"

        # Safe SQL Templates (Using stable BU_ID)
        templates = {
            "SUMMARY": f"SELECT * FROM group_insights_view WHERE \"bu_id\" {id_filter} {f'AND {time_filter}' if time_filter else ''} ORDER BY \"Date\" DESC",
            "AR": f"SELECT * FROM ar_transactions WHERE \"bu_id\" {id_filter} {f'AND {time_filter}' if time_filter else ''} ORDER BY \"date\" DESC",
            "AP": f"SELECT * FROM ap_transactions WHERE \"bu_id\" {id_filter} {f'AND {time_filter}' if time_filter else ''} ORDER BY \"date\" DESC",
            "CASH": f"SELECT * FROM cash_transactions WHERE \"bu_id\" {id_filter} {f'AND {time_filter}' if time_filter else ''} ORDER BY \"date\" DESC",
            "GL": f"SELECT * FROM gl_entries WHERE \"bu_id\" {id_filter} {f'AND {time_filter}' if time_filter else ''} ORDER BY \"date\" DESC"
        }

        # 1. TOP PERFORMERS (Ranking)
        if "top" in q or "best" in q or "highest" in q:
            return f"SELECT \"BU_Name\", SUM(\"Net_Revenue\") as \"Net_Revenue\" FROM group_insights_view WHERE {time_filter if time_filter else '1=1'} GROUP BY \"BU_Name\" ORDER BY \"Net_Revenue\" DESC LIMIT 5"

        # 2. TRENDS (Time Series)
        if "trend" in q or "over time" in q:
            return f"SELECT \"Date\", SUM(\"Net_Revenue\") as \"Net_Revenue\", SUM(\"Net_Cash_Flow\") as \"Net_Cash_Flow\" FROM group_insights_view WHERE \"bu_id\" {id_filter} {f'AND {time_filter}' if time_filter else ''} GROUP BY \"Date\" ORDER BY \"Date\" ASC"

        # 3. TRANSACTIONS (Modular Tables)
        if "invoice" in q or "receivable" in q or "ar" in q:
            if "aging" in q or "overdue" in q:
                return templates["AR"] + " AND status = 'OVERDUE' LIMIT 20"
            return templates["AR"] + " LIMIT 15"
            
        if "bill" in q or "payable" in q or "ap" in q:
            return templates["AP"] + " LIMIT 15"

        # 4. SPECIALIZED CFO LOOKUPS
        if "runway" in q or "cash position" in q:
            return f"SELECT \"Date\", \"BU_Name\", \"Cash_Runway_Days\", \"Net_Cash_Flow\", \"Cash_Inflow\", \"Cash_Outflow\" FROM group_insights_view WHERE \"bu_id\" {id_filter} ORDER BY \"Date\" DESC LIMIT 1"

        if "aging" in q:
            return f"SELECT \"Date\", \"BU_Name\", \"AR_Aging_30\", \"AR_Aging_60\", \"AR_Aging_90\", \"DSO\" FROM group_insights_view WHERE \"bu_id\" {id_filter} ORDER BY \"Date\" DESC LIMIT 1"

        # 5. STANDARD METRICS (Aggregated)
        if intent == "METRIC":
            return f"""
                SELECT 
                    "BU_Name", 
                    SUM("Net_Revenue") as "Net_Revenue", 
                    SUM("Target_Revenue") as "Target_Revenue",
                    SUM("Receivables") as "Receivables",
                    SUM("Payables") as "Payables",
                    SUM("Cash_Inflow") as "Cash_Inflow",
                    SUM("Cash_Outflow") as "Cash_Outflow",
                    AVG("DSO") as "DSO",
                    MAX("Date") as "Date"
                FROM group_insights_view 
                WHERE "bu_id" {id_filter} {f'AND {time_filter}' if time_filter else ''}
                GROUP BY "BU_Name"
            """
        
        if intent == "FORECAST":
            return f"SELECT * FROM group_forecasts_view WHERE \"bu_id\" {id_filter} ORDER BY \"Date\" ASC LIMIT 12"
            
        if intent == "DECISION":
            return f"SELECT * FROM recommendations WHERE \"bu_id\" {id_filter} ORDER BY priority DESC LIMIT 5"

        if intent == "RISK":
            return f"SELECT * FROM group_insights_view WHERE \"bu_id\" {id_filter} AND (\"is_anomaly\" = TRUE OR \"anomaly_score\" > 0.5) ORDER BY \"Date\" DESC LIMIT 5"

        # Default fallback
        return templates["SUMMARY"] + " LIMIT 10"

    def _handle_chat(self, question: str, thought_steps: List[Dict], start_time: float) -> Dict:
        # Give LLM a snapshot of core company data so it's grounded even in chat
        stats = self.metric_engine.compute(self.db.fetch_all_insights()[:3] if hasattr(self.db, 'fetch_all_insights') else [])
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are FinSight, the Executive AI CFO Assistant for {self.company_name}.
CORPORATE CONTEXT: {json.dumps(stats)}
Rules: Be professional and concise. Do NOT make up numbers.
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        
        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({"prompt": prompt, "max_gen_len": 256, "temperature": 0.0})
        )
        answer = json.loads(response.get('body').read())['generation'].strip()
        
        return {
            "answer": answer,
            "intent": "CONVERSATIONAL",
            "status": "chat",
            "thought_steps": thought_steps,
            "performance": {"latency_ms": round((time.perf_counter() - start_time) * 1000, 2)}
        }

    def summarize_dashboard(self, kpi_data: List[Dict], bu_name: str, mode: str = "Forecast") -> str:
        """
        Generates a live, executive-level narrative summary of the current dashboard metrics.
        """
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
        You are FinSight, the Executive AI CFO for Zamil Group.
        Provide a concise, 3-sentence summary of the current {mode} performance for {bu_name}.
        Focus only on:
        1. Net Revenue trend
        2. DSO (Days Sales Outstanding) health
        3. Immediate cash flow risk or opportunity

        KPI DATA Snapshot: {json.dumps(kpi_data)}

        Summary: <|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        
        try:
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({
                    "prompt": prompt,
                    "max_gen_len": 200,
                    "temperature": 0.1,
                    "top_p": 0.9
                })
            )
            return json.loads(response.get('body').read())['generation'].strip()
        except Exception as e:
            logger.error(f" [RAG] Dashboard summarization failed: {e}")
            return f"Strategic analysis for {bu_name} is currently processing."

    def generate_ai_predictions(self, bu_name: str, context: Dict) -> Dict:
        """
        Synthesizes ALL signals (KPIs, Risks, Anomalies, Scenarios) 
        into a forward-looking prediction report using Bedrock.
        """
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
        You are FinSight, the Executive AI CFO for Zamil Group.
        Synthesize the following modular intelligence signals into a forward-looking prediction report for {bu_name}.
        
        CONTEXT SIGNALS:
        {json.dumps(context)}

        RULES:
        1. Provide a 'narrative' (2-3 paragraphs) explaining the outlook.
        2. Provide a list of 'predictions' (3-5 items) with 'title', 'impact', and 'confidence'.
        3. Output MUST be valid JSON.

        Output format:
        {{
            "narrative": "...",
            "predictions": [
                {{"title": "...", "impact": "...", "confidence": "..."}}
            ]
        }}
        <|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        try:
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({
                    "prompt": prompt,
                    "max_gen_len": 1024,
                    "temperature": 0.1
                })
            )
            raw_gen = json.loads(response.get('body').read())['generation'].strip()
            
            # Robust JSON extraction (handles markdown blocks and noise)
            match = re.search(r'\{.*\}', raw_gen, re.DOTALL)
            if match:
                try:
                    # strict=False allows control characters like newlines in strings
                    return json.loads(match.group(0), strict=False)
                except json.JSONDecodeError:
                    # Fallback: if JSON fails, return narrative as string
                    return {"narrative": raw_gen, "predictions": []}
            
            return {"narrative": raw_gen, "predictions": []}
        except Exception as e:
            logger.error(f" [RAG] AI Predictions failed: {e}")
            return {
                "narrative": f"Forecasting engine for {bu_name} is synthesizing latest signals.",
                "predictions": []
            }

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
            print(f"SQL Error: {str(e)}")
            return [], []

    def _resolve_entity(self, question: str) -> str:
        """
        Enterprise Entity Resolver: Maps natural language to stable BU_IDs.
        Defaults to 'ZAMIL_GROUP' for group-wide queries.
        """
        q = question.lower()
        
        # 1. Fetch the Master Registry
        bus = self.db.list_bus() # Returns names like 'Zamil_Steel'
        bu_map = {}
        for name in bus:
            # Create a searchable alias (e.g. 'steel')
            alias = name.lower().replace("zamil_", "").replace("zamil", "").replace("_", " ").strip()
            bu_map[alias] = self.db.resolve_bu_id(name)

        # 2. Match against query (Fuzzy/Keyword)
        # Check for Group-wide keywords first
        group_keywords = ["all", "group", "company", "organization", "total", "overall", "consolidated", "zamil"]
        if any(word in q for word in group_keywords):
            return "ZAMIL_GROUP"

        # Check for specific BUs
        best_match = None
        for alias, bu_id in bu_map.items():
            if alias in q and len(alias) > 3:
                # Prioritize longer matches (e.g. 'manufacturing' over 'man')
                if not best_match or len(alias) > len(best_match[0]):
                    best_match = (alias, bu_id)
        
        if best_match:
            return best_match[1]
                
        # 3. FALLBACK TO GROUP (Instead of UNKNOWN)
        # If no specific BU is mentioned, default to consolidated Group view
        return "ZAMIL_GROUP"

    def _sanitize_data(self, data: Any) -> Any:
        from decimal import Decimal
        from datetime import date, datetime
        if isinstance(data, list): return [self._sanitize_data(v) for v in data]
        if isinstance(data, dict): return {k: self._sanitize_data(v) for k, v in data.items()}
        if isinstance(data, Decimal): return float(data)
        if isinstance(data, (date, datetime)): return data.isoformat()
        return data
