from fastapi import APIRouter, HTTPException
from datetime import datetime
from typing import Dict, Any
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
    
    # Aggressive De-Duplication: Normalize names and keep only high-quality unique entries
    seen_normalized = set()
    clean_list = []
    
    for b in raw_list:
        norm = b.lower().replace("_", " ").strip()
        if norm != "all bu" and norm not in seen_normalized:
            # Display logic: Prefer Space over Underscore
            display_name = b.replace("_", " ").strip()
            clean_list.append(display_name)
            seen_normalized.add(norm)
            
    return {"units": ["All BU"] + sorted(clean_list)}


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
    # Normalize BU name (Replace space with underscore for DB matching, unless it's "All BU")
    if bu_name.lower() != "all bu":
        # Resolve human name to stable ID (e.g. Zamil Construction -> BU001)
        bu_name = db.resolve_bu_id(bu_name.replace(" ", "_"))

    try:
        if bu_name.lower() == "all bu":
            # [ALL BU MODE] Fetch aggregated global data
            all_records, leaderboard_raw = aggregator.get_global_dashboard()
            print(f" [Dashboard] Global Aggregator returned {len(all_records)} consolidated records and {len(leaderboard_raw)} raw records.")
            # If mode is Actual, filter out projections
            if mode.lower() == "actual":
                today = datetime.now().strftime('%Y-%m-%d')
                all_records = [r for r in all_records if r.get('Processing_Status') == 'Verified' and str(r.get('Date')) <= today]
        else:
            # [SINGLE BU MODE] Normal fetch
            historical = db.fetch_insights(bu_name)
            leaderboard_raw = None
            if mode.lower() == "actual":
                today = datetime.now().strftime('%Y-%m-%d')
                all_records = [r for r in historical if str(r.get('Date')) <= today]
            else:
                projections = db.fetch_forecasts(bu_name)
                all_records = historical + projections

        # Merge and sort (Newest first)
        all_records.sort(key=lambda x: str(x.get('Date', '')), reverse=True)

        if not all_records:
            # No data in group_insights — auto-trigger analysis and retry once
            if bu_name != "All BU":
                print(f" [Dashboard] No insights for '{bu_name}' — triggering on-demand analysis...")
                try:
                    pipeline.analyse_business(bu_name)
                    historical   = db.fetch_insights(bu_name)
                    projections  = [] if mode.lower() == "actual" else db.fetch_forecasts(bu_name)
                    all_records  = historical + projections
                    all_records.sort(key=lambda x: str(x.get('Date', '')), reverse=True)
                except Exception as ae:
                    print(f" [Dashboard] Auto-analysis failed for '{bu_name}': {ae}")

        if not all_records:
            raise HTTPException(
                status_code=404,
                detail=f"No data found for '{bu_name}'. Please upload financial files first."
            )
            
        payload = format_dashboard(all_records, time_filter=time_filter.upper(), mode=mode, leaderboard_records=leaderboard_raw)
        
        # --- GENERATE TRULY DYNAMIC AI SUMMARY (Live LLM) ---
        # Instead of the static rule-based one, we use Llama 3 for a human-like briefing
        if payload.get("kpi_data"):
            live_summary = rag_engine.summarize_dashboard(
                kpi_data=payload["kpi_data"], 
                bu_name=bu_name,
                mode=mode
            )
            payload["ai_summary"] = live_summary

        from app.core.ai_governance_config import ai_gov
        payload["governance_stats"] = ai_gov.get_stats()

        from fastapi.encoders import jsonable_encoder
        return jsonable_encoder({"bu": bu_name, "status": "ok", **payload})
    except HTTPException:
        raise
    except Exception as e:
        import traceback
        print(f" [!] Dashboard Error: {e}\n{traceback.format_exc()}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/dashboard/{bu_name}")
async def get_raw_dashboard(bu_name: str):
    """Returns raw intelligence rows merged from history and future."""
    if bu_name.lower() != "all bu":
        bu_name = db.resolve_bu_id(bu_name.replace(" ", "_"))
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
    if bu_name.lower() != "all bu":
        bu_name = db.resolve_bu_id(bu_name.replace(" ", "_"))
    try:
        if bu_name.lower() == "all bu":
            # Use MasterAggregator to get the group-wide latest baseline
            records, _ = aggregator.get_global_dashboard()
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
    if bu_name.lower() != "all bu":
        bu_name = db.resolve_bu_id(bu_name.replace(" ", "_"))
    try:
        if bu_name.lower() == "all bu":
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


@router.post("/ai-predictions/{bu_name}")
async def get_ai_predictions(bu_name: str, context: Dict = None):
    """
    Synthesizes ALL signals (KPIs, Risks, Anomalies, Scenarios) 
    into a forward-looking prediction report using Llama 3.
    """
    if bu_name.lower() != "all bu":
        bu_name = db.resolve_bu_id(bu_name.replace(" ", "_"))
    try:
        # ─── NEW: Hybrid Intelligence Injection ───────────────────
        # We enrich the RAG context with pre-calculated modular signals
        # (Cash, AR, AP, Trust, Decision) so the LLM doesn't have to guess.
        try:
            from app.core.engines.master_engine import MasterIntelligence
            master = MasterIntelligence()
            intel = master.run_analysis(bu_name)
            
            if not context: context = {}
            context["modular_signals"] = intel
        except Exception as e:
            print(f" [!] Modular Injection Warning: {e}")
            
        report = rag_engine.generate_ai_predictions(bu_name, context or {})
        return {
            "bu": bu_name,
            "status": "success",
            "narrative": report.get("narrative", ""),
            "predictions": report.get("predictions", [])
        }
    except Exception as e:
        import traceback
        print(f" [!] Prediction Error: {e}\n{traceback.format_exc()}")
        raise HTTPException(status_code=500, detail="Intelligence synthesis failed.")
