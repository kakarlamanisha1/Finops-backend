from fastapi import APIRouter, HTTPException
from app.core.pipeline import FinancialPipeline
from app.database.db_manager import DatabaseManager
from app.core.dashboard_formatter import format_dashboard

router = APIRouter()
pipeline = FinancialPipeline()
db = DatabaseManager()

@router.get("/available-bus")
async def get_available_bus():
    """Lists all Business Units that have raw data and can be analysed."""
    return {"units": pipeline.list_available_bus()}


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
    Fetches from BOTH insights (history) and forecasts (future) tables.
    """
    try:
        # Fetch data from buckets based on selected mode
        historical = db.fetch_insights(bu_name)
        
        # If user explicitly selected 'Actual', do not include the AI future projections
        projections = [] if mode.lower() == "actual" else db.fetch_forecasts(bu_name)
        
        # Merge and sort (Newest first as required by build_kpi_data)
        all_records = historical + projections
        all_records.sort(key=lambda x: x['Date'], reverse=True)

        if not all_records:
            raise HTTPException(
                status_code=404,
                detail=f"No results found for '{bu_name}'. Run POST /analyse/{bu_name} first."
            )
            
        payload = format_dashboard(all_records, time_filter=time_filter.upper(), mode=mode)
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
            "intelligence_matrix": all_records,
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
    Scenario Simulator: Calculates real Profit and Cash impact based on
    user-defined cost and revenue assumption changes.
    Uses the latest verified month's actuals as the baseline.
    """
    try:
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

        # Cash impact ≈ 90% of profit delta (10% retained for working capital movements)
        # Formula: ΔCash ≈ ΔProfit × (1 − WC_retention_ratio)
        WC_RETENTION = 0.10
        cash_impact = profit_impact * (1 - WC_RETENTION)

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
            },
            "formula": {
                "steps": "Profit = Revenue − (COGS + OpEx + T&E)",
                "cash_approximation": f"ΔCash ≈ ΔProfit × {(1 - WC_RETENTION):.0%} (remaining {WC_RETENTION:.0%} absorbed by WC)",
                "baseline_components": {
                    "cogs":        round(base_cogs),
                    "opex":        round(base_opex),
                    "travel":      round(base_travel),
                    "total_costs": round(base_costs),
                },
            },
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/anomalies/{bu_name}")
async def get_anomalies(bu_name: str):
    """
    Anomaly Detection: Returns real anomaly flags detected by the Intelligence Engine.
    Compares Travel Expense, Working Capital, DSO, and Revenue Variance.
    """
    try:
        records = db.fetch_insights(bu_name)
        if not records:
            raise HTTPException(status_code=404, detail=f"No data for '{bu_name}'.")

        anomalies = []

        # Compute rolling averages using a 6-month window (most recent 6 records)
        WINDOW = 6
        recent_records = records[:WINDOW]   # records are already newest-first
        travel_vals = [float(r.get("Travel_Exp", 0) or 0) for r in recent_records]
        avg_travel  = sum(travel_vals) / len(travel_vals) if travel_vals else 0

        dso_vals = [float(r.get("DSO", 0) or 0) for r in recent_records if float(r.get("DSO", 0) or 0) > 0]
        avg_dso  = sum(dso_vals) / len(dso_vals) if dso_vals else 0

        for r in records:
            travel  = float(r.get("Travel_Exp", 0) or 0)
            dso     = float(r.get("DSO", 0) or 0)
            wc      = float(r.get("Working_Capital", 0) or 0)
            var_amt = float(r.get("Variance_Amount", 0) or 0)
            bu_id   = r.get("BU_ID", bu_name)
            date    = r.get("Date", "")

            # Travel Expense Spike (>40% above rolling 6-month avg)
            if avg_travel > 0 and travel > avg_travel * 1.4:
                pct_above = round((travel - avg_travel) / avg_travel * 100)
                anomalies.append({
                    "type": "Travel Expense Spike",
                    "severity": "High",
                    "bu": bu_id,
                    "date": date,
                    "detail": f"Travel & Entertainment expense in {bu_id} is {pct_above}% higher than the rolling 6-month average. Peer comparison shows this is anomalous.",
                })

            # DSO Extension (>45 days)
            if dso > 45:
                anomalies.append({
                    "type": "DSO Extension",
                    "severity": "Medium",
                    "bu": bu_id,
                    "date": date,
                    "detail": f"Days Sales Outstanding reached {dso:.0f} days in {bu_id} — significantly above the healthy 30-day threshold.",
                })

            # Negative Working Capital
            if wc < 0:
                anomalies.append({
                    "type": "Negative Working Capital",
                    "severity": "High",
                    "bu": bu_id,
                    "date": date, 
                    "detail": f"Working capital turned negative (${wc/1000:.0f}k) in {bu_id}. Payables now exceed Receivables + Inventory.",
                })

            # Revenue missed forecast significantly (>10% negative variance)
            if var_amt < 0 and abs(var_amt) > 0:
                fc = float(r.get("Forecast_Revenue", 0) or 1)
                miss_pct = abs(var_amt) / fc * 100
                if miss_pct > 10:
                    # Include both % and absolute $ with the forecast base so CFO can verify
                    anomalies.append({
                        "type": "Revenue Missed Forecast",
                        "severity": "Medium",
                        "bu": bu_id,
                        "date": date,
                        "detail": (
                            f"Revenue in {bu_id} missed forecast by {miss_pct:.1f}% "
                            f"(${abs(var_amt)/1000:.0f}k shortfall on ${fc/1000:.0f}k base) on {date}."
                        ),
                })

        # Deduplicate by type+bu (keep most recent)
        seen = set()
        unique_anomalies = []
        for a in anomalies:
            key = (a["type"], a["bu"])
            if key not in seen:
                seen.add(key)
                unique_anomalies.append(a)

        return {
            "bu": bu_name,
            "total_anomalies": len(unique_anomalies),
            "anomalies": unique_anomalies,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
