"""
Modular Drill-Down API
Returns aggregated data directly from each pillar table for the dedicated module pages.
Routes:
  GET /modules/gl/{bu_name}   → GL: Revenue, COGS, OpEx breakdowns
  GET /modules/ar/{bu_name}   → AR: Receivables, DSO, aging buckets
  GET /modules/ap/{bu_name}   → AP: Payables, DPO, vendor analysis
  GET /modules/cash/{bu_name} → CASH: Inflows, Outflows, Net Cash, runway
"""

import math
import logging
from fastapi import APIRouter, HTTPException
from app.database.db_manager import DatabaseManager
from collections import defaultdict
from datetime import date, datetime

router = APIRouter(prefix="/modules", tags=["Modules"])
db = DatabaseManager()
logger = logging.getLogger("ModulesAPI")


def _safe_float(v, default=0.0):
    try:
        val = float(v) if v is not None else default
        if math.isnan(val):
            return default
        return val
    except (TypeError, ValueError):
        return default


def _normalize_bu(bu_name: str) -> str:
    """Resolves human-readable BU Name to stable machine-readable BU_ID."""
    if bu_name.lower() == "all bu":
        return "All BU"
    
    # Standardize name (Replace space with underscore if needed)
    clean_name = bu_name.replace(" ", "_")
    
    # Resolve to ID (e.g., Zamil_Construction -> BU001)
    target_id = db.resolve_bu_id(clean_name)
    return target_id


def _fmt(v: float) -> str:
    abs_v = abs(v)
    sign = "-" if v < 0 else ""
    if abs_v >= 1_000_000:
        return f"{sign}${abs_v/1_000_000:.2f}M"
    return f"{sign}${abs_v/1_000:.1f}K"


def _get_anchor_date(rows: list) -> date:
    """Finds the latest date in the rows to use as the 'Today' anchor for aging analysis."""
    dates = []
    for r in rows:
        d = r.get("due_date") or r.get("date")
        if not d:
            continue
        if isinstance(d, (date, datetime)):
            dates.append(d if isinstance(d, date) else d.date())
        else:
            try:
                dates.append(datetime.strptime(str(d)[:10], "%Y-%m-%d").date())
            except (ValueError, TypeError):
                pass
    return max(dates) if dates else date.today()


# ─── GL Module ─────────────────────────────────────────────────────────────────

@router.get("/gl/{bu_name}")
async def get_gl_module(bu_name: str):
    bu_name = _normalize_bu(bu_name)
    try:
        if bu_name == "All BU":
            all_bus = db.get_all_bu_ids()
            rows = []
            for b in all_bus:
                rows.extend(db.fetch_gl(b))
        else:
            rows = db.fetch_gl(bu_name)

        if not rows:
            return {"bu": bu_name, "summary": {}, "by_account": [], "by_month": [], "has_data": False}

        total_revenue = sum(_safe_float(r.get("amount")) for r in rows if str(r.get("entry_type", "")).upper() == "CREDIT")
        total_expenses = sum(_safe_float(r.get("amount")) for r in rows if str(r.get("entry_type", "")).upper() == "DEBIT")
        gross_margin = total_revenue - total_expenses * 0.60
        ebitda = total_revenue - total_expenses
        net_profit = ebitda * 0.80

        # By account breakdown
        by_account = defaultdict(float)
        for r in rows:
            acct = str(r.get("account_name") or "Other")
            amt = _safe_float(r.get("amount"))
            entry_type = str(r.get("entry_type", "")).upper()
            by_account[acct] += amt if entry_type == "CREDIT" else -amt

        account_list = sorted(
            [{"account": k, "amount": v, "amount_fmt": _fmt(v)} for k, v in by_account.items()],
            key=lambda x: abs(x["amount"]), reverse=True
        )[:10]

        # By month trend
        by_month = defaultdict(lambda: {"revenue": 0.0, "expenses": 0.0})
        for r in rows:
            raw_date = str(r.get("date") or r.get("Date") or "")[:7]  # YYYY-MM
            if not raw_date:
                continue
            entry_type = str(r.get("entry_type", "")).upper()
            amt = _safe_float(r.get("amount"))
            if entry_type == "CREDIT":
                by_month[raw_date]["revenue"] += amt
            else:
                by_month[raw_date]["expenses"] += amt

        monthly = sorted([
            {
                "month": k,
                "revenue": v["revenue"],
                "expenses": v["expenses"],
                "ebitda": v["revenue"] - v["expenses"],
                "revenue_fmt": _fmt(v["revenue"]),
                "expenses_fmt": _fmt(v["expenses"]),
                "ebitda_fmt": _fmt(v["revenue"] - v["expenses"]),
            }
            for k, v in by_month.items()
        ], key=lambda x: x["month"])

        return {
            "bu": bu_name,
            "has_data": True,
            "summary": {
                "total_revenue": total_revenue,
                "total_expenses": total_expenses,
                "gross_margin": gross_margin,
                "ebitda": ebitda,
                "net_profit": net_profit,
                "ebitda_pct": round(ebitda / total_revenue * 100, 1) if total_revenue > 0 else 0,
                "net_profit_pct": round(net_profit / total_revenue * 100, 1) if total_revenue > 0 else 0,
                "total_revenue_fmt": _fmt(total_revenue),
                "total_expenses_fmt": _fmt(total_expenses),
                "gross_margin_fmt": _fmt(gross_margin),
                "ebitda_fmt": _fmt(ebitda),
                "net_profit_fmt": _fmt(net_profit),
            },
            "by_account": account_list,
            "by_month": monthly,
        }
    except Exception as e:
        import traceback; traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ─── AR Module ─────────────────────────────────────────────────────────────────

