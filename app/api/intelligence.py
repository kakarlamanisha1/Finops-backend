from fastapi import APIRouter, HTTPException
from app.core.pipeline import FinancialPipeline
from app.database.db_manager import DatabaseManager
from app.core.rag_engine import RagEngine
from app.core.dashboard_formatter import format_dashboard
from app.core.master_aggregator import MasterAggregator

router = APIRouter()
pipeline = FinancialPipeline()
db = DatabaseManager()
aggregator = MasterAggregator()
rag_engine = RagEngine()

@router.get("/available-bus")
async def get_available_bus():
    """Lists all Business Units and ensures 'All BU' is strictly unique."""
    raw_list = pipeline.list_available_bus()
    
    # Aggressive Filter: Remove anything that looks like "All BU", "All_BU", or "all bu"
    clean_list = []
    for b in raw_list:
        norm = b.lower().replace("_", " ").strip()
        if norm != "all bu":
            clean_list.append(b)
            
    return {"units": ["All BU"] + clean_list}


@router.post("/analyse/{bu_name}")
async def trigger_analysis(bu_name: str):
    """
    Runs the Intelligence Engine for the given BU.
    Reads from {bu}_raw → computes KPIs → writes to {bu}_insights.
    """
    try:
        count = pipeline.analyse_business(bu_name)
        return {
            "status": "Analysis Complete",
            "unit": bu_name,
            "records_analysed": count,
            "insights_table": f"{bu_name.lower().replace(' ', '_')}_insights",
        }
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/dashboard-formatted/{bu_name}")
async def get_formatted_dashboard(bu_name: str, mode: str = "Forecast", time_filter: str = "MTD"):
    """
    Returns pre-shaped panel payloads for every frontend component.
    Handles 'All BU' by aggregating data across all business units.
    """
    try:
        if bu_name == "All BU":
            # [ALL BU MODE] Fetch aggregated global data
            all_records = aggregator.get_global_dashboard()
            # If mode is Actual, filter out projections
            if mode.lower() == "actual":
                all_records = [r for r in all_records if r.get('Processing_Status') == 'Verified']
        else:
            # [SINGLE BU MODE] Normal fetch
            historical = db.fetch_insights(bu_name)
            projections = [] if mode.lower() == "actual" else db.fetch_forecasts(bu_name)
            all_records = historical + projections

        # Merge and sort (Newest first)
        all_records.sort(key=lambda x: x['Date'], reverse=True)

        if not all_records:
            raise HTTPException(
                status_code=404,
                detail=f"No results found for '{bu_name}'."
            )
            
        payload = format_dashboard(all_records, time_filter=time_filter.upper(), mode=mode)
        
        # --- GENERATE TRULY DYNAMIC AI SUMMARY (Live LLM) ---
        # Instead of the static rule-based one, we use Llama 3 for a human-like briefing
        if payload.get("kpi_data"):
            live_summary = rag_engine.summarize_dashboard(
                kpi_data=payload["kpi_data"], 
                bu_name=bu_name,
                mode=mode
            )
            payload["ai_summary"] = live_summary

        return {"bu": bu_name, "status": "ok", **payload}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/dashboard/{bu_name}")
async def get_raw_dashboard(bu_name: str):
    """Returns raw intelligence rows merged from history and future."""
    try:
        historical = db.fetch_insights(bu_name)
        projections = db.fetch_forecasts(bu_name)
        
        all_records = historical + projections
        all_records.sort(key=lambda x: x['Date'], reverse=True)
        
        return {
            "bu": bu_name,
            "total_records": len(all_records),
        }
    except Exception as e:
        raise HTTPException(status_code=404, detail=f"No insights for '{bu_name}'.")


