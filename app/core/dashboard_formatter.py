"""
Dashboard Formatter (Zamil V3)
Transforms raw intelligence_matrix records from unified_insights into
pre-shaped payloads ready for every frontend panel.
All business logic lives here — the frontend is a pure renderer.
"""

from datetime import datetime
from collections import defaultdict


def _f(val, default=0.0):
    """Safe float - returns default if val is None or NaN."""
    try:
        v = float(val)
        return v if v == v else default   # NaN check
    except (TypeError, ValueError):
        return default


def _month(date_str):
    try:
        return datetime.strptime(str(date_str), "%Y-%m-%d").strftime("%b")
    except Exception:
        return str(date_str)[:7]


# ─── KPI Cards ────────────────────────────────────────────────────────────────

def build_kpi_data(latest: dict, prev: dict | None, mode: str = "Forecast") -> list:
    # Mode-Aware Logic: If in Forecast mode, show projected revenue targets
    is_forecast = mode.lower() == "forecast"
    
    # Primary values toggle between Forecast and Actual based on user selection
    display_rev = _f(latest.get("Forecast_Revenue")) if is_forecast else _f(latest.get("Net_Revenue"))
    
    # Dynamic Scaling: Use $K for values < 1M, $M for larger
    if display_rev >= 1_000_000:
        val_str = f"${display_rev / 1_000_000:.2f}M"
    else:
        val_str = f"${display_rev / 1_000:.1f}K"
        
    cash_val = _f(latest.get("Net_Cash_Flow"))
    if abs(cash_val) >= 1_000_000:
        cash_str = f"${cash_val / 1_000_000:.2f}M"
    else:
        cash_str = f"${cash_val / 1_000:.1f}K"

    work_cap_k  = _f(latest.get("Working_Capital")) / 1_000
    
    # If in forecast mode, we use Forecast vs Target
    target = _f(latest.get("Target_Revenue"))
    rev_target_pct = (display_rev / target * 100) if target > 0 else 0
    
    ebitda_pct  = _f(latest.get("EBITDA_Percentage"))
    forecast_acc = _f(latest.get("Forecast_Accuracy"))
    data_conf   = _f(latest.get("Data_Confidence_Score"))
    growth      = _f(latest.get("Revenue_Growth_Percentage"))
    variance_amt = _f(latest.get("Variance_Amount"))
    dso         = _f(latest.get("DSO"))
    dpo         = _f(latest.get("DPO"))
    inv_days    = _f(latest.get("Inventory_Days"))
    ai_summary  = latest.get("AI_Summary", "") or ""

    prev_ebitda  = _f(prev.get("EBITDA_Percentage")) if prev else ebitda_pct
    ebitda_diff  = round(ebitda_pct - prev_ebitda, 1)

    return [
        {
            "id": 1,
            "title": "Projected Revenue" if is_forecast else "Net Revenue",
            "value": val_str,
            "trendDirection": "up" if rev_target_pct >= 100 else "down",
            "trendText": f"{rev_target_pct:.0f}% to target",
            "trendColorClass": "text-emerald-600" if rev_target_pct >= 100 else "text-rose-500",
            "insightText": f"+{growth:.1f}% revenue growth" if growth >= 0 else f"{growth:.1f}% revenue decline",
        },
        {
            "id": 2,
            "title": "EBITDA %",
            "value": f"{ebitda_pct:.1f}%",
            "trendDirection": "up" if ebitda_diff >= 0 else "down",
            "trendText": f"{'+' if ebitda_diff >= 0 else ''}{ebitda_diff}% vs last period",
            "trendColorClass": "text-emerald-600" if ebitda_diff >= 0 else "text-rose-500",
            "insightText": "Strong profitability margin" if ebitda_pct > 20 else "Margin under pressure",
        },
        {
            "id": 3,
            "title": "Net Cash Flow",
            "value": cash_str,
            "trendDirection": "up" if cash_val >= 0 else "down",
            "trendText": latest.get("Liquidity_Status") or ("Overperforming" if cash_val >= 0 else "Stability Alert"),
            "trendColorClass": "text-emerald-600" if cash_val >= 0 else "text-rose-500",
            "insightText": "Positive cash position" if cash_val >= 0 else "Cash flow risk detected",
        },
        {
            "id": 4,
            "title": "Working Capital",
            "value": f"${work_cap_k:.0f}K",
            "trendDirection": "up" if work_cap_k >= 0 else "down",
            "trendText": f"DSO: {dso:.0f} days",
            "trendColorClass": "text-emerald-600" if work_cap_k >= 0 else "text-rose-500",
            "insightText": f"DPO {dpo:.0f}d · Inv {inv_days:.0f}d",
        },
        {
            "id": 5,
            "title": "Forecast Accuracy",
            "value": f"{forecast_acc:.1f}%",
            "trendDirection": "up" if forecast_acc >= 95 else "down",
            "trendText": f"${round(variance_amt / 1000)}k variance",
            "trendColorClass": "text-emerald-600" if forecast_acc >= 95 else "text-amber-500",
            "insightText": "Model performing well" if forecast_acc >= 95 else "Review forecast assumptions",
        },
        {
            "id": 6,
            "title": "Data Confidence ⭐",
            "value": "High" if data_conf >= 90 else ("Medium" if data_conf >= 60 else "Low"),
            "trendDirection": "none",
            "trendText": f"{data_conf:.1f}% Data Integrity",
            "trendColorClass": "text-emerald-600",
            "insightText": (ai_summary[:60] + "…") if len(ai_summary) > 60 else ai_summary or "Certified by AI layer",
            "isSpecialStyle": True,
        },
    ]