@router.get("/ar/{bu_name}")
async def get_ar_module(bu_name: str):
    bu_name = _normalize_bu(bu_name)
    try:
        if bu_name == "All BU":
            all_bus = db.get_all_bu_ids()
            rows = []
            for b in all_bus:
                rows.extend(db.fetch_ar(b))
        else:
            rows = db.fetch_ar(bu_name)

        if not rows:
            return {"bu": bu_name, "summary": {}, "aging": [], "by_month": [], "has_data": False}

        # Dynamic Anchor: Use latest data date as 'Today' for meaningful aging
        today = _get_anchor_date(rows)
        total_receivables = sum(_safe_float(r.get("amount")) for r in rows)
        paid = sum(_safe_float(r.get("amount")) for r in rows if str(r.get("status", "")).upper() == "PAID")
        pending = total_receivables - paid
        collection_pct = round(paid / total_receivables * 100, 1) if total_receivables > 0 else 0

        # DSO approximation
        dso = round((pending / total_receivables * 30), 1) if total_receivables > 0 else 0

        # Aging buckets (based on due_date or invoice_date)
        aging = {"0-30": 0.0, "30-60": 0.0, "60-90": 0.0, "90+": 0.0}
        for r in rows:
            if str(r.get("status", "")).upper() == "PAID":
                continue
            raw = r.get("due_date") or r.get("date")
            try:
                if isinstance(raw, (date, datetime)):
                    inv_date = raw if isinstance(raw, date) else raw.date()
                else:
                    inv_date = datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
                days_old = (today - inv_date).days
            except Exception:
                days_old = 0
            amt = _safe_float(r.get("amount"))
            if days_old <= 30:
                aging["0-30"] += amt
            elif days_old <= 60:
                aging["30-60"] += amt
            elif days_old <= 90:
                aging["60-90"] += amt
            else:
                aging["90+"] += amt

        aging_list = [{"bucket": k, "amount": v, "amount_fmt": _fmt(v)} for k, v in aging.items()]

        # By month trend
        by_month = defaultdict(float)
        for r in rows:
            raw_date = str(r.get("date") or "")[:7]
            if raw_date:
                by_month[raw_date] += _safe_float(r.get("amount"))

        monthly = sorted([
            {"month": k, "receivables": v, "receivables_fmt": _fmt(v)}
            for k, v in by_month.items()
        ], key=lambda x: x["month"])

        return {
            "bu": bu_name,
            "has_data": True,
            "summary": {
                "total_receivables": total_receivables,
                "paid": paid,
                "pending": pending,
                "dso": dso,
                "collection_pct": collection_pct,
                "total_receivables_fmt": _fmt(total_receivables),
                "paid_fmt": _fmt(paid),
                "pending_fmt": _fmt(pending),
            },
            "aging": aging_list,
            "by_month": monthly,
        }
    except Exception as e:
        import traceback; traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ─── AP Module ─────────────────────────────────────────────────────────────────

