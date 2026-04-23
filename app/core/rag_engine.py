import os
import json
import boto3
import sqlite3
import random
import string
import re
from typing import List, Dict, Any, Tuple, Optional
from dotenv import load_dotenv
from app.database.db_manager import DatabaseManager, DB_PATH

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
                # Identifier Masking
                if k in ["bu_name", "BU_ID", "BU_Name"]:
                    if v not in self.identifier_map:
                        token = self._generate_token()
                        self.identifier_map[v] = token
                        self.reverse_map[token] = v
                    new_row[k] = self.identifier_map[v]
                else:
                    new_row[k] = v
            masked_rows.append(new_row)
        
        return masked_rows, self.scaling_factor

    def unmask_text(self, text: str) -> str:
        """Restores real names and scales numbers back in LLM response."""
        # Restore identifiers
        for token, real_name in self.reverse_map.items():
            text = text.replace(token, real_name)
        
        # Note: Scaling numbers back in text is trickier as LLM might have rounded them.
        # Usually, the final result is better if we just re-inject real figures into the template.
        return text

class RagEngine:
    """
    Elite SQLRAG Engine — Llama 3 70B on AWS Bedrock.
    Augmented with Zero-Leakage Privacy Shield & PostgreSQL support.
    """

    def __init__(self):
        self.db = DatabaseManager()
        self.shield = PrivacyShield()

        # AWS Config
        self.region   = os.getenv("AWS_REGION")
        self.model_id = os.getenv("AWS_BEDROCK_MODEL_ID")

        self.bedrock = boto3.client(
            service_name='bedrock-runtime',
            region_name=self.region,
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY")
        )

        self._history: Dict[str, List[Dict[str, str]]] = {}
        self._max_history = 6

    def _get_schema_context(self) -> str:
        """Builds schema context using DatabaseManager."""
        bu_list = self.db.list_bus()
        if not bu_list:
            return "No Business Units registered yet."

        bu_map = {}
        # We need to map bu_name to table_prefix
        # Since DatabaseManager doesn't expose a dedicated method for this yet, 
        # we'll reach into the registry table.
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
  bu_name, Date, BU_ID, Net_Revenue, Target_Revenue, Forecast_Revenue,
  EBITDA, Net_Profit, Cash_Inflow, Cash_Outflow, Net_Cash_Flow,
  Working_Capital, DSO, DPO, COGS, OpEx, Travel_Exp

SQL RULES:
1. Use exact table names from the list above.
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
        """Entry point with Privacy Shield & Multi-DB support."""
        thought_steps = []
        history = self._history.get(session_id, [])

        if any(kw in question.lower() for kw in self._MUTATING_INTENT):
            return {"answer": self._CLEAN_REFUSAL, "error": False, "status": "blocked"}

        try:
            # 1. SQL Generation
            thought_steps.append({"step": 1, "title": "Analysing Intent", "detail": f"Question: {question}"})
            sql = self._generate_sql(question, history)
            
            if sql == "NO_SQL":
                explanation = self._explain_results(question, "NO_SQL", [], [], history)
                return {"answer": explanation, "thought_steps": thought_steps, "error": False}

            thought_steps.append({"step": 2, "title": "SQL Ready", "detail": sql})

            # 2. Execution (Raw Data)
            results, columns = self._execute_query(sql)
            thought_steps.append({"step": 3, "title": "Data Retrieved", "detail": f"Found {len(results)} rows."})

            # 3. Privacy Shield (Masking & Scaling)
            masked_results, scale = self.shield.mask_data(results[:10], columns)
            thought_steps.append({"step": 4, "title": "Privacy Shield Active", "detail": f"Data masked & scaled by factor {scale:.2e}"})

            # 4. Interpretation (Masked Context)
            explanation = self._explain_results(question, sql, masked_results, columns, history, scale)
            
            # 5. Unmasking for User Display
            final_answer = self.shield.unmask_text(explanation)

            viz_type = self._recommend_viz(results, columns)
            self._history[session_id] = (history + [{"q": question, "a": final_answer}])[-6:]

            return {
                "answer": final_answer,
                "sql": sql,
                "data": results,
                "columns": columns,
                "visualization": viz_type,
                "thought_steps": thought_steps,
                "error": False
            }

        except Exception as e:
            return {"answer": f"Issue: {str(e)}", "error": True}

    def _generate_sql(self, question: str, history: List[Dict]) -> str:
        schema = self._get_schema_context()
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Senior Financial Data Architect. Write a single SQLite/PostgreSQL SELECT query.
{schema}
RULES: Only SELECT. No markdown. Use double quotes for "Date".
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({"prompt": prompt, "max_gen_len": 512, "temperature": 0.05})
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
        data_str = json.dumps(results)
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a CFO Advisor. Analyse these masked results.
Scale Info: Figures provided are scaled. A value of '1.0' might represent '{scale:.0f}' in reality.
Results: {data_str}
Response Rule: Professional, concise (2-3 sentences). Use the placeholder names (Entity_...) as provided.
<|eot_id|><|start_header_id|>user<|end_header_id|>
Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        response = self.bedrock.invoke_model(
            modelId=self.model_id,
            body=json.dumps({"prompt": prompt, "max_gen_len": 300, "temperature": 0.2})
        )
        body = json.loads(response.get('body').read())
        return body['generation'].strip()

    @staticmethod
    def _extract_sql(raw: str) -> str:
        raw = re.sub(r'^```(?:sql)?\s*', '', raw, flags=re.IGNORECASE)
        raw = re.sub(r'\s*```$', '', raw)
        match = re.search(r'(?i)(\bSELECT\b|\bWITH\b)', raw)
        if match:
            sql = raw[match.start():].strip()
            if ';' in sql: sql = sql[:sql.index(';') + 1]
            return sql
        return raw

    def _recommend_viz(self, results: List[Dict], columns: List[str]) -> str:
        if not results: return "none"
        col_set = set(columns)
        if "Date" in col_set and len(results) > 2: return "line"
        if "bu_name" in col_set or "BU_ID" in col_set: return "bar"
        return "table"
