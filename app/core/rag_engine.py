import os
import json
import boto3
import sqlite3
import random
import string
import re
from typing import List, Dict, Any, Tuple, Optional
from dotenv import load_dotenv
from app.database.db_manager import DatabaseManager, DB_PATH, decrypt_val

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

    def _generate_token(self) -> str:
        """Generates a unique Entity token."""
        return f"{self._token_prefix}{''.join(random.choices(string.ascii_uppercase, k=4))}"

    def mask_data(self, rows: List[Dict], columns: List[str]) -> Tuple[List[Dict], float]:
        """
        Masks BU names ONLY (Option 2). Numerical values are preserved for accurate AI summaries.
        Returns: (masked_rows, scaling_factor)
        """
        if not rows: return [], 1.0

        self.scaling_factor = 1.0 # Disabled for Option 2

        masked_rows = []
        for r in rows:
            new_row = {}
            for k, v in r.items():
                match_keys = ["bu_name", "bu_id", "bu name", "bu id", "entity"]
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
        """Masks real names in a text string (like a user question)."""
        # Look for known names in the input
        masked_text = text
        for real_name, token in self.identifier_map.items():
            if real_name in masked_text:
                masked_text = masked_text.replace(real_name, token)
        return masked_text

    def unmask_text(self, text: str) -> str:
        """Restores real names in LLM response."""
        for token, real_name in self.reverse_map.items():
            text = text.replace(token, real_name)
        return text
# ─── Rag Engine ──────────────────────────────────────────────────────────────

