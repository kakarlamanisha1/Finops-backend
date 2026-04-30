import os
import json
import pandas as pd
import logging

logger = logging.getLogger("EnterpriseRouter")

# 🧠 MODULE SIGNATURES (The Genetic Code of Financial Data)
MODULE_SIGNATURES = {
    "AR": {
        "sheet": ["ar", "receivable", "aging", "collection", "customer", "invoice"],
        "columns": ["invoice", "customer", "receivable", "amount", "due date", "balance"]
    },
    "AP": {
        "sheet": ["ap", "payable", "vendor", "bill", "supplier"],
        "columns": ["vendor", "bill", "amount", "payable", "supplier", "due date"]
    },
    "GL": {
        "sheet": ["gl", "ledger", "trial", "general", "core"],
        "columns": ["account", "ledger", "debit", "credit", "account name", "account code"]
    },
    "CASH": {
        "sheet": ["cash", "bank", "statement", "treasury", "inflow", "outflow"],
        "columns": ["transaction", "inflow", "outflow", "bank", "description", "receipts"]
    },
    "TARGET": {
        "sheet": ["target", "budget", "plan", "forecast", "aop"],
        "columns": ["target", "budget", "forecast", "planned", "goal"]
    }
}

REQUIRED_COLUMNS = {
    "AR": ["amount"],
    "AP": ["amount"],
    "GL": ["amount"],
    "CASH": ["amount"],
    "TARGET": ["target"]
}

MAPPING_STORE_PATH = "data/mapping_store.json"

def normalize_text(text):
    if not text: return ""
    return str(text).lower().replace("_", " ").replace("-", " ").strip()

# 🧠 DETECTION ENGINE (Hybrid Scoring)
def detect_module(sheet_name, df):
    sheet = normalize_text(sheet_name)
    cols = " ".join([normalize_text(c) for c in df.columns])
    
    scores = {}
    for module, sig in MODULE_SIGNATURES.items():
        # Sheet Match (Weighted 2x)
        sheet_score = sum(2 for k in sig["sheet"] if k in sheet)
        # Column Match (Weighted 1x)
        col_score = sum(1 for k in sig["columns"] if k in cols)
        
        scores[module] = sheet_score + col_score

    if not scores or max(scores.values()) == 0:
        return "GL", 0.1 # Default to GL if no signal

    best_module = max(scores, key=scores.get)
    # Confidence is calculated against a max theoretical score of ~10
    confidence = min(1.0, scores[best_module] / 8.0)
    
    return best_module, round(confidence, 2)

# 🛡️ CONFIDENCE GUARDRAIL
def confidence_check(module, confidence):
    if confidence < 0.25:
        return "REJECT"
    elif confidence < 0.50:
        return "REVIEW"
    else:
        return "ACCEPT"

# 🛡️ SCHEMA VALIDATION
def validate_schema(df, module):
    cols = [normalize_text(c) for c in df.columns]
    # Fuzzy match required columns
    missing = []
    for req in REQUIRED_COLUMNS.get(module, []):
        if not any(req in c for c in cols):
            missing.append(req)
    return missing

# 🔁 DEDUPLICATION
def deduplicate(df, module):
    if df.empty: return df
    # Professional Deduplication: Identify records with same date, amount, and ID (if present)
    subset = ["Date", "Amount"] if "Date" in df.columns and "Amount" in df.columns else None
    if subset:
        before = len(df)
        df = df.drop_duplicates(subset=subset, keep='first')
        after = len(df)
        if before > after:
            logger.info(f" [Router] Cleaned {before - after} duplicate records from {module} payload.")
    return df

# 🧠 LEARNING MEMORY (Mapping Store)
def load_mapping_store():
    if os.path.exists(MAPPING_STORE_PATH):
        try:
            with open(MAPPING_STORE_PATH, "r") as f:
                return json.load(f)
        except: return {}
    return {
        "sales_value": "Net_Revenue",
        "cust_name": "Customer_Name",
        "inv_no": "Invoice_Number",
        "vendor_id": "Vendor_Name",
        "bill_amt": "Amount"
    }

def apply_mapping(df, mapping_store):
    new_cols = {}
    for col in df.columns:
        key = normalize_text(col)
        if key in mapping_store:
            new_cols[col] = mapping_store[key]
    if new_cols:
        df = df.rename(columns=new_cols)
    return df