@router.get("/simulate/{bu_name}")
async def simulate_scenario(
    bu_name: str,
    cost_change_pct: float = 0.0,    # e.g. +5.0 means costs go up 5%
    revenue_change_pct: float = 0.0, # e.g. -2.0 means revenue goes down 2%
):
    """
    Scenario Simulator: Calculates real Profit and Cash impact.
    Handles 'All BU' by using a consolidated group-wide baseline.
    """
    try:
        if bu_name == "All BU":
            # Use MasterAggregator to get the group-wide latest baseline
            records = aggregator.get_global_dashboard()
            # Filter for latest Verified month
            records = [r for r in records if r.get('Processing_Status') == 'Verified']
        else:
            records = db.fetch_insights(bu_name)

        if not records:
            raise HTTPException(status_code=404, detail=f"No data for '{bu_name}'.")

        # Use latest verified month as baseline
        latest = records[0]
        base_rev    = float(latest.get("Net_Revenue", 0) or 0)
        base_cogs   = float(latest.get("COGS", 0) or 0)
        base_opex   = float(latest.get("OpEx", 0) or 0)
        base_travel = float(latest.get("Travel_Exp", 0) or 0)
        base_costs  = base_cogs + base_opex + base_travel

        # Apply scenario assumptions
        new_rev   = base_rev   * (1 + revenue_change_pct / 100)
        new_costs = base_costs * (1 + cost_change_pct    / 100)

        base_profit = base_rev   - base_costs
        new_profit  = new_rev    - new_costs
        profit_impact = new_profit - base_profit
        cash_impact = profit_impact * 0.90 # 90% FCF conservation proxy

        return {
            "bu": bu_name,
            "baseline": {
                "revenue":  round(base_rev),
                "costs":    round(base_costs),
                "profit":   round(base_profit),
                "period":   str(latest.get("Date", "N/A")),
            },
            "scenario": {
                "cost_change_pct":    cost_change_pct,
                "revenue_change_pct": revenue_change_pct,
                "new_revenue":  round(new_rev),
                "new_costs":    round(new_costs),
                "new_profit":   round(new_profit),
            },
            "impact": {
                "profit_impact": round(profit_impact),
                "cash_impact":   round(cash_impact),
                "profit_impact_label": f"-${abs(profit_impact/1000):.0f}k" if profit_impact < 0 else f"+${profit_impact/1000:.0f}k",
                "cash_impact_label":   f"-${abs(cash_impact/1000):.0f}k"   if cash_impact   < 0 else f"+${cash_impact/1000:.0f}k",
            }
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/anomalies/{bu_name}")
async def get_anomalies(bu_name: str):
    """
    Anomaly Detection: Aggregates flags across all BUs if 'All BU' is selected.
    """
    try:
        if bu_name == "All BU":
            # Fetch all units and aggregate their real anomalies
            bus = pipeline.list_available_bus()
            bus = [b for b in bus if b.lower() != "all bu"]
            all_anomalies = []
            for b in bus:
                try:
                    resp = await get_anomalies(b)
                    all_anomalies.extend(resp.get("anomalies", []))
                except: continue
            
            return {
                "bu": "All BU",
                "total_anomalies": len(all_anomalies),
                "anomalies": all_anomalies[:10] # Show top 10 group-wide
            }

        # [SINGLE BU LOGIC] ...
        records = db.fetch_insights(bu_name)
        if not records:
            return {"bu": bu_name, "total_anomalies": 0, "anomalies": []}

        anomalies = []
        # Calculate trailing averages for spike detection
        WINDOW = 6
        recent = records[:WINDOW]
        avg_travel = sum(float(r.get("Travel_Exp", 0)) for r in recent) / len(recent) if recent else 0

        for r in records:
            travel = float(r.get("Travel_Exp", 0))
            wc = float(r.get("Working_Capital", 0))
            if travel > avg_travel * 1.4 and avg_travel > 0:
                anomalies.append({
                    "type": "Cost Outlier",
                    "severity": "High",
                    "bu": r.get("BU_ID", bu_name),
                    "date": r.get("Date"),
                    "detail": f"Travel spend spiked by {round((travel/avg_travel-1)*100)}% vs 6m avg."
                })
            if wc < 0:
                anomalies.append({
                    "type": "Liquidity Risk",
                    "severity": "Critical",
                    "bu": r.get("BU_ID", bu_name),
                    "date": r.get("Date"),
                    "detail": "Negative working capital detected (Receivables < Payables)."
                })

        return {
            "bu": bu_name,
            "total_anomalies": len(anomalies),
            "anomalies": anomalies
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


from pydantic import BaseModel
from typing import List, Optional, Any

class PredictionContext(BaseModel):
    kpi_data:  Optional[List[Any]] = []
    ai_summary: Optional[str] = ""
    risks:     Optional[List[Any]] = []
    anomalies: Optional[List[Any]] = []
    scenario:  Optional[Any] = None

@router.post("/ai-predictions/{bu_name}")
async def get_ai_predictions(bu_name: str, ctx: PredictionContext):
    """
    Synthesizes ALL intelligence signals through the LLM to produce
    structured forward-looking predictions with confidence scores.
    """
    import json as _json, re as _re, logging
    logger = logging.getLogger("AIPredictions")

    try:
        # ── Build intelligence brief ───────────────────────────────────────────
        kpi_lines = "\n".join([
            f"  - {k.get('title','')}: {k.get('value','')} (Target: {k.get('target','N/A')}, Trend: {k.get('trendText','N/A')})"
            for k in (ctx.kpi_data or [])
        ]) or "  No KPI data available."

        risk_lines = "\n".join([
            f"  - [{r.get('severity','?')}] {r.get('title','')}: {r.get('description','')}"
            for r in (ctx.risks or [])
        ]) or "  No active risk alerts."

        anomaly_lines = "\n".join([
            f"  - [{a.get('severity','?')}] {a.get('type','')}: {a.get('detail','')} (Date: {a.get('date','N/A')})"
            for a in (ctx.anomalies or [])
        ]) or "  No anomalies detected."

        scenario_line = "  No scenario run."
        if ctx.scenario and isinstance(ctx.scenario, dict) and ctx.scenario.get("impact"):
            imp = ctx.scenario["impact"]
            scenario_line = f"  Profit Impact: {imp.get('profit_impact_label','N/A')}, Cash Impact: {imp.get('cash_impact_label','N/A')}"

        # ── Build Llama 3 prompt ───────────────────────────────────────────────
        llama_prompt = (
            "<|begin_of_text|><|start_header_id|>system<|end_header_id|>\n"
            "You are a senior CFO-level financial analyst. You read financial intelligence signals "
            "and produce highly detailed, structured, data-driven predictions. Always respond with ONLY valid JSON.\n"
            "<|eot_id|><|start_header_id|>user<|end_header_id|>\n\n"
            f"Generate a comprehensive prediction briefing for Business Unit: {bu_name}\n\n"
            f"=== FORECASTED KPIs ===\n{kpi_lines}\n\n"
            f"=== AI FINANCIAL SUMMARY ===\n{ctx.ai_summary or 'No summary available.'}\n\n"
            f"=== RISK ALERTS ===\n{risk_lines}\n\n"
            f"=== ANOMALY DETECTION ===\n{anomaly_lines}\n\n"
            f"=== SCENARIO SIMULATION ===\n{scenario_line}\n\n"
            "CRITICAL: Your entire analysis MUST be strictly tailored to the specific nature of this Business Unit. If it is a manufacturing unit, explicitly analyze production costs, supply chain factors, and operational efficiency as the reasons for profits or losses, and suggest manufacturing-specific improvements. If it is a services/software unit, focus on OPEX and margins. State EXACTLY why the unit achieved profits or incurred losses based on the data, and provide precise, actionable industry-specific improvements.\n"
            "Provide an extensive, deeply analytical 8-10 sentence executive prediction and strategy briefing for the upcoming quarter inside the 'narrative' field.\n"
            "In your narrative, explicitly forecast how the unit's financial health will evolve in the short term (next few months) and long term (next year) based on the current trajectory.\n"
            "Ensure the 6 predictions and action items are strictly customized to the unit's specific industry context.\n"
            "Remove all unnecessary filler words, introductions, and generic statements. Get straight to the point.\n"
            "Return ONLY this JSON (no markdown, no extra text):\n"
            '{"narrative": "[Insert your executive prediction briefing here]", '
            '"predictions": ['
            '{"category": "Revenue Outlook", "prediction": "Detailed prediction...", "action_item": "Strategic action to take...", "outlook": "positive", "confidence": 80},'
            '{"category": "Cost Pressure", "prediction": "Detailed prediction...", "action_item": "Strategic action to take...", "outlook": "neutral", "confidence": 72},'
            '{"category": "Cash Flow", "prediction": "Detailed prediction...", "action_item": "Strategic action to take...", "outlook": "negative", "confidence": 68},'
            '{"category": "Risk Mitigation", "prediction": "Detailed prediction...", "action_item": "Strategic action to take...", "outlook": "neutral", "confidence": 75},'
            '{"category": "Growth Opportunity", "prediction": "Detailed prediction...", "action_item": "Strategic action to take...", "outlook": "positive", "confidence": 85},'
            '{"category": "Operational Efficiency", "prediction": "Detailed prediction...", "action_item": "Strategic action to take...", "outlook": "neutral", "confidence": 70}'
            "]}\n"
            "<|eot_id|><|start_header_id|>assistant<|end_header_id|>"
        )

        logger.info(f" [AIPred] Calling Bedrock for BU: {bu_name}")

        # ── Call Bedrock (same pattern as summarize_dashboard) ─────────────────
        response = rag_engine.bedrock.invoke_model(
            modelId=rag_engine.model_id,
            body=_json.dumps({
                "prompt": llama_prompt,
                "max_gen_len": 1500,
                "temperature": 0.4,
                "top_p": 0.9
            })
        )
        raw = _json.loads(response.get('body').read()).get('generation', '').strip()
        logger.info(f" [AIPred] Raw LLM output: {raw[:200]}")

        # ── Extract JSON from response ─────────────────────────────────────────
        match = _re.search(r'\{[\s\S]*\}', raw)
        if match:
            result = _json.loads(match.group())
        else:
            result = {
                "narrative": raw or "Predictions generated. Please review the financial data.",
                "predictions": []
            }

        return {"bu": bu_name, "status": "ok", **result}

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f" [AIPred] Error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=str(e))