# ─── Working Capital Panel ────────────────────────────────────────────────────

def build_working_capital(latest: dict) -> list:
    return [
        {
            "label": "DSO",
            "value": str(round(_f(latest.get("DSO")))),
            "desc": "Days Sales Outstanding",
            "hoverColor": "hover:border-indigo-300",
            "textHover": "group-hover:text-indigo-600",
        },
        {
            "label": "DPO",
            "value": str(round(_f(latest.get("DPO")))),
            "desc": "Days Payable Outstanding",
            "hoverColor": "hover:border-purple-300",
            "textHover": "group-hover:text-purple-600",
        },
        {
            "label": "Inv. Days",
            "value": str(round(_f(latest.get("Inventory_Days")))),
            "desc": "Inventory Outstanding",
            "hoverColor": "hover:border-emerald-300",
            "textHover": "group-hover:text-emerald-600",
        },
    ]


# ─── Active Risks Panel ───────────────────────────────────────────────────────

def build_risks(latest: dict, verified_latest: dict | None = None) -> list:
    """
    Evaluate active risks.
    - `latest`          : the record used for KPIs (may be a Projected row in Forecast mode)
    - `verified_latest` : the most recent *Verified* (historical) record — used for
                          Variance and DSO checks because those fields are zeroed-out
                          on projected rows by design.
    """
    # Fall back to latest when no verified record is provided
    hist = verified_latest if verified_latest else latest
    risks = []

    # Travel spike — check the historical record (flag is set by anomaly engine on verified rows)
    if _f(hist.get("Anomaly_Travel_Flag")) == 1:
        risks.append({
            "title": "Travel Expense Spike",
            "desc": "Unusual travel spend detected — >40% above rolling average.",
            "level": "High",
            "iconType": "AlertOctagon",
            "iconColor": "text-rose-500",
            "boxClass": "border-rose-100",
            "badgeClass": "bg-rose-100 text-rose-700",
        })

    # Working Capital — use latest (real receivables/payables; also valid for projections)
    if _f(latest.get("Working_Capital")) < 0:
        risks.append({
            "title": "Negative Working Capital",
            "desc": "Payables exceed Receivables + Inventory. Liquidity risk.",
            "level": "High",
            "iconType": "AlertOctagon",
            "iconColor": "text-rose-500",
            "boxClass": "border-rose-100",
            "badgeClass": "bg-rose-100 text-rose-700",
        })

    # Variance — MUST use verified record; projected rows always have Variance_Amount=0
    variance = _f(hist.get("Variance_Amount"))
    if variance < 0:
        risks.append({
            "title": "Revenue Below Forecast",
            "desc": f"Revenue missed forecast by ${abs(round(variance / 1000))}k this period.",
            "level": "Med",
            "iconType": "AlertTriangle",
            "iconColor": "text-amber-500",
            "boxClass": "border-amber-100",
            "badgeClass": "bg-amber-100 text-amber-700",
        })

    # DSO — MUST use verified record; projected DSO ≈ 0 because Receivables=0 on projections
    dso = _f(hist.get("DSO"))
    if dso > 45:
        risks.append({
            "title": "DSO Extension",
            "desc": f"Days Sales Outstanding is {dso:.0f} days — above healthy threshold.",
            "level": "Med",
            "iconType": "AlertTriangle",
            "iconColor": "text-amber-500",
            "boxClass": "border-amber-100",
            "badgeClass": "bg-amber-100 text-amber-700",
        })

    if not risks:
        risks.append({
            "title": "No Active Risks",
            "desc": "All financial indicators are within normal thresholds.",
            "level": "Low",
            "iconType": "Sparkles",
            "iconColor": "text-emerald-500",
            "boxClass": "border-emerald-100",
            "badgeClass": "bg-emerald-100 text-emerald-700",
        })

    return risks


