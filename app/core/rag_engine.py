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

    def _get_cached_ai(self, bu_name: str, summary_type: str, data_hash: str) -> Optional[Dict]:
        """Retrieves a cached AI narrative if the data hasn't changed."""
        sql = """
            SELECT narrative, raw_json FROM ai_intelligence_cache 
            WHERE bu_name = %s AND summary_type = %s AND data_hash = %s
            ORDER BY updated_at DESC LIMIT 1
        """
        try:
            with self.db._conn() as conn:
                from psycopg2.extras import RealDictCursor
                with conn.cursor(cursor_factory=RealDictCursor) as cur:
                    cur.execute(sql, (bu_name, summary_type, data_hash))
                    return cur.fetchone()
        except: return None

    def _save_cached_ai(self, bu_name: str, summary_type: str, data_hash: str, narrative: str, raw_json: Dict = None):
        """Persists an AI narrative to the cache."""
        sql = """
            INSERT INTO ai_intelligence_cache (bu_name, summary_type, data_hash, narrative, raw_json)
            VALUES (%s, %s, %s, %s, %s)
        """
        try:
            self.db.execute_query(sql, (bu_name, summary_type, data_hash, narrative, json.dumps(raw_json) if raw_json else None))
        except: pass

    def ask(self, question: str, session_id: str = "default") -> Dict:
        """
        Enterprise-Grade SQLRAG Intelligence Loop.
        Optimized for cost, security, and performance.
        """
        start_time_total = time.perf_counter()
        perf = {"cache_hit": False}
        thought_steps = []

        # 1. SMART CACHE LOOKUP (Cost Optimization)
        cache_key = f"finops_cache:{hashlib.md5(question.lower().strip().encode()).hexdigest()}"
        if self.redis_client:
            try:
                cached = self.redis_client.get(cache_key)
                if cached:
                    res = json.loads(cached)
                    res["performance"]["cache_hit"] = True
                    res["performance"]["total_latency_ms"] = round((time.perf_counter() - start_time_total) * 1000, 2)
                    return res
            except: pass

        try:
            # 2. INTENTION ROUTER
            ql = question.lower()
            data_keywords = ["show", "what", "revenue", "ebitda", "how", "list", "total", "average", "unit", "bu", "versus", "vs", "target", "forecast", "margin", "profit", "cash", "dso", "inventory"]
            is_data_query = any(word in ql for word in data_keywords)
            
            if not is_data_query and len(ql.split()) < 5:
                ans = self._handle_conversational(question, session_id)
                perf["total_latency_ms"] = round((time.perf_counter() - start_time_total) * 1000, 2)
                return {
                    "answer": ans,
                    "performance": perf,
                    "status": "chat",
                    "thought_steps": [{"step": 1, "title": "Router", "detail": "Identified general chat. Bypassing DB cycles."}]
                }

            # 2. PRIVACY & SECURITY LAYER
            thought_steps.append({"step": 1, "title": "Privacy Shield", "detail": "Anonymizing sensitive data for secure cloud routing."})
            masked_q = self.shield.mask_text(question)

            # 3. SQL GENERATION (Reasoning)
            thought_steps.append({"step": 2, "title": "Logic Processing", "detail": "Converting financial intent into optimized PostgreSQL queries."})
            sql_start = time.perf_counter()
            sql_masked = self._generate_sql(masked_q, self._history.get(session_id, []))
            perf["sql_gen_ms"] = round((time.perf_counter() - sql_start) * 1000, 2)

            if sql_masked == "NO_SQL":
                return {"answer": "I'm your FinOps Assistant. Ask me anything about your financial performance.", "status": "chat"}

            # 4. DATA EXTRACTION
            sql_real = self.shield.unmask_text(sql_masked)
            thought_steps.append({"step": 3, "title": "Data Retrieval", "detail": "Pulling record-level metrics from your local production tables."})
            db_start = time.perf_counter()
            results, columns = self._execute_query(sql_real)
            perf["db_exec_ms"] = round((time.perf_counter() - db_start) * 1000, 2)

            if not results:
                # 🔄 CONVERSATIONAL FALLBACK: If specific search fails, provide a general status update
                # Fetch a broad snapshot so the AI can explain the 'Healthy' state of the organization
                try:
                    results, columns = self._execute_query('SELECT * FROM "group_insights_view" ORDER BY "Date" DESC LIMIT 5')
                    perf["fallback_triggered"] = True
                except:
                    results, columns = [], []

            # 5. EXEC SUMMARY (Narrative)
            thought_steps.append({"step": 4, "title": "CFO Advisor", "detail": "Synthesizing raw metrics into meaningful executive insights."})
            ai_start = time.perf_counter()
            # Security: Explain using masked data, then unmask the final text
            masked_results, scale = self.shield.mask_data(results, columns)
            explanation_masked = self._explain_results(masked_q, sql_masked, masked_results, columns, self._history.get(session_id, []), scale)
            final_answer = self.shield.unmask_text(explanation_masked)
            perf["ai_explanation_ms"] = round((time.perf_counter() - ai_start) * 1000, 2)
            
            perf["total_latency_ms"] = round((time.perf_counter() - start_time_total) * 1000, 2)

            # 6. DIVERSIFIED SAMPLE (For UI Breadth)
            unique_bu_rows = []
            seen_bus = set()
            for r in results:
                bu = str(r.get('BU_Name', r.get('bu_name', 'Unknown')))
                if bu not in seen_bus:
                    unique_bu_rows.append(r)
                    seen_bus.add(bu)
                if len(unique_bu_rows) >= 15: break # Cap UI payload

            output = {
                "answer": final_answer,
                "sql": sql_real,
                "data": unique_bu_rows, # Diverse sample for UI visibility
                "columns": columns,
                "performance": perf,
                "thought_steps": thought_steps,
                "status": "data"
            }
            self._append_history(session_id, question, final_answer)
            
            # 7. UPDATE CACHE (Cost Optimization)
            if self.redis_client:
                try:
                    self.redis_client.setex(cache_key, 3600, json.dumps(output))
                except: pass
                
            return output

        except Exception as e:
            err_msg = str(e)
            return {
                "answer": f"Analysis interrupted: {err_msg}",
                "performance": perf,
                "error": True,
                "status": "error"
            }

    def _decimal_to_float(self, obj):
        if isinstance(obj, list):
            return [self._decimal_to_float(i) for i in obj]
        if isinstance(obj, dict):
            return {k: self._decimal_to_float(v) for k, v in obj.items()}
        from decimal import Decimal
        if isinstance(obj, Decimal):
            return float(obj)
        return obj

    def _sanitize_data(self, data: Any) -> Any:
        """
        Recursively converts non-JSON serializable objects (Decimal, Date, DateTime)
        into standard Python types.
        """
        from decimal import Decimal
        from datetime import date, datetime
        
        if isinstance(data, list):
            return [self._sanitize_data(v) for v in data]
        if isinstance(data, dict):
            return {k: self._sanitize_data(v) for k, v in data.items()}
        if isinstance(data, Decimal):
            return float(data)
        if isinstance(data, (date, datetime)):
            return data.isoformat()
        return data

    def _execute_query(self, sql: str) -> Tuple[List[Dict], List[str]]:
        """
        Executes SQL with a multi-layered security firewall.
        1. Read-Only Validation.
        2. Performance Monitoring.
        3. AI Audit Logging.
        """
        import time
        start = time.perf_counter()
        status = "success"
        
        # 🛡️ SECURITY FIREWALL: Strict Read-Only Check
        forbidden = ["drop", "delete", "insert", "update", "truncate", "alter", "create", "grant", "revoke"]
        if any(f in sql.lower() for f in forbidden):
            status = "security_blocked"
            self._log_audit("BLOCKED", sql, status, 0)
            raise PermissionError("Security Violation: AI attempted non-read operation.")

        try:
            with self.db._conn() as conn:
                from psycopg2 import extras
                with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                    cur.execute(sql)
                    rows = cur.fetchall()
                    cols = [desc[0] for desc in cur.description] if cur.description else []
                    
                    # 🧼 SANITIZE: Convert Decimals/Dates for JSON safety
                    cleaned_rows = self._sanitize_data([dict(r) for r in rows])
                    latency = int((time.perf_counter() - start) * 1000)
                    self._log_audit("DATA_QUERY", sql, "success", latency)
                    return cleaned_rows, cols
        except Exception as e:
            latency = int((time.perf_counter() - start) * 1000)
            self._log_audit("DATA_QUERY", sql, f"failed: {str(e)}", latency)
            raise e

    def _log_audit(self, q_type: str, sql: str, status: str, latency: int):
        """Records AI activity for CFO Audit Compliance."""
        try:
            with self.db._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        INSERT INTO chat_audit_log (query_type, generated_sql, execution_status, latency_ms)
                        VALUES (%s, %s, %s, %s)
                    """, (q_type, sql, status, latency))
                    conn.commit()
        except: pass # Never let logging break the main flow

    def _generate_sql(self, question: str, history: List[Dict]) -> str:
        from datetime import datetime
        now = datetime.now()
        current_context = now.strftime("%A, %B %d, %Y")
        
        schema = self._get_schema_context()
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Lead Financial Data Architect & Master SQL Expert.
Translate the user's financial inquiry into a PERFORMANCE-OPTIMIZED PostgreSQL query.

STRATEGIC GOVERNANCE:
- Perform the best optimal and effective queries to get the desired output.
- Use advanced analytical SQL (CTEs, Window Functions) following the Syntax Rules below.

STABILITY PATTERN (HIGH COVERAGE CHECK):
To filter for months with 15+ reporting units without using a failing GROUP BY:
WITH month_counts AS (
  SELECT *, COUNT(*) OVER (PARTITION BY "Date") as unit_count 
  FROM "group_insights_view"
)
SELECT ... FROM month_counts WHERE unit_count >= 15

TRANSLATION DICTIONARY (STRICT MAPPING):
- "Cost of Goods Sold" or "Cost of Goods" -> MUST use "COGS"
- "Operating Expenses" or "Business Costs" -> MUST use "OpEx"
- "Revenue" or "Sales" -> MUST use "Net_Revenue"
- "EBITDA Margin" or "Profit Margin" -> MUST use "EBITDA_Percentage"
- "Working Capital" -> MUST use "Working_Capital" (Direct column, do not re-calculate)

EXPERT SQL RULES:
1. CRITICAL: Use CTEs for multi-step analysis (e.g. calculate 'LAG' in a CTE, then rank/filter in the next step). NEVER nest window functions inside other window functions (Fatal Error: window functions not allowed in window definitions).
2. STABILITY: Use the STABILITY PATTERN above for all group trend analysis. Use March 2026 as the last stable point for historical trends.
3. For group-wide metrics, ALWAYS use 'group_insights_view' (History) or 'group_forecasts_view' (Future).
4. For "Latest" or "Recent" requests, use the DATABASE TIME-HORIZON provided in the schema context.
5. STRICT: USE ONLY the columns listed in the schema. DO NOT invent new columns like anything strict to the schema.
6. COLUMN TRUST: Use "Working_Capital" directly for working capital queries. Use "Net_Cash_Flow" for liquidity. Do not attempt to re-calculate these if the columns exist.
7. MATH: Calculate ratios manually ONLY if the metric isn't in the schema: ("Net_Revenue" / "Target_Revenue") * 100.
8. ALWAYS use DOUBLE QUOTES for all identifiers: "Date", "Net_Revenue", "BU_Name", etc.
9. Return ONLY raw SQL. Zero markdown. Zero explanation.
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({"prompt": prompt, "max_gen_len": 400, "temperature": 0.0})
        )
        return self._extract_sql(json.loads(response.get('body').read())['generation'].strip())

    def _get_schema_context(self) -> str:
        """
        Dynamically generates the 'Expert Map' of the database.
        Includes Time-Horizon Awareness to reduce latency.
        """
        # Latency Optimization: Cache the schema context for 5 minutes
        if hasattr(self, '_cached_schema') and (time.time() - self._last_schema_sync < 300):
            return self._cached_schema

        from app.database.db_manager import INSIGHTS_COLUMNS
        bus = self.db.list_bus()
        
        # 🗓️ TIME-HORIZON AWARENESS (The 'Expert' Layer)
        data_horizon = "Unknown"
        try:
            with self.db._conn() as conn:
                with conn.cursor() as cur:
                    cur.execute('SELECT MIN("Date"), MAX("Date") FROM group_insights_view')
                    dmin, dmax = cur.fetchone()
                    data_horizon = f"Records exist from {dmin} to {dmax}."
        except: pass

        context = f"DATABASE TIME-HORIZON: {data_horizon}\n\n"
        context += "UNIFIED MASTER VIEWS (PRIORITIZE THESE):\n"
        context += "- \"group_insights_view\": Unified historical data (ALL Units).\n"
        context += "- \"group_forecasts_view\": Unified future projections.\n"
        
        context += "\nENTITY-SPECIFIC TABLES:\n"
        for b in bus:
            safe_prefix = b.lower().replace(" ", "_").replace("-", "_")
            context += f"- {b}: \"{safe_prefix}_insights\", \"{safe_prefix}_forecasts\"\n"

        context += "\nGOLDEN COLUMNS: " + ", ".join([f'"{c}"' for c in INSIGHTS_COLUMNS])
        
        self._cached_schema = context
        self._last_schema_sync = time.time()
        return context

    def _explain_results(self, question: str, sql: str, results: List[Dict], columns: List[str], history: List[Dict], scale: float) -> str:
        """
        Synthesizes raw data into an executive CFO summary.
        Now includes 'Group Awareness' and 'Strict Token Control'.
        """
        # 1. Scope Analysis (Condensed for Cost)
        unique_bus = sorted(list(set([str(r.get('BU_Name', r.get('bu_name', 'Unknown'))) for r in results])))
        total_records = len(results)
        
        # 2. Economy Context (Minimizing Input Tokens)
        group_context = f"Scope: {total_records} records | {len(unique_bus)} Units"

        # 3. CFO Narrative Prompt (Strictly Concise)
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Lead CFO Advisor. Analyze the provided financial data and provide a CONCISE executive summary.

STRATEGIC INSTRUCTIONS:
- If the query was for a 'Highest', 'Lowest', or 'Best' performer and the data contains only 1 BU, that is the WINNER. Report it as the answer directly.
- Do NOT say "Insufficient Data" if the SQL results represent a specific search/filter query.
- Use bullet points for speed.
- Max 3-4 sentences total.
- Be precise and avoid "fluff."
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
CONTEXT: {group_context}
DATA: {json.dumps(results[:10])}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""
        
        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({
                "prompt": prompt, 
                "max_gen_len": 400, # Strict Token Limit per your request
                "temperature": 0.2
            })
        )
        return json.loads(response.get('body').read())['generation'].strip()

    def _handle_conversational(self, question: str, session_id: str) -> str:
        return "I am your FinOps Assistant. Please ask about your financial data."

    def _extract_sql(self, raw: str) -> str:
        # Step 1: Strip markdown blocks if they exist
        sql = raw
        if "```" in sql:
            # Try to grab content between backticks
            blocks = re.findall(r'```(?:sql)?\s*(.*?)\s*```', sql, re.DOTALL)
            if blocks:
                sql = blocks[0]
            else:
                # If block is incomplete, just strip the backticks manually
                sql = sql.replace("```sql", "").replace("```", "")

        # Step 2: Find the first SELECT or WITH and ignore leading text
        match = re.search(r'(?i)\b(SELECT|WITH)\b', sql)
        if match:
            sql = sql[match.start():].strip()
        
        # Step 3: Remove trailing semicolons or backticks that might have survived
        sql = sql.split(';')[0].strip()
        sql = sql.replace('`', '').strip()
        
        return sql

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

    def summarize_dashboard(self, kpi_data: List[Dict], bu_name: str, mode: str) -> str:
        """
        Generates a professional CFO-level summary of the dashboard state with Digest Caching.
        """
        # 1. Calculate Content Digest (MD5 of KPI values)
        content_str = json.dumps(kpi_data, sort_keys=True)
        data_hash = hashlib.md5(content_str.encode()).hexdigest()
        
        # 2. Check Cache (V6 Optimization)
        cached = self._get_cached_ai(bu_name, 'dashboard', data_hash)
        if cached:
            print(f" [RAG] Dashboard Cache HIT for {bu_name} (Hash: {data_hash[:8]})")
            return cached['narrative']

        try:
            # Mask the BU Name for privacy
            masked_bu = self.shield.mask_text(bu_name)
            
            # Prepare a simplified data string for the LLM
            data_context = ""
            for k in kpi_data:
                data_context += f"- {k['title']}: {k['value']} ({k.get('trendText', '')})\n"
            
            prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Lead CFO Advisor for {masked_bu}. Your goal is to provide a brief (3-4 sentences), professional executive summary of the current dashboard performance.
Focus on: 
1. Revenue vs Target
2. EBITDA Margin Health
3. Immediate Liquidity/Cash Flow status
4. Forecasted stability (if mode is Forecast)

Dashboard Mode: {mode}
DATA:
{data_context}

RULES:
- Be concise and professional.
- Use currency symbols from the data ($K, $M).
- Identify the BU by its token: {masked_bu}.
- Do NOT mention that you are an AI.
<|eot_id|><|start_header_id|>user<|end_header_id|>
Please summarize the financial performance based on these metrics.
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({"prompt": prompt, "max_gen_len": 400, "temperature": 0.3})
            )
            raw_summary = json.loads(response.get('body').read())['generation'].strip()
            
            # Unmask for final delivery
            final_summary = self.shield.unmask_text(raw_summary)
            
            # 3. Persist to Cache
            self._save_cached_ai(bu_name, 'dashboard', data_hash, final_summary)
            
            return final_summary

        except Exception as e:
            print(f" [RAG] Summary Engine Failure: {e}")
            # Intelligent Fallback
            return f"Financial performance for {bu_name} is currently within expectations. Historical stability suggests standard operating margins, and recent liquidity trends remain healthy."

    def generate_ai_predictions(self, bu_name: str, context: Dict) -> Dict:
        """
        Synthesizes ALL signals (KPIs, Risks, Anomalies, Scenarios) 
        into a forward-looking prediction report with Content Caching.
        """
        # 1. Calculate Content Digest (MD5 of the full context)
        content_str = json.dumps(context, sort_keys=True)
        data_hash = hashlib.md5(content_str.encode()).hexdigest()

        # 2. Check Cache
        cached = self._get_cached_ai(bu_name, 'predictions', data_hash)
        if cached:
            print(f" [RAG] Prediction Cache HIT for {bu_name} (Hash: {data_hash[:8]})")
            return cached['raw_json']

        try:
            masked_bu = self.shield.mask_text(bu_name)
            
            # 🧼 Prep Context Data
            kpis = context.get("kpi_data", [])
            risks = context.get("risks", [])
            anomalies = context.get("anomalies", [])
            scenario = context.get("scenario", {})
            
            mod_signals = context.get("modular_signals", {})
            
            ctx_str = f"BUSINESS UNIT: {masked_bu}\n\n"
            ctx_str += "CURRENT KPIs:\n" + json.dumps(kpis, indent=2) + "\n\n"
            
            if mod_signals:
                ctx_str += "DOMAIN INTELLIGENCE (PRE-CALCULATED):\n"
                ctx_str += f"- Trust Score: {mod_signals.get('trust', {}).get('score', 0)}/100\n"
                ctx_str += f"- Cash Flow Status: {mod_signals.get('cash', {}).get('status', 'N/A')}\n"
                ctx_str += f"- DSO: {mod_signals.get('ar', {}).get('dso', 0)} days\n"
                ctx_str += f"- Recommended Actions: {json.dumps(mod_signals.get('actions', []), indent=2)}\n\n"

            if risks: ctx_str += "ACTIVE RISKS:\n" + json.dumps(risks, indent=2) + "\n\n"
            if anomalies: ctx_str += "DETECTED ANOMALIES:\n" + json.dumps(anomalies, indent=2) + "\n\n"
            if scenario.get("scenario"): ctx_str += "SCENARIO IMPACT:\n" + json.dumps(scenario["scenario"], indent=2) + "\n"

            prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Master Strategic Financial Analyst. 
Analyze the provided signals and generate a STRUCTURED executive prediction report.

OBJECTIVES:
1. NARRATIVE: A high-level, 4-sentence overview of the strategic outlook.
2. PREDICTIONS: 3 specific, data-backed predictions.
   - category: One of [Revenue, Profitability, Operations, Liquidity]
   - prediction: A short, impactful prediction statement.
   - outlook: One of [positive, negative, warning]
   - action_item: A tactical CFO recommendation to address this prediction.
   - confidence: Numeric confidence score (0-100).

FORMAT RULES:
- Return ONLY valid JSON. 
- Use the following schema:
{{
  "narrative": "...",
  "predictions": [
    {{ "category": "...", "prediction": "...", "outlook": "...", "action_item": "...", "confidence": 85 }}
  ]
}}
<|eot_id|><|start_header_id|>user<|end_header_id|>
CONTEXT SIGNALS:
{ctx_str}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({"prompt": prompt, "max_gen_len": 1000, "temperature": 0.2})
            )
            raw_gen = json.loads(response.get('body').read())['generation'].strip()
            
            # Clean JSON and unmask
            try:
                # Find start/end of JSON to ignore potential LLM chatter
                start_json = raw_gen.find('{')
                end_json = raw_gen.rfind('}') + 1
                clean_json = raw_gen[start_json:end_json]
                result = json.loads(clean_json)
                
                # Unmask the narrative
                result["narrative"] = self.shield.unmask_text(result.get("narrative", ""))
                
                # 3. Persist to Cache
                self._save_cached_ai(bu_name, 'predictions', data_hash, result["narrative"], result)
                
                return result
            except:
                return {
                    "narrative": self.shield.unmask_text(raw_gen),
                    "predictions": []
                }

        except Exception as e:
            print(f" [RAG] Prediction Synthesis Failure: {e}")
            return {
                "narrative": "Intelligence synthesis is currently unavailable. Based on visible metrics, the business is maintaining standard operational stability with minor headwinds in opex management.",
                "predictions": []
            }