@router.get("/ap/{bu_name}")
async def get_ap_module(bu_name: str):
    bu_name = _normalize_bu(bu_name)
    try:
        if bu_name == "All BU":
            all_bus = db.get_all_bu_ids()
            rows = []
            for b in all_bus:
                rows.extend(db.fetch_ap(b))
        else:
            rows = db.fetch_ap(bu_name)

        if not rows:
            return {"bu": bu_name, "summary": {}, "aging": [], "by_vendor": [], "by_month": [], "has_data": False}

        # Dynamic Anchor: Use latest data date as 'Today' for meaningful aging
        today = _get_anchor_date(rows)
        total_payables = sum(_safe_float(r.get("amount")) for r in rows)
        paid = sum(_safe_float(r.get("amount")) for r in rows if str(r.get("status", "")).upper() == "PAID")
        pending = total_payables - paid
        payment_pct = round(paid / total_payables * 100, 1) if total_payables > 0 else 0
        dpo = round((pending / (total_payables * 0.6) * 30), 1) if total_payables > 0 else 0

        # AP Aging buckets
        aging = {"0-30": 0.0, "30-60": 0.0, "60-90": 0.0, "90+": 0.0}
        for r in rows:
            if str(r.get("status", "")).upper() == "PAID":
                continue
            raw = r.get("due_date") or r.get("date")
            try:
                if isinstance(raw, (date, datetime)):
                    bill_date = raw if isinstance(raw, date) else raw.date()
                else:
                    bill_date = datetime.strptime(str(raw)[:10], "%Y-%m-%d").date()
                days_old = (today - bill_date).days
            except Exception:
                days_old = 0
            amt = _safe_float(r.get("amount"))
            if days_old <= 30:
                aging["0-30"] += amt
            elif days_old <= 60:
                aging["30-60"] += amt
            elif days_old <= 90:
                aging["60-90"] += amt
            else:
                aging["90+"] += amt

        # Top vendors
        by_vendor = defaultdict(float)
        for r in rows:
            vendor = str(r.get("vendor_name") or "Unknown")
            by_vendor[vendor] += _safe_float(r.get("amount"))
        vendor_list = sorted(
            [{"vendor": k, "amount": v, "amount_fmt": _fmt(v)} for k, v in by_vendor.items()],
            key=lambda x: x["amount"], reverse=True
        )[:8]

        # By month
        by_month = defaultdict(float)
        for r in rows:
            raw_date = str(r.get("date") or "")[:7]
            if raw_date:
                by_month[raw_date] += _safe_float(r.get("amount"))
        monthly = sorted([
            {"month": k, "payables": v, "payables_fmt": _fmt(v)}
            for k, v in by_month.items()
        ], key=lambda x: x["month"])

        return {
            "bu": bu_name,
            "has_data": True,
            "summary": {
                "total_payables": total_payables,
                "paid": paid,
                "pending": pending,
                "dpo": dpo,
                "payment_pct": payment_pct,
                "total_payables_fmt": _fmt(total_payables),
                "paid_fmt": _fmt(paid),
                "pending_fmt": _fmt(pending),
            },
            "aging": [{"bucket": k, "amount": v, "amount_fmt": _fmt(v)} for k, v in aging.items()],
            "by_vendor": vendor_list,
            "by_month": monthly,
        }
    except Exception as e:
        import traceback; traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


# ─── CASH Module ───────────────────────────────────────────────────────────────