# ─── BU Leaderboard ───────────────────────────────────────────────────────────

def build_bu_leaderboard(matrix: list) -> list:
    by_bu = defaultdict(lambda: {"totalRev": 0, "totalTarget": 0, "growthSum": 0, "count": 0})

    for r in matrix:
        bu = r.get("BU_ID") or "Unknown"
        by_bu[bu]["totalRev"]    += _f(r.get("Net_Revenue"))
        by_bu[bu]["totalTarget"] += _f(r.get("Target_Revenue"))
        by_bu[bu]["growthSum"]   += _f(r.get("Revenue_Growth_Percentage"))
        by_bu[bu]["count"]       += 1

    result = []
    for name, d in by_bu.items():
        score = min(100, round((d["totalRev"] / (d["totalTarget"] or 1)) * 100))
        avg_growth = d["growthSum"] / (d["count"] or 1)
        result.append({
            "name": name,
            "score": score,
            "trend": f"+{avg_growth:.1f}%" if avg_growth >= 0 else f"{avg_growth:.1f}%",
        })

    return sorted(result, key=lambda x: x["score"], reverse=True)


# ─── Revenue Trend Chart ──────────────────────────────────────────────────────

def build_revenue_chart(matrix: list) -> list:
    return [
        {
            "month": _month(r.get("Date")),
            "actual": round(_f(r.get("Net_Revenue")) / 1000) if r.get("Processing_Status") == "Verified" else None,
            "forecast": round(_f(r.get("Forecast_Revenue")) / 1000),
        }
        for r in matrix
    ]


# ─── Margin Bridge (Waterfall) ────────────────────────────────────────────────

def build_margin_bridge(latest: dict) -> list:
    gross_rev   = _f(latest.get("Net_Revenue"))
    cogs        = _f(latest.get("COGS"))
    opex        = _f(latest.get("OpEx"))
    travel      = _f(latest.get("Travel_Exp"))
    gross_margin = gross_rev - cogs
    ebitda       = gross_margin - opex
    net_profit   = ebitda - travel

    return [
        {"name": "Gross Rev",    "bounds": [0, gross_rev],              "diff": gross_rev,    "isTotal": True},
        {"name": "COGS",         "bounds": [gross_margin, gross_rev],   "diff": -cogs,        "isTotal": False},
        {"name": "Gross Margin", "bounds": [0, gross_margin],           "diff": gross_margin, "isTotal": True},
        {"name": "OpEx",         "bounds": [ebitda, gross_margin],      "diff": -opex,        "isTotal": False},
        {"name": "EBITDA",       "bounds": [0, ebitda],                 "diff": ebitda,       "isTotal": True},
        {"name": "Travel",       "bounds": [net_profit, ebitda],        "diff": -travel,      "isTotal": False},
        {"name": "Net Profit",   "bounds": [0, net_profit],             "diff": net_profit,   "isTotal": True},
    ]


# ─── Variance Analysis Chart ──────────────────────────────────────────────────

def build_variance_chart(latest: dict) -> list:
    return [
        {"category": "Net Revenue",  "variance": round(_f(latest.get("Variance_Amount")) / 1000)},
        {"category": "COGS",         "variance": -round(_f(latest.get("COGS")) / 1000)},
        {"category": "OpEx",         "variance": -round(_f(latest.get("OpEx")) / 1000)},
        {"category": "Travel Exp",   "variance": -round(_f(latest.get("Travel_Exp")) / 1000)},
        {"category": "Net Cash",     "variance": round(_f(latest.get("Net_Cash_Flow")) / 1000)},
        {"category": "Working Cap",  "variance": round(_f(latest.get("Working_Capital")) / 1000)},
    ]


# ─── Master formatter ─────────────────────────────────────────────────────────

