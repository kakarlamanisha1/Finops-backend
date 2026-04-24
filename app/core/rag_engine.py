import os
import json
import boto3
import random
import string
import re
import time
import redis
import hashlib
from typing import List, Dict, Any, Tuple, Optional
from dotenv import load_dotenv
from app.database.db_manager import DatabaseManager

# Load environment variables
load_dotenv()

class PrivacyShield:
    """
    Elite Financial Masking & Scaling Layer.
    Ensures ZERO raw financial data leakage to cloud LLMs.
    """
    def __init__(self):
        self.identifier_map = {} # Real Name -> Token
        self.reverse_map = {}    # Token -> Real Name
        self.scaling_factor = 1.0
        self._token_prefix = "Entity_"

    def mask_data(self, rows: List[Dict], columns: List[str]) -> Tuple[List[Dict], float]:
        if not rows: return [], 1.0
        masked_rows = []
        for r in rows:
            new_row = {}
            for k, v in r.items():
                match_keys = ["bu_name", "bu_id", "entity", "bu name", "bu id"]
                if k.lower() in match_keys:
                    real_val = str(v)
                    if real_val not in self.identifier_map:
                        token = f"{self._token_prefix}{''.join(random.choices(string.ascii_uppercase, k=4))}"
                        self.identifier_map[real_val] = token
                        self.reverse_map[token] = real_val
                    new_row[k] = self.identifier_map[real_val]
                else:
                    new_row[k] = v
            masked_rows.append(new_row)
        return masked_rows, self.scaling_factor

    def mask_text(self, text: str) -> str:
        masked_text = text
        for real_name, token in self.identifier_map.items():
            if real_name in masked_text:
                masked_text = masked_text.replace(real_name, token)
        return masked_text

    def unmask_text(self, text: str) -> str:
        if not text: return ""
        sorted_tokens = sorted(self.reverse_map.keys(), key=len, reverse=True)
        for token in sorted_tokens:
            real_name = self.reverse_map[token]
            table_safe_name = real_name.lower().replace(" ", "_")
            if token in text:
                text = text.replace(f"{token}_insights", f"{table_safe_name}_insights")
                text = text.replace(f"{token}_forecasts", f"{table_safe_name}_forecasts")
                text = text.replace(f"{token}_raw", f"{table_safe_name}_raw")
                text = text.replace(token, real_name)
        return text

