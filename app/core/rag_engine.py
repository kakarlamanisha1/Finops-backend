import os
import json
import boto3
import sqlite3
from typing import List, Dict, Any, Tuple
from dotenv import load_dotenv
from app.database.db_manager import DatabaseManager, DB_PATH

# Load environment variables from both possible .env locations
load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), '..', '..', '.env'))
load_dotenv(dotenv_path=os.path.join(os.path.dirname(__file__), '..', '.env'), override=False)


class RagEngine:
    """
    Elite SQLRAG Engine — Llama 3 70B on AWS Bedrock.
    Bridges Natural Language to Financial SQL with Chain of Thought transparency.
    """

    def __init__(self):
        self.db = DatabaseManager()

        # Read all config from environment — never hardcode credentials
        self.region   = os.getenv("AWS_REGION")
        self.model_id = os.getenv("AWS_BEDROCK_MODEL_ID")

        self.bedrock = boto3.client(
            service_name='bedrock-runtime',
            region_name=self.region,
            aws_access_key_id=os.getenv("AWS_ACCESS_KEY_ID"),
            aws_secret_access_key=os.getenv("AWS_SECRET_ACCESS_KEY")
        )

        # Session memory — keyed by session_id, stores last N exchanges
        self._history: Dict[str, List[Dict[str, str]]] = {}
        self._max_history = 6   # keep last 6 Q&A pairs per session

    # ─── Schema Context (Dynamic) ─────────────────────────────────────────────

    def _get_schema_context(self) -> str:
        """
        Builds schema using REAL table prefixes from _bu_registry.
        Injects a ready-made UNION ALL template so Llama never has to guess table names.
        """
        bu_map = {}
        try:
            with sqlite3.connect(DB_PATH) as conn:
                rows = conn.execute(
                    "SELECT bu_name, table_prefix FROM _bu_registry "
                    "WHERE LOWER(table_prefix) NOT IN ('zamil_general', 'finsight_general', 'global_ingestion') "
                    "ORDER BY bu_name"
                ).fetchall()
                bu_map = {r[0]: r[1] for r in rows}
        except Exception:
            pass  # empty DB on first run

        if not bu_map:
            return """
DATABASE: finops.db (SQLite)
No Business Units registered yet. Ask the user to ingest financial data first.
"""

        bu_list       = ", ".join(bu_map.keys())
        mapping_lines = "\n".join(
            f"  '{bu}' → insights: {pfx}_insights  |  forecasts: {pfx}_forecasts"
            for bu, pfx in bu_map.items()
        )

        # ── Build a ready-made UNION ALL across ALL BU insight tables ──────────
        # Llama MUST copy this template for cross-BU queries, adding WHERE/columns
        union_parts = "\n  UNION ALL\n  ".join(
            f"SELECT '{bu}' AS bu_name, * FROM {pfx}_insights"
            for bu, pfx in bu_map.items()
        )
        union_all_template = f"SELECT * FROM (\n  {union_parts}\n) ORDER BY Date DESC LIMIT 20"

        # ── Build a single-BU example for specific-BU queries ─────────────────
        first_bu, first_pfx = next(iter(bu_map.items()))
        single_bu_example = (
            f"-- Single BU example: to query '{first_bu}' only\n"
            f"SELECT Date, BU_ID, Net_Revenue, Target_Revenue FROM {first_pfx}_insights ORDER BY Date DESC LIMIT 12;"
        )

        return f"""
DB: finops.db (SQLite) | BUs: {bu_list}

TABLES (use exact names):
{mapping_lines}

KEY COLUMNS (every insights/forecasts table):
  bu_name, Date, BU_ID, Net_Revenue, Target_Revenue, Forecast_Revenue,
  EBITDA, Net_Profit, Cash_Inflow, Cash_Outflow, Net_Cash_Flow,
  Working_Capital, DSO, DPO, COGS, OpEx, Travel_Exp,
  Revenue_vs_Target_Percentage, Revenue_Growth_Percentage, Risk_Severity

=== UNION ALL TEMPLATE (use for cross-BU queries) ===
{union_all_template}

=== SINGLE-BU EXAMPLE ===
{single_bu_example}

RULE: multi-BU → UNION ALL template | single BU → query its table directly
"""


    # ─── Mutating Intent Guard ───────────────────────────────────────────────

    # Words in a question that signal the user wants to WRITE data.
    # Checked against the question BEFORE calling Llama — zero cost, zero risk.
    _MUTATING_INTENT = {
        "update", "change", "modify", "edit", "set", "replace",
        "delete", "remove", "drop", "clear", "reset",
        "insert", "add record", "create record", "write",
        "correct the", "fix the value",
    }

    _CLEAN_REFUSAL = (
        "I'm a read-only financial analyst. I can retrieve, compare, and summarise "
        "your financial data — but I cannot modify, add, or delete any records.\n\n"
        "Here are some things I can help you with instead:\n"
        "• Show revenue vs target across all BUs\n"
        "• Identify the BU with the lowest EBITDA this month\n"
        "• Analyse cash flow trends for a specific unit\n"
        "• Rank all BUs by profitability or growth"
    )

    def _has_mutating_intent(self, question: str) -> bool:
        """Returns True if the question is trying to write/modify data."""
        q_lower = question.lower()
        return any(kw in q_lower for kw in self._MUTATING_INTENT)

    # ─── Main Entry Point ─────────────────────────────────────────────────────

    def ask(self, question: str, session_id: str = "default") -> Dict[str, Any]:
        """
        Full SQLRAG pipeline with Chain of Thought + session memory.
        Returns: answer, sql, data, columns, visualization, thought_steps
        """
        thought_steps = []
        history = self._history.get(session_id, [])

        # ── Guard: Refuse mutating requests immediately — no LLM call needed ──
        if self._has_mutating_intent(question):
            thought_steps.append({
                "step": 1, "title": "Intent Detected",
                "detail": "Mutating intent identified. Request blocked before SQL generation."
            })
            return {
                "answer": self._CLEAN_REFUSAL,
                "thought_steps": thought_steps,
                "status": "blocked",
                "error": False
            }

        try:
            # ── Step 1: Understand the Question
            thought_steps.append({
                "step": 1,
                "title": "Understanding Query",
                "detail": f"Parsed intent: retrieve financial data for — \"{question}\""
            })

            # ── Step 2: Generate SQL
            thought_steps.append({
                "step": 2,
                "title": "Building SQL Query",
                "detail": "Translating natural language to SQLite via Llama 3 70B…"
            })
            sql = self._generate_sql(question, history)
            
            # Catch conversational/definitional questions that don't need SQL
            if sql == "NO_SQL":
                thought_steps.append({
                    "step": 2,
                    "title": "Conversational Intent Detected",
                    "detail": "No database query required. Answering directly."
                })
                results, columns = [], []
            else:
                thought_steps.append({
                    "step": 2,
                    "title": "SQL Ready",
                    "detail": sql
                })

                # ── Step 3: Execute
                thought_steps.append({
                    "step": 3,
                    "title": "Executing Against FinOps DB",
                    "detail": "Running read-only query on finops.db…"
                })
                results, columns = self._execute_query(sql)
                thought_steps.append({
                    "step": 3,
                    "title": "Query Complete",
                    "detail": f"Returned {len(results)} row(s) across {len(columns)} column(s)."
                })

            # ── Step 4: Interpret
            import time
            time.sleep(1.5)  # Small buffer to prevent burst-throttling on Bedrock
            thought_steps.append({
                "step": 4,
                "title": "Generating CFO Insight",
                "detail": "Llama 3 70B analysing results for executive-level summary…"
            })
            explanation = self._explain_results(question, sql, results[:8], columns, history)

            # ── Step 5: Viz
            viz_type = self._recommend_viz(results, columns)
            thought_steps.append({
                "step": 5,
                "title": "Visualization Recommended",
                "detail": f"Chart type: {viz_type.upper()} based on data shape."
            })

            # ── Save to session memory ──────────────────────────────────────
            self._append_history(session_id, question, explanation)

            return {
                "answer": explanation,
                "sql": sql,
                "data": results,
                "columns": columns,
                "visualization": viz_type,
                "thought_steps": thought_steps,
                "error": False
            }

        except Exception as e:
            error_msg = str(e)
            user_friendly_msg = "I encountered an issue processing your request. Please try again in a moment."
            
            if "ThrottlingException" in error_msg:
                user_friendly_msg = "I'm currently handling a high volume of requests. Please wait about 30 seconds and try your question again!"
            elif "Connection" in error_msg or "timeout" in error_msg.lower():
                user_friendly_msg = "I'm having trouble reaching the AI service. Please check your internet connection or try again shortly."

            thought_steps.append({
                "step": 99,
                "title": "Service Alert",
                "detail": error_msg
            })
            return {
                "answer": user_friendly_msg,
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

    def _generate_sql(self, question: str, history: List[Dict[str, str]] = None) -> str:
        """Translates NL question to SQLite. Injects prior conversation for follow-up resolution."""
        schema       = self._get_schema_context()
        history_text = self._format_history(history or [])

        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a Senior Financial Data Architect specializing in SQLite.
Write a single, valid SQLite SELECT query to answer the user's CURRENT question.

SCHEMA:
{schema}

CONVERSATION HISTORY (use this to resolve pronouns like 'it', 'that BU', 'same period'):
{history_text}

STRICT RULES:
1. Only write SELECT queries. Never write UPDATE, DELETE, INSERT, DROP or any mutating SQL.
2. To query all BUs, use UNION ALL across insight tables.
3. Use standard SQLite syntax only.
4. Return ONLY the raw SQL. No backticks, no markdown, no explanation.
5. Always ORDER BY Date DESC unless the question implies otherwise.
6. Use LIMIT 20 unless asking for totals or rankings.
7. Avoid using aggregate functions (MAX, MIN, AVG) directly in WHERE clauses (e.g., WHERE revenue = MAX(revenue) is invalid). Instead, use subqueries or ORDER BY with LIMIT 1.
8. If the question is conversational, definitional or does not require a database query, return EXACTLY the single word: NO_SQL
<|eot_id|><|start_header_id|>user<|end_header_id|>

Current Question: {question}
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        import time
        max_retries = 5
        for attempt in range(max_retries):
            try:
                response = self.bedrock.invoke_model(
                    modelId=self.model_id,
                    body=json.dumps({
                        "prompt": prompt,
                        "max_gen_len": 512,
                        "temperature": 0.05,
                        "top_p": 0.9
                    })
                )
                body = json.loads(response.get('body').read())
                return body['generation'].strip()
            except Exception as e:
                err_str = str(e)
                if ("Throttling" in err_str or "LimitExceeded" in err_str) and attempt < max_retries - 1:
                    wait_time = (attempt + 1) * 3  # 3s, 6s, 9s, 12s...
                    print(f" [RAG] Throttled (SQL). Retrying in {wait_time}s... ({attempt+1}/{max_retries})")
                    time.sleep(wait_time)
                    continue
                raise e

    # ─── SQL Execution ────────────────────────────────────────────────────────

    def _execute_query(self, sql: str) -> Tuple[List[Dict], List[str]]:
        """Executes a read-only SQL query. Extracts valid SQL from mixed LLM output."""
        sql = self._extract_sql(sql)

        try:
            with sqlite3.connect(DB_PATH) as conn:
                conn.row_factory = sqlite3.Row
                cursor = conn.execute(sql)
                rows   = cursor.fetchall()
                cols   = [col[0] for col in cursor.description]
                return [dict(r) for r in rows], cols
        except sqlite3.OperationalError as e:
            # Internal log only — clean message returned to caller
            print(f" [RAG] SQL error: {e} | SQL: {sql}")
            raise ValueError(
                f"I couldn't run that query ({e}). "
                "Please try rephrasing — for example: 'Show me Retail revenue this year'."
            )

    @staticmethod
    def _extract_sql(raw: str) -> str:
        """
        Extracts the first valid SQL SELECT/WITH statement from LLM output.
        Handles cases where Llama prepends explanation text before the SQL.
        """
        import re
        raw = raw.strip()

        # Strip markdown code fences if present
        raw = re.sub(r'^```(?:sql)?\s*', '', raw, flags=re.IGNORECASE)
        raw = re.sub(r'\s*```$', '', raw)

        # Find the first occurrence of SELECT or WITH (case-insensitive)
        match = re.search(r'(?i)(\bSELECT\b|\bWITH\b)', raw)
        if match:
            sql = raw[match.start():].strip()
            # Stop at the first semicolon if present (avoid trailing text)
            if ';' in sql:
                sql = sql[:sql.index(';') + 1]
            return sql

        # If no SELECT found, return raw and let SQLite produce the error
        return raw


    # ─── Explanation ──────────────────────────────────────────────────────────

    def _explain_results(self, question: str, sql: str, results: List[Dict], columns: List[str], history: List[Dict[str, str]] = None) -> str:
        """Generates a concise CFO-grade financial narrative. Uses history for conversational continuity."""
        data_str     = json.dumps(results[:15])
        history_text = self._format_history(history or [])

        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a CFO-level Strategic Financial Advisor with memory of this conversation.
Analyse the query results and deliver a precise, professional summary.

PRIOR CONVERSATION (for continuity):
{history_text}

CURRENT CONTEXT:
- Question: {question}
- SQL Executed: {sql}
- Result Data (up to 15 rows): {data_str}

RESPONSE GUIDELINES:
1. Answer the current question directly using exact figures.
2. If this is a follow-up, acknowledge what changed compared to the previous answer.
3. Highlight trends (up, down, stable) with specific percentages.
4. Flag anomalies if any data point looks unusual.
5. If no data returned, explain why and suggest what to check.
6. Keep the response to 2-3 concise sentences. No filler.
<|eot_id|><|start_header_id|>user<|end_header_id|>

Provide the executive summary:
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        import time
        max_retries = 5
        for attempt in range(max_retries):
            try:
                response = self.bedrock.invoke_model(
                    modelId=self.model_id,
                    body=json.dumps({
                        "prompt": prompt,
                        "max_gen_len": 300,
                        "temperature": 0.2,
                        "top_p": 0.9
                    })
                )
                body = json.loads(response.get('body').read())
                return body['generation'].strip()
            except Exception as e:
                err_str = str(e)
                if ("Throttling" in err_str or "LimitExceeded" in err_str) and attempt < max_retries - 1:
                    wait_time = (attempt + 1) * 3
                    print(f" [RAG] Throttled (Summary). Retrying in {wait_time}s... ({attempt+1}/{max_retries})")
                    time.sleep(wait_time)
                    continue
                raise e

    # ─── Dashboard Summarization (Live LLM) ───────────────────────────────────
    
    def summarize_dashboard(self, kpi_data: List[Dict[str, Any]], bu_name: str, mode: str) -> str:
        """
        Generates a live natural-language executive summary for the dashboard.
        Uses the top KPI cards to build context for Llama 3.
        """
        # Extract core metrics for the prompt
        metrics = []
        for card in kpi_data:
            title = card.get('title', 'Metric')
            val = card.get('value', '0')
            trend = card.get('trendText', '')
            metrics.append(f"- {title}: {val} ({trend})")
        
        metrics_str = "\n".join(metrics)
        
        prompt = f"""<|begin_of_text|><|start_header_id|>system<|end_header_id|>
You are a high-level Financial Strategist. 
Generate a dynamic, professional executive summary for {bu_name} ({mode} data).

STRICT RULES:
1. DO NOT include any introductory filler (e.g., "Here is a summary").
2. JUMP DIRECTLY into the most important financial insight.
3. USE THE METRICS EXACTLY AS PROVIDED. Every dollar value already has its suffix (K for Thousands, M for Millions). 
   NEVER add your own "K" or "M" at the end of a value if it already has one.
4. VARY YOUR SENTENCE STRUCTURE. Use professional, active language.
5. Keep it to 2-3 impact-driven sentences.
<|eot_id|><|start_header_id|>user<|end_header_id|>

METRICS FOR ANALYSIS (Currency already formatted):
{metrics_str}

EXECUTIVE INSIGHT:
<|eot_id|><|start_header_id|>assistant<|end_header_id|>"""

        try:
            response = self.bedrock.invoke_model(
                modelId=self.model_id,
                body=json.dumps({
                    "prompt": prompt,
                    "max_gen_len": 250,
                    "temperature": 0.7,
                    "top_p": 0.95
                })
            )
            body = json.loads(response.get('body').read())
            return body['generation'].strip()
        except Exception as e:
            print(f" [RAG] Dashboard summary failed: {e}")
            return "Unable to generate AI summary at this time. Please check your data or try again later."

    # ─── Visualization Heuristic ──────────────────────────────────────────────

    def _recommend_viz(self, results: List[Dict], columns: List[str]) -> str:
        """Suggests the most appropriate chart type for the returned data."""
        if not results:
            return "none"
        col_set = set(columns)
        if "Date" in col_set and len(results) > 2:
            return "line"
        if "bu_name" in col_set or "BU_ID" in col_set:
            return "bar"
        if len(columns) == 2:
            return "pie"
        return "table"