def aggregate_period(rows: list, agg_type: str) -> dict:
    """Aggregates rows for the given period (MTD, QTD, YTD) and recalculates derived metrics."""
    if not rows:
        return {}

    latest = dict(rows[0])

    # MTD = just the most recent single month
    if agg_type == "MTD":
        return latest

    # Parse the latest date to determine the period boundary
    try:
        latest_date = datetime.strptime(str(latest.get('Date', ''))[:10], "%Y-%m-%d")
    except Exception:
        return latest

    # Collect all rows that fall within the selected period (no break — use continue for resilience)
    valid_rows = []
    for r in rows:
        try:
            d = datetime.strptime(str(r.get('Date', ''))[:10], "%Y-%m-%d")
            if agg_type == "YTD" and d.year == latest_date.year:
                valid_rows.append(r)
            elif agg_type == "QTD" and d.year == latest_date.year and ((d.month - 1) // 3) == ((latest_date.month - 1) // 3):
                valid_rows.append(r)
        except Exception:
            continue  # Skip malformed dates, don't stop

    if not valid_rows:
        return latest

    # --- Sum additive columns ---
    sum_cols = [
        'Net_Revenue', 'Forecast_Revenue', 'Target_Revenue',
        'COGS', 'OpEx', 'Travel_Exp', 'Net_Cash_Flow',
        'Cash_Inflow', 'Cash_Outflow', 'Variance_Amount',
        'EBITDA', 'Net_Profit',
    ]
    for c in sum_cols:
        latest[c] = sum(_f(r.get(c)) for r in valid_rows)

    # --- Recalculate all derived percentages from the aggregated totals ---
    net_rev   = latest.get('Net_Revenue', 0)
    f_rev     = latest.get('Forecast_Revenue', 0)
    target    = latest.get('Target_Revenue', 0)
    cogs      = latest.get('COGS', 0)
    opex      = latest.get('OpEx', 0)
    travel    = latest.get('Travel_Exp', 0)
    cash_flow = latest.get('Net_Cash_Flow', 0)
    ebitda    = latest.get('EBITDA', net_rev - cogs - opex)

    # Revenue vs Target
    latest['Revenue_vs_Target_Percentage'] = (net_rev / target * 100) if target > 0 else 0

    # EBITDA %
    base_for_ebitda = f_rev if net_rev == 0 and f_rev > 0 else net_rev
    latest['EBITDA_Percentage'] = (ebitda / base_for_ebitda * 100) if base_for_ebitda > 0 else 0

    # Net Profit %
    net_profit = ebitda - travel
    latest['Net_Profit'] = net_profit
    latest['Net_Profit_Percentage'] = (net_profit / base_for_ebitda * 100) if base_for_ebitda > 0 else 0

    # Cash Flow Margin
    latest['Cash_Flow_Margin'] = (cash_flow / base_for_ebitda * 100) if base_for_ebitda > 0 else 0

    # Forecast Accuracy — average across the period (not sum)
    acc_vals = [_f(r.get('Forecast_Accuracy')) for r in valid_rows if _f(r.get('Forecast_Accuracy')) > 0]
    latest['Forecast_Accuracy'] = sum(acc_vals) / len(acc_vals) if acc_vals else 0.0

    # Variance %
    latest['Variance_Percentage'] = (latest['Variance_Amount'] / f_rev * 100) if f_rev > 0 else 0

    return latest


def format_dashboard(matrix: list, time_filter: str = "MTD", mode: str = "Forecast") -> dict:
    """Entry point — takes raw DB rows, returns fully shaped frontend payload."""
    if not matrix:
        return {}

    # Separate verified and projected records
    verified_records = [r for r in matrix if r.get("Processing_Status") == "Verified"]
    projected_records = [r for r in matrix if r.get("Processing_Status") == "Projected"]

    # --- FULL MODE-AWARE SELECTION ---
    # If Forecast mode: Look into the upcoming month (first projection)
    # If Actual mode: Look at the last closed month (last verified)
    if mode.lower() == "forecast" and projected_records:
        # We use the newest projection as the "Latest" for the period aggregation
        latest = aggregate_period(projected_records, time_filter)
        prev = verified_records[0] if verified_records else None
    else:
        # Default/Actual: Last closed month
        historical_matrix = verified_records if verified_records else matrix
        latest = aggregate_period(historical_matrix, time_filter)
        prev = historical_matrix[1] if len(historical_matrix) > 1 else None

    # Revenue chart needs chronological order (oldest → newest) including projections
    chronological = list(reversed(matrix))

    # Always pass the latest verified record for risk checks that are meaningless on projections
    verified_latest = verified_records[0] if verified_records else None

    return {
        "kpi_data":           build_kpi_data(latest, prev, mode=mode),
        "working_capital":    build_working_capital(latest),
        "risks":              build_risks(latest, verified_latest=verified_latest),
        "bu_leaderboard":     build_bu_leaderboard(chronological),
        "revenue_chart":      build_revenue_chart(chronological),
        "margin_bridge":      build_margin_bridge(latest),
        "variance_chart":     build_variance_chart(latest),
    }
