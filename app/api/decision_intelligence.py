import json
from fastapi import APIRouter, HTTPException
from app.core.engines.master_engine import MasterIntelligence

router = APIRouter()
master = MasterIntelligence()

@router.get("/decision-intelligence/{bu_id}")
async def get_full_intelligence(bu_id: str):
    """
    Returns the complete structured intelligence for a BU.
    """
    try:
        # Normalize BU name
        if bu_id.lower() != "all bu":
            bu_id = bu_id.replace(" ", "_")
        
        analysis = master.run_analysis(bu_id)
        return analysis
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/cash/{bu_id}")
async def get_cash_intelligence(bu_id: str):
    if bu_id.lower() != "all bu": bu_id = bu_id.replace(" ", "_")
    analysis = master.run_analysis(bu_id)
    return analysis["cash"]

@router.get("/ar/{bu_id}")
async def get_ar_intelligence(bu_id: str):
    if bu_id.lower() != "all bu": bu_id = bu_id.replace(" ", "_")
    analysis = master.run_analysis(bu_id)
    return analysis["ar"]

@router.get("/ap/{bu_id}")
async def get_ap_intelligence(bu_id: str):
    if bu_id.lower() != "all bu": bu_id = bu_id.replace(" ", "_")
    analysis = master.run_analysis(bu_id)
    return analysis["ap"]

@router.get("/kpi/{bu_id}")
async def get_kpi_intelligence(bu_id: str):
    if bu_id.lower() != "all bu": bu_id = bu_id.replace(" ", "_")
    analysis = master.run_analysis(bu_id)
    return analysis["kpis"]

@router.get("/trust/{bu_id}")
async def get_trust_intelligence(bu_id: str):
    if bu_id.lower() != "all bu": bu_id = bu_id.replace(" ", "_")
    analysis = master.run_analysis(bu_id)
    return analysis["trust"]

@router.get("/forecast/{bu_id}")
async def get_forecast_intelligence(bu_id: str):
    if bu_id.lower() != "all bu": bu_id = bu_id.replace(" ", "_")
    analysis = master.run_analysis(bu_id)
    return analysis["forecast"]

@router.get("/copilot")
async def copilot_answer(q: str, bu_id: str = "All BU"):
    """
    Hybrid RAG Copilot: Context -> Engines -> LLM Synthesis.
    """
    try:
        if bu_id.lower() != "all bu": bu_id = bu_id.replace(" ", "_")
        
        # 1. Get structured truth from engines
        analysis = master.run_analysis(bu_id)
        
        # 2. Build Hybrid Prompt for synthesis
        # We use the existing rag_engine for LLM calls if possible, or build a new one
        from app.core.rag_engine import RagEngine
        rag = RagEngine()
        
        context_str = f"""
        Business Unit: {bu_id}
        Revenue: {analysis['summary']['revenue']}
        Cash Flow: {analysis['cash']['net_cash_flow']}
        DSO: {analysis['kpis']['dso']}
        Trust Score: {analysis['trust']['score']}%
        
        Key Actions:
        {analysis['actions']}
        """
        
        # Use a specialized prompt for the hybrid answer
        prompt = f"""
        Question: {q}
        
        Financial Context:
        {context_str}
        
        Explain the situation and recommendations like a CFO advisor.
        Be concise, tactical, and data-driven.
        """
        
        # We can repurpose the explain_results or add a new method
        # For now, let's use the rag engine to get a synthesis
        response = rag.bedrock.invoke_model(
            modelId=rag.model_id,
            body=json.dumps({
                "prompt": f"<|begin_of_text|><|start_header_id|>system<|end_header_id|>You are a CFO Advisor.<|eot_id|><|start_header_id|>user<|end_header_id|>{prompt}<|eot_id|><|start_header_id|>assistant<|end_header_id|>",
                "max_gen_len": 512,
                "temperature": 0.2
            })
        )
        answer = json.loads(response.get('body').read())['generation'].strip()
        
        return {
            "question": q,
            "answer": answer,
            "analysis": analysis
        }
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        raise HTTPException(status_code=500, detail=str(e))
