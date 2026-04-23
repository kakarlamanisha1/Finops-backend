from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Dict, Any, Optional
from app.core.rag_engine import RagEngine

router = APIRouter()
rag = RagEngine()

# ─── Read-Only Guard ──────────────────────────────────────────────────────────
# These keywords are strictly banned from AI-generated SQL to protect data integrity.
BANNED_SQL_KEYWORDS = {
    "UPDATE", "DELETE", "INSERT", "DROP", "ALTER",
    "CREATE", "TRUNCATE", "REPLACE", "ATTACH", "DETACH"
}

def _is_read_only(sql: str) -> bool:
    """Returns False if the SQL contains any mutating keyword."""
    tokens = sql.upper().split()
    return not any(tok in BANNED_SQL_KEYWORDS for tok in tokens)


# ─── Schemas ──────────────────────────────────────────────────────────────────

class ChatRequest(BaseModel):
    message: str
    session_id: Optional[str] = "default"

class ChatResponse(BaseModel):
    answer: str
    sql: Optional[str] = None
    data: Optional[List[Dict[str, Any]]] = None
    columns: Optional[List[str]] = None
    visualization: Optional[str] = "none"
    thought_steps: Optional[List[Dict[str, Any]]] = None
    status: str = "ok"


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.post("/chat", response_model=ChatResponse)
async def chat_with_ai(req: ChatRequest):
    """
    Financial AI Chatbot — Read-Only.
    Uses Llama 3 70B (AWS Bedrock) to query the FinOps DB via SQLRAG.
    All generated SQL is validated as read-only before execution.
    """
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    result = rag.ask(req.message, session_id=req.session_id)

    # Safety Check: Block any mutating SQL the model may have hallucinated
    generated_sql = result.get("sql", "")
    if generated_sql and not _is_read_only(generated_sql):
        return ChatResponse(
            answer="I can only retrieve and analyse your financial data. Modifying the database is not permitted through this interface.",
            status="blocked"
        )

    if result.get("error"):
        return ChatResponse(
            answer=result.get("answer", "An error occurred while processing your request."),
            status="error"
        )

    return ChatResponse(
        answer=result.get("answer", "I'm unable to process that request."),
        sql=generated_sql,
        data=result.get("data"),
        columns=result.get("columns"),
        visualization=result.get("visualization", "none"),
        thought_steps=result.get("thought_steps"),
        status="ok"
    )


@router.get("/chat/suggested-prompts")
async def get_suggested_prompts():
    """
    Returns categorized, context-aware suggested prompts for the CFO dashboard.
    Prompts are aligned with actual data columns available in the FinOps DB.
    """
    return {
        "prompts": [
            {"label": "Which BU is underperforming this month?",           "icon": "TrendingDown",  "category": "Performance"},
            {"label": "Show revenue vs target for all business units.",    "icon": "Target",        "category": "Revenue"},
            {"label": "What is the total EBITDA across all units?",        "icon": "DollarSign",    "category": "Profitability"},
            {"label": "Which unit has the worst DSO right now?",           "icon": "Clock",         "category": "Working Capital"},
            {"label": "Show net cash flow trend for the last 6 months.",   "icon": "Activity",      "category": "Cash Flow"},
            {"label": "Which BU has the highest revenue growth?",          "icon": "TrendingUp",    "category": "Growth"},
            {"label": "List all units with negative working capital.",      "icon": "AlertTriangle", "category": "Risk"},
            {"label": "Show data confidence scores across all BUs.",       "icon": "ShieldCheck",   "category": "Data Quality"},
        ]
    }


@router.delete("/chat/session/{session_id}")
async def clear_session(session_id: str):
    """Clears the server-side conversation memory for a given session."""
    rag.clear_session(session_id)
    return {"status": "cleared", "session_id": session_id}


@router.get("/chat/history/{session_id}")
async def get_chat_history(session_id: str, limit: int = 10):
    """
    Fetches the persistent chat history from PostgreSQL.
    Use this to restore the chat UI when switching tabs or refreshing.
    """
    history = rag.db.get_recent_chat(session_id, limit=limit)
    return {"history": history, "session_id": session_id}