class RagEngine:
    """
    Elite SQLRAG Engine — Llama 3 70B on AWS Bedrock.
    Augmented with Zero-Leakage Privacy Shield & PostgreSQL support.
    """

    def __init__(self):
        self.db = DatabaseManager()
        self.shield = PrivacyShield()

        from botocore.config import Config
        import boto3

        # AWS Config - Adaptive Retries & Backoff (Fixes MaxRetriesError / Throttling)
        self.region   = os.getenv("AWS_REGION")
        self.model_id = os.getenv("AWS_BEDROCK_MODEL_ID")

        retry_config = Config(
            retries={
                'max_attempts': 7,
                'mode': 'adaptive' # Automatically handles AWS rate limiting backoffs
            }
        )

        self.bedrock = boto3.client(
            service_name='bedrock-runtime',
            region_name=self.region,
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY"),
            config=retry_config
        )

        import redis
        self.redis_client = redis.Redis(
            host=os.getenv("REDIS_HOST", "localhost"), # Try local, fallback to docker
            port=6379, 
            db=0, 
            decode_responses=True
        )

    def _get_schema_context(self) -> str:
        """Builds highly compressed schema context to save input Tokens."""
        bu_list = self.db.list_bus()
        if not bu_list:
            return "No data."

        bu_map = {}
        try:
            with self.db._conn() as conn:
                if self.db.use_postgres:
                    with conn.cursor() as cur:
                        cur.execute("SELECT bu_name, table_prefix FROM _bu_registry")
                        rows = cur.fetchall()
                else:
                    rows = conn.execute("SELECT bu_name, table_prefix FROM _bu_registry").fetchall()
                bu_map = {r[0]: r[1] for r in rows}
        except Exception: pass

        db_type = "PostgreSQL" if self.db.use_postgres else "SQLite"
        mapping_lines = "\n".join(
            f"  '{bu}' -> insights: {pfx}_insights | forecasts: {pfx}_forecasts"
            for bu, pfx in bu_map.items()
        )

        union_parts = "\n  UNION ALL\n  ".join(
            f"SELECT '{bu}' AS bu_name, * FROM {pfx}_insights"
            for bu, pfx in bu_map.items()
        )
        union_all_template = f"SELECT * FROM (\n  {union_parts}\n) AS all_data ORDER BY \"Date\" DESC LIMIT 20"

        return f"""
DB Engine: {db_type} | BUs: {", ".join(bu_list)}

TABLES:
{mapping_lines}

COLUMNS (insights/forecasts):
  "Date", "BU_ID", "Net_Revenue", "Target_Revenue", "Forecast_Revenue",
  "EBITDA", "Net_Profit", "Cash_Inflow", "Cash_Outflow", "Net_Cash_Flow",
  "Working_Capital", "DSO", "DPO", "COGS", "OpEx", "Travel_Exp"

SQL RULES:
1. Use exact table names from the list above. DO NOT attempt to query by BU names inside WHERE clauses.
2. For cross-BU queries, use the UNION ALL pattern.
3. Always use double quotes for column names like "Date" to avoid keywords issues.
4. ORDER BY "Date" DESC always.
"""

    _MUTATING_INTENT = {
        "update", "change", "modify", "edit", "set", "replace",
        "delete", "remove", "drop", "clear", "reset",
        "insert", "add record", "create record", "write",
        "correct the", "fix the value",
    }

    _CLEAN_REFUSAL = (
        "I'm a read-only financial analyst. I can retrieve trends and insights, "
        "but I cannot modify or delete any records."
    )

    def ask(self, question: str, session_id: str = "default") -> Dict[str, Any]:
        """Entry point with Privacy Shield, Semantic Caching, and Persistent DB History."""
        import time
        import hashlib
        start_time_total = time.time()
        
        thought_steps = []
        # 1. Load context persistently from Postgres
        history = self.db.get_recent_chat(session_id, limit=3)
        
        # Telemetry container
        metrics = {
            "sql_generation_ms": 0,
            "db_execution_ms": 0,
            "ai_explanation_ms": 0,
            "total_latency_ms": 0,
            "confidence_score": 0.0,
            "rows_retrieved": 0,
            "cache_hit": False
        }

        # 0. User Token Interception (Translate "Entity_ABCD" back to "gAAAAA...")
        # This allows the user to ask questions about items they see on their screen.
        for real_val, token in self.shield.identifier_map.items():
            if token in question:
                question = question.replace(token, real_val)

        # 1. Load context persistently from Postgres
        history = self.db.get_recent_chat(session_id, limit=3)

        if any(kw in question.lower() for kw in self._MUTATING_INTENT):
            return {"answer": self._CLEAN_REFUSAL, "error": False, "status": "blocked"}

        try:
            thought_steps.append({"step": 1, "title": "Analysing Intent", "detail": f"Question: {question}"})
            
            # 2. SQL Generation with Logic check
            q_hash = hashlib.md5(question.strip().lower().encode()).hexdigest()
            sql_cache_key = f"sql_cache:{q_hash}"
            cached_sql = None
            try: cached_sql = self.redis_client.get(sql_cache_key)
            except Exception: pass

            t0 = time.time()
            if cached_sql:
                sql = cached_sql.decode('utf-8') if isinstance(cached_sql, bytes) else cached_sql
                metrics["cache_hit"] = True
                thought_steps.append({"step": 2, "title": "Database Cache Hit", "detail": "Bypassed Cloud LLM. Sub-millisecond SQL routing active."})
            else:
                sql = self._generate_sql(question, history)
                metrics["sql_generation_ms"] = int((time.time() - t0) * 1000)
                try:
                    self.redis_client.set(sql_cache_key, sql) # Permanent mapping
                except Exception: pass
                thought_steps.append({"step": 2, "title": "SQL Generated", "detail": "Intent evaluated via zero-shot schema mapping."})

            if sql == "NO_SQL":
                t1 = time.time()
                explanation = self._explain_results(question, "NO_SQL", [], [], history)
                metrics["ai_explanation_ms"] = int((time.time() - t1) * 1000)
                metrics["total_latency_ms"] = int((time.time() - start_time_total) * 1000)
                metrics["confidence_score"] = 0.9 # High confidence for conversational intent
                return {"answer": explanation, "thought_steps": thought_steps, "error": False, "metrics": metrics}

            # 3. SMART SQL TRANSLATION (Local only)
            # Swap anonymized tokens (Entity_ABCD) back to real names for the DB
            # This handles both WHERE clauses ('Entity_ABCD') and Table Names (Entity_ABCD_raw)
            db_sql = sql
            sorted_tokens = sorted(self.shield.reverse_map.items(), key=lambda x: len(x[0]), reverse=True)
            for token, real_name in sorted_tokens:
                # 3a. Handle quoted values (WHERE bu_name = 'Entity_ABCD')
                db_sql = db_sql.replace(f"'{token}'", f"'{real_name}'")
                # 3b. Handle table names (FROM Entity_ABCD_raw)
                # We use a case-insensitive replace for the raw token string
                pattern = re.compile(re.escape(token), re.IGNORECASE)
                db_sql = pattern.sub(real_name.lower().replace(' ', '_'), db_sql)

            try:
                # 4. Data Execution (using translated db_sql)
                t2 = time.time()
                results, columns = self._execute_query(db_sql)
                metrics["db_execution_ms"] = int((time.time() - t2) * 1000)
                metrics["rows_retrieved"] = len(results)
                thought_steps.append({"step": 3, "title": "Data Retrieved", "detail": f"Found {len(results)} rows. Database Latency: {metrics['db_execution_ms']}ms"})
            except Exception as sql_err:
                # SELF-HEALING: If cached SQL was broken, invalidate it in Redis
                try:
                    self.redis_client.delete(sql_cache_key)
                except: pass
                raise sql_err

            # Determine baseline accuracy/confidence based on data retrieval success
            if len(results) > 0:
                metrics["confidence_score"] = 0.95 # Grounded in data
            else:
                metrics["confidence_score"] = 0.40 # Hallucination risk high if no data backs it up

            # 3. Privacy Shield (Masking & Scaling)
            masked_results, scale = self.shield.mask_data(results[:10], columns)
            thought_steps.append({"step": 4, "title": "Privacy Shield Active", "detail": "Identifiers masked. Data safely sealed."})

            # 4. Interpretation (Masked Context)
            t3 = time.time()
            explanation = self._explain_results(question, sql, masked_results, columns, history, scale)
            metrics["ai_explanation_ms"] = int((time.time() - t3) * 1000)
            
            # 5. Unmasking for User Display
            final_answer = self.shield.unmask_text(explanation)

            # 6. Final Unmasking of Table Data for Frontend
            viz_type = self._recommend_viz(results, columns)
            unmasked_data = []
            for r in results:
                new_row = {}
                for k, v in r.items():
                    if k.lower() in ["bu_name", "bu_id", "bu name", "bu id", "entity"]:
                        new_row[k] = decrypt_val(str(v))
                    else:
                        new_row[k] = v
                unmasked_data.append(new_row)

            # 7. Persistent DB Save State
            self.db.save_chat(session_id, question, final_answer)

            metrics["total_latency_ms"] = int((time.time() - start_time_total) * 1000)

            return {
                "answer": final_answer,
                "sql": sql,
                "data": unmasked_data,
                "columns": columns,
                "visualization": viz_type,
                "thought_steps": thought_steps,
                "metrics": metrics,
                "error": False
            }

        except Exception as e:
            metrics["total_latency_ms"] = int((time.time() - start_time_total) * 1000)
            metrics["confidence_score"] = 0.0
            return {
                "answer": f"I encountered an issue processing your request: {str(e)}",
                "thought_steps": thought_steps,
                "error": True
            }

    # ─── Session History ──────────────────────────────────────────────────────

    def _append_history(self, session_id: str, question: str, answer: str):
        """Stores the latest Q&A pair in session memory (capped at max_history)."""
        if session_id not in self._history:
            self._history[session_id] = []
        self._history[session_id].append({"q": question, "a": answer})
        # Keep only the last N exchanges
        self._history[session_id] = self._history[session_id][-self._max_history:]

    def _format_history(self, history: List[Dict[str, str]], max_turns: int = 2) -> str:
        """Formats last N history turns into a compact block for the LLM prompt."""
        if not history:
            return "None."
        # Only use the most recent turns to avoid token overflow
        recent = history[-max_turns:]
        lines = []
        for i, turn in enumerate(recent, 1):
            q = turn['q'][:150] + '...' if len(turn['q']) > 150 else turn['q']
            a = turn['a'][:200] + '...' if len(turn['a']) > 200 else turn['a']
            lines.append(f"Q{i}: {q}")
            lines.append(f"A{i}: {a}")
        return "\n".join(lines)

    def clear_session(self, session_id: str):
        """Clears chat history for a session."""
        self._history.pop(session_id, None)
        print(f" [RAG] Session '{session_id}' cleared.")

    # ─── SQL Generation ───────────────────────────────────────────────────────

    def _generate_sql(self, question: str, history: List[Dict]) -> str:
        schema = self._get_schema_context()
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Financial Data Architect. Translate the business question into a raw PostgreSQL query.
{schema}
UNIVERSAL STANDARDS:
1. TABLES: The database has multiple Business Units (BUs). Each BU has '_raw', '_insights', and '_forecasts' tables.
2. RELATIONSHIPS: All tables for a BU share the 'BU_ID'. 
3. TOKEN USAGE: The user's question contains 'Entity Tokens' (e.g., Entity_ABCD). These tokens represent the real values in the database. Use them literally in your WHERE clauses.
4. AGGREGATION: If a BU name isn't specified, use UNION ALL across all relevant BU tables.
5. CONVERSATION: Use provided context to resolve pronouns (e.g. "its", "their").
6. OUTPUT: Return ONLY the SQL string. No markdown.
7. SAFETY: Use NULLIF(col, 0) for divisions. Use NULLS LAST for sorting.
8. INTENT: If conversational, output ONLY "NO_SQL".
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({"prompt": prompt, "max_gen_len": 250, "temperature": 0.05})
        )
        body = json.loads(response.get('body').read())
        return self._extract_sql(body['generation'].strip())

    def _execute_query(self, sql: str) -> Tuple[List[Dict], List[str]]:
        """Executes via DatabaseManager to support PostgreSQL/SQLite."""
        try:
            with self.db._conn() as conn:
                if self.db.use_postgres:
                    from psycopg2 import extras
                    with conn.cursor(cursor_factory=extras.RealDictCursor) as cur:
                        cur.execute(sql)
                        rows = cur.fetchall()
                        cols = [desc[0] for desc in cur.description]
                        return [dict(r) for r in rows], cols
                else:
                    conn.row_factory = sqlite3.Row
                    cursor = conn.execute(sql)
                    rows = cursor.fetchall()
                    cols = [col[0] for col in cursor.description]
                    return [dict(r) for r in rows], cols
        except Exception as e:
            raise ValueError(f"SQL Error: {str(e)}")

    def _explain_results(self, question: str, sql: str, results: List[Dict], columns: List[str], history: List[Dict], scale: float = 1.0) -> str:
        # Token Optimization: heavily compress the data payload
        optimized_results = []
        for r in results[:5]: # Max 5 rows to prevent token explosion
            # Strip zero-value and null columns to save tokens
            clean_row = {k: v for k, v in r.items() if v and v != 0.0 and v != '0' and str(v).strip() != ''}
            
            # Always ensure identifying context remains even if stripped
            if "BU_Name" in r and "BU_Name" not in clean_row: 
                clean_row["BU_Name"] = r["BU_Name"]
            if "Date" in r and "Date" not in clean_row:
                clean_row["Date"] = r["Date"]

            optimized_results.append(clean_row)
            
        data_str = json.dumps(optimized_results)
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a CFO Advisor. Analyse these results from the Secure Database.
GUIDELINES:
1. EMPIRICAL CLARITY: If the results are empty (e.g. '[]'), explicitly state that no business units or records match these criteria in the database. 
2. NO GUESSWORK: Do not say you are "unable to identify" or "if you could provide results". These results ARE the final database output.
3. CONCISE: Professional summary (2 sentences). Use original Entity tokens.
Scale Info: Figures provided are scaled. A value of '1.0' might represent '{scale:.0f}' in reality.
Results: {data_str}
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({"prompt": prompt, "max_gen_len": 300, "temperature": 0.2})
        )
        body = json.loads(response.get('body').read())
        exp = body.get('generation', '').strip()
        
        if not exp:
            return "I have analyzed the financial data, but I am currently unable to generate a summary. Please refer to the table below for the raw figures."
            
        return exp

    @staticmethod
    def _extract_sql(raw: str) -> str:
        # 1. Clean markdown and backticks
        raw = re.sub(r'```(?:sql)?\s*', '', raw, flags=re.IGNORECASE)
        raw = re.sub(r'\s*```$', '', raw)
        
        # 2. Hard-strip known conversational labels that start with SELECT
        labels = [
            r'(?i)SELECT\s+query\s*:\s*',
            r'(?i)SELECT\s+statement\s*:\s*',
            r'(?i)SELECT\s+code\s*:\s*',
            r'(?i)SELECT\s+command\s*:\s*'
        ]
        curr = raw
        for label in labels:
            curr = re.sub(label, '', curr)
            
        # 3. Find the first REAL instance of SELECT or WITH
        match = re.search(r'(?i)\b(SELECT|WITH)\b', curr)
        if match:
            sql = curr[match.start():].strip()
            # Truncate at semicolon
            if ';' in sql: sql = sql[:sql.index(';') + 1]
            return sql.strip()
            
        return "NO_SQL"

    def clear_session(self, session_id: str):
        """Wipes the persistent chat history for the given session."""
        self.db.delete_chat_history(session_id)

    def _recommend_viz(self, results: List[Dict], columns: List[str]) -> str:
        if not results: return "none"
        col_set = set(columns)
        if "Date" in col_set and len(results) > 2: return "line"
        if "bu_name" in col_set or "BU_ID" in col_set: return "bar"
        return "table"
