import os
import json
import pandas as pd
import logging
from typing import Dict, List, Tuple, Optional

logger = logging.getLogger("EnterpriseRouter")

# 🧠 MODULE SIGNATURES (Enterprise-Grade Fingerprinting)
SIGNATURES = {
    "GL": {
        "columns": ["account_name", "entry_type", "account_code", "debit", "credit"],
        "keywords": ["ledger", "journal", "trial balance", "general ledger"],
        "required": ["date", "bu_name", "account_name", "amount"],
        "weight": 1.0
    },
    "AR": {
        "columns": ["invoice_number", "customer_name", "receivable", "aging", "balance"],
        "keywords": ["ar aging", "receivables", "customer statement", "collection"],
        "required": ["date", "bu_name", "invoice_amount"],
        "weight": 1.0
    },
    "AP": {
        "columns": ["vendor_name", "bill_number", "payable", "supplier"],
        "keywords": ["ap aging", "payables", "vendor bill", "disbursement"],
        "required": ["date", "bu_name", "amount"],
        "weight": 1.0
    },
    "CASH": {
        "columns": ["transaction_type", "bank_name", "receipts", "payments", "inflow"],
        "keywords": ["cash flow", "bank statement", "liquidity", "cash position"],
        "required": ["date", "bu_name", "amount", "transaction_type"],
        "weight": 1.0
    },
    "TARGET": {
        "columns": ["target_revenue", "budget_amount", "planned_ebitda", "aop"],
        "keywords": ["financial target", "budget plan", "aop 2026", "forecast goal"],
        "required": ["target_revenue", "bu_name"],
        "weight": 1.0
    }
}

MAPPING_STORE_PATH = "data/mapping_store.json"

def normalize_text(text):
    if not text: return ""
    return str(text).lower().replace("_", " ").replace("-", " ").strip()

class EnterpriseRouter:
    def __init__(self):
        self.mapping_store = self._load_mapping_store()
        os.makedirs("data", exist_ok=True)

    def _load_mapping_store(self) -> Dict:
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
            "bill_amt": "Amount",
            "txn_type": "Transaction_Type"
        }

    def _save_mapping_store(self):
        with open(MAPPING_STORE_PATH, "w") as f:
            json.dump(self.mapping_store, f, indent=2)

    def detect_module(self, sheet_name: str, df: pd.DataFrame) -> Tuple[str, float]:
        """Detects the module (AR, AP, etc) using sheet names and column signatures."""
        s_name = sheet_name.upper()
        
        # 1. Sheet Name Hard Overrides (High Priority)
        if "TARGET" in s_name or "BUDGET" in s_name: return "TARGET", 1.0
        if "AR" in s_name or "RECEIVABLE" in s_name: return "AR", 1.0
        if "AP" in s_name or "PAYABLE" in s_name: return "AP", 1.0
        if "CASH" in s_name or "BANK" in s_name: return "CASH", 1.0
        if "GL" in s_name or "LEDGER" in s_name: return "GL", 1.0

        # 2. Column Signature Matching (Weighted Scoring)
        cols = [str(c).lower() for c in df.columns]
        
        scores = {}
        for module, sig in SIGNATURES.items():
            score = 0
            
            # Column Match Signal (Strong)
            col_matches = sum(1 for c in cols if any(k in c for k in sig["columns"]))
            score += col_matches * 1.5
            
            # Keyword Signal (Medium)
            if any(k in s_name.lower() for k in sig["keywords"]):
                score += 2.0
                
            scores[module] = score

        if not scores or max(scores.values()) < 1.5:
            logger.warning(f" [Router] NO CONFIDENT MATCH for sheet '{sheet_name}'. Scores: {scores}")
            return None, 0.0

        best_module = max(scores, key=scores.get)
        confidence = min(1.0, scores[best_module] / 5.0)
        
        logger.info(f" [Router] Sheet '{sheet_name}' -> {best_module} (Confidence: {confidence})")
        return best_module, round(confidence, 2)

    def confidence_check(self, module: str, confidence: float) -> str:
        if confidence >= 0.8: return "ACCEPT"
        if confidence >= 0.5: return "REVIEW"
        return "REJECT"

    def validate_schema(self, df: pd.DataFrame, module: str) -> List[str]:
        """Verifies if the dataframe contains the absolute minimum columns for the module."""
        REQUIRED_SCHEMA = {
            "GL": ["Date", "BU_ID", "BU_Name", "Account_Name", "Amount", "Entry_Type"],
            "AR": ["Date", "BU_ID", "BU_Name", "Invoice_Amount"],
            "AP": ["Date", "BU_ID", "BU_Name", "Amount"],
            "CASH": ["Date", "BU_ID", "BU_Name", "Amount", "Transaction_Type"],
            "TARGET": ["Date", "BU_ID", "BU_Name", "Target_Revenue"]
        }
        
        if module not in REQUIRED_SCHEMA: return []
        
        cols = [str(c).lower() for c in df.columns]
        required = [r.lower() for r in REQUIRED_SCHEMA[module]]
        
        missing = [REQUIRED_SCHEMA[module][i] for i, r in enumerate(required) if r not in cols]
        
        if missing:
            logger.warning(f" [Schema Error] {module} missing: {missing}")
            
        return missing

    def apply_mapping(self, df: pd.DataFrame) -> pd.DataFrame:
        new_cols = {}
        for col in df.columns:
            key = normalize_text(col)
            if key in self.mapping_store:
                new_cols[col] = self.mapping_store[key]
        
        if new_cols:
            df = df.rename(columns=new_cols)
        return df

    def learn_mapping(self, raw_col: str, mapped_col: str):
        self.mapping_store[normalize_text(raw_col)] = mapped_col
        self._save_mapping_store()

# Functional Interface for Pipeline Compatibility (Enterprise Router Singleton)
_router = EnterpriseRouter()

def detect_module(sheet_name, df): return _router.detect_module(sheet_name, df)
def confidence_check(module, confidence): return _router.confidence_check(module, confidence)
def validate_schema(df, module): return _router.validate_schema(df, module)
def apply_mapping(df, mapping_store=None): return _router.apply_mapping(df)
def load_mapping_store(): return _router.mapping_store # Return the live store

def deduplicate(df: pd.DataFrame, module: str) -> pd.DataFrame:
    """
    Professional Deduplication (Module-Aware).
    Prevents data loss in multi-sheet files by using appropriate uniqueness constraints.
    """
    if df.empty: return df
    
    # 1. Start with safe identifiers
    subset = ["Date"]
    if "BU_ID" in df.columns: subset.append("BU_ID")
    elif "BU_Name" in df.columns: subset.append("BU_Name")

    # 2. Add module-specific granularity
    if module == "GL":
        # GL needs to keep both Credit and Debit, and different accounts on the same day
        for col in ["Amount", "Entry_Type", "Account_Name", "Account_Code"]:
            if col in df.columns: subset.append(col)
    
    elif module == "AR":
        # AR looks for unique invoices
        if "Invoice_Number" in df.columns: subset.append("Invoice_Number")
        elif "Invoice_Amount" in df.columns: subset.append("Invoice_Amount")
        else: subset.append("Amount")

    elif module == "AP":
        if "Bill_Number" in df.columns: subset.append("Bill_Number")
        else: subset.append("Amount")

    else:
        # Generic fallback
        if "Amount" in df.columns: subset.append("Amount")

    # 3. Final unique check
    return df.drop_duplicates(subset=subset, keep='first')