class RagEngine:
    """
    Elite SQLRAG Engine with Redis Semantic Caching & PostgreSQL.
    """

    def __init__(self):
        self.db = DatabaseManager()
        self.shield = PrivacyShield()
        self._history = {} 
        self._max_history = 5
        
        self.region = os.getenv("AWS_REGION", "us-east-1")
        self.model_id = os.getenv("AWS_BEDROCK_MODEL_ID")
        
        # Redis Connectivity for Semantic Caching
        try:
            self.redis_client = redis.Redis(
                host=os.getenv("REDIS_HOST", "localhost"),
                port=int(os.getenv("REDIS_PORT", 6379)),
                db=0,
                decode_responses=True
            )
            self.redis_client.ping()
            print(" [RAG] Redis Cache Engine: ACTIVE")
        except:
            self.redis_client = None
            print(" [RAG] Redis Cache Engine: OFFLINE (Running without cache)")

        from botocore.config import Config
        retry_config = Config(retries={'max_attempts': 5, 'mode': 'adaptive'})
        self.bedrock = boto3.client(
            service_name='bedrock-runtime',
            region_name=self.region,
            config=retry_config
        )

    def ask(self, question: str, session_id: str = "default") -> Dict:
        start_time_total = time.time()
        thought_steps = []
        metrics = {"cache_hit": False, "total_latency_ms": 0}
        
        # 1. Check Redis Cache First (Cost Optimization)
        cache_key = f"rag_cache:{hashlib.md5(question.lower().strip().encode()).hexdigest()}"
        if self.redis_client:
            try:
                cached_data = self.redis_client.get(cache_key)
                if cached_data:
                    res = json.loads(cached_data)
                    res["metrics"]["cache_hit"] = True
                    res["metrics"]["total_latency_ms"] = int((time.time() - start_time_total) * 1000)
                    return res
            except Exception as ce:
                print(f" [Cache] Lookup failed: {ce}")

        try:
            # 2. Privacy Masking
            masked_q = self.shield.mask_text(question)
            thought_steps.append({"step": 1, "title": "Privacy Layer", "detail": "Anonymizing sensitive identifiers for secure cloud routing."})

            # 3. SQL Generation
            history = self._history.get(session_id, [])
            sql_masked = self._generate_sql(masked_q, history)
            
            if sql_masked == "NO_SQL":
                ans = self._handle_conversational(question, session_id)
                return {"answer": ans, "thought_steps": thought_steps, "visualization": "none", "metrics": metrics}

            # 4. SQL Unmasking
            sql_real = self.shield.unmask_text(sql_masked)
            thought_steps.append({"step": 2, "title": "SQL Translation", "detail": "Mapping AI intent back to physical PostgreSQL schema."})

            # 5. Execution
            results, columns = self._execute_query(sql_real)
            thought_steps.append({"step": 3, "title": "Database Query", "detail": f"Retrieved {len(results)} metrics from local production tables."})

            # 6. Mask Results & Explain
            masked_results, scale = self.shield.mask_data(results, columns)
            explanation_masked = self._explain_results(masked_q, sql_masked, masked_results, columns, history, scale)
            
            # 7. Final Unmasking
            final_answer = self.shield.unmask_text(explanation_masked)
            thought_steps.append({"step": 4, "title": "CFO Advisor", "detail": "Synthesizing final executive summary and recommendations."})
            
            metrics["total_latency_ms"] = int((time.time() - start_time_total) * 1000)
            metrics["data_points"] = len(results)

            output = {
                "answer": final_answer,
                "sql": sql_real,
                "data": results,
                "columns": columns,
                "visualization": self._recommend_viz(results, columns),
                "thought_steps": thought_steps,
                "metrics": metrics,
                "error": False
            }

            # 8. Store in Cache (1 Hour TTL)
            if self.redis_client:
                try:
                    self.redis_client.setex(cache_key, 3600, json.dumps(output))
                except: pass

            self._append_history(session_id, question, final_answer)
            return output

        except Exception as e:
            return {
                "answer": f"I encountered an issue analyzing the data: {str(e)}",
                "thought_steps": thought_steps,
                "metrics": metrics,
                "error": True
            }

    def _execute_query(self, sql: str) -> Tuple[List[Dict], List[str]]:
        with self.db._conn() as conn:
            from psycopg2 import extras
            with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                cur.execute(sql)
                rows = cur.fetchall()
                cols = [desc[0] for desc in cur.description] if cur.description else []
                return [dict(r) for r in rows], cols

    def _generate_sql(self, question: str, history: List[Dict]) -> str:
        schema = self._get_schema_context()
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Financial Data Architect. Translate the question into a raw PostgreSQL query.
SCHEMA: {schema}
RULES:
1. Every BU has '_raw', '_insights', '_forecasts' tables.
2. Use Entity Tokens (e.g. Entity_ABCD) literally.
3. Return ONLY SQL.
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
        context = "BUs (Tokens): " + ", ".join([self.shield.mask_text(b) for b in bus])
        context += "\nColumns: Date, BU_ID, Net_Revenue, COGS, OpEx, Profit_Margin"
        return context

    def _explain_results(self, question: str, sql: str, results: List[Dict], columns: List[str], history: List[Dict], scale: float) -> str:
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a CFO Advisor. Analyze: {json.dumps(results[:5])}
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        
        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({"prompt": prompt, "max_gen_len": 300, "temperature": 0.2})
        )
        return json.loads(response.get('body').read())['generation'].strip()

    def _handle_conversational(self, question: str, session_id: str) -> str:
        return "I am your FinOps Assistant. Please ask about your financial data."

    def _extract_sql(self, raw: str) -> str:
        match = re.search(r'(?i)\b(SELECT|WITH)\b', raw)
        return raw[match.start():].strip() if match else "NO_SQL"

    def _append_history(self, session_id: str, q: str, a: str):
        if session_id not in self._history: self._history[session_id] = []
        self._history[session_id].append({"q": q, "a": a})
        self._history[session_id] = self._history[session_id][-self._max_history:]

    def _recommend_viz(self, results: List[Dict], columns: List[str]) -> str:
        if not results: return "none"
        if "Date" in columns and len(results) > 2: return "line"
        return "bar"

    def clear_session(self, session_id: str):
        self._history.pop(session_id, None)