@router.get("/cash/{bu_name}")
async def get_cash_module(bu_name: str):
    bu_name = _normalize_bu(bu_name)
    try:
        if bu_name == "All BU":
            all_bus = db.get_all_bu_ids()
            rows = []
            for b in all_bus:
                rows.extend(db.fetch_cash(b))
        else:
            rows = db.fetch_cash(bu_name)

        if not rows:
            return {"bu": bu_name, "summary": {}, "by_month": [], "has_data": False}

        total_inflow = sum(_safe_float(r.get("amount")) for r in rows if str(r.get("transaction_type", "")).upper() in ("INFLOW", "OPERATING", "RECEIPT"))
        total_outflow = sum(_safe_float(r.get("amount")) for r in rows if str(r.get("transaction_type", "")).upper() in ("OUTFLOW", "PAYMENT", "EXPENSE"))
        # If transaction_type is missing, treat positive as inflow
        if total_inflow == 0 and total_outflow == 0:
            for r in rows:
                amt = _safe_float(r.get("amount"))
                if amt >= 0:
                    total_inflow += amt
                else:
                    total_outflow += abs(amt)

        net_cash = total_inflow - total_outflow
        burn_rate = total_outflow / max(len(set(str(r.get("date", ""))[:7] for r in rows if r.get("date"))), 1)
        runway_months = round(total_inflow / burn_rate, 1) if burn_rate > 0 else 0

        # By month trend
        by_month = defaultdict(lambda: {"inflow": 0.0, "outflow": 0.0})
        for r in rows:
            raw_date = str(r.get("date") or "")[:7]
            if not raw_date:
                continue
            amt = _safe_float(r.get("amount"))
            tx_type = str(r.get("transaction_type", "")).upper()
            if tx_type in ("INFLOW", "OPERATING", "RECEIPT") or (not tx_type and amt >= 0):
                by_month[raw_date]["inflow"] += abs(amt)
            else:
                by_month[raw_date]["outflow"] += abs(amt)

        monthly = sorted([
            {
                "month": k,
                "inflow": v["inflow"],
                "outflow": v["outflow"],
                "net": v["inflow"] - v["outflow"],
                "inflow_fmt": _fmt(v["inflow"]),
                "outflow_fmt": _fmt(v["outflow"]),
                "net_fmt": _fmt(v["inflow"] - v["outflow"]),
            }
            for k, v in by_month.items()
        ], key=lambda x: x["month"])

        return {
            "bu": bu_name,
            "has_data": True,
            "summary": {
                "total_inflow": total_inflow,
                "total_outflow": total_outflow,
                "net_cash": net_cash,
                "burn_rate": burn_rate,
                "runway_months": runway_months,
                "total_inflow_fmt": _fmt(total_inflow),
                "total_outflow_fmt": _fmt(total_outflow),
                "net_cash_fmt": _fmt(net_cash),
                "runway_months_fmt": f"{runway_months:.1f} mo",
            },
            "by_month": monthly,
        }
    except Exception as e:
        import traceback; traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/decisions/{bu_name}")
async def get_decisions(bu_name: str):
    bu_name = _normalize_bu(bu_name)
    try:
        # We fetch from the new recommendations table
        if bu_name.lower() == "all bu":
            sql = "SELECT category, priority, insight, action, impact, confidence, roi, created_at FROM recommendations ORDER BY created_at DESC LIMIT 20"
            rows = db.execute_query_fetch(sql)
        else:
            sql = "SELECT category, priority, insight, action, impact, confidence, roi, created_at FROM recommendations WHERE bu_id = %s ORDER BY created_at DESC LIMIT 10"
            rows = db.execute_query_fetch(sql, (bu_name,))
        
        if not rows:
            return {"bu": bu_name, "decisions": [], "has_data": False}

        return {
            "bu": bu_name,
            "decisions": [
                {
                    "category": r[0],
                    "priority": r[1],
                    "insight": r[2],
                    "action": r[3],
                    "impact": r[4],
                    "confidence": float(r[5] or 0),
                    "roi": float(r[6] or 0),
                    "timestamp": r[7].isoformat() if isinstance(r[7], (date, datetime)) else str(r[7])
                } for r in rows
            ],
            "has_data": True
        }
    except Exception as e:
        logger.error(f" [API] Decisions fetch failed for {bu_name}: {e}")
        raise HTTPException(status_code=500, detail=str(e))
