import re
import pandas as pd
import os
import json
import logging
from datetime import datetime
from app.database.db_manager import DatabaseManager
from app.core.intelligence_engine import IntelligenceEngine
from app.core.doc_processor import DocProcessor
from app.core.router import (
    detect_module, confidence_check, validate_schema, 
    deduplicate, load_mapping_store, apply_mapping
)

# Configure Logger for Pipeline
logger = logging.getLogger(__name__)

db = DatabaseManager()

class FinancialPipeline:
    def __init__(self):
        self.processor = DocProcessor()
        self.mapping_store = load_mapping_store()
        self.adaptive_schema = {
            'Date': ['date', 'invoice date', 'period', 'month', 'transaction date', 'billing date'],
            'BU_ID': ['bu id', 'dept id', 'store code', 'branch code'],
            'BU_Name': ['bu', 'business unit', 'department', 'dept', 'branch', 'store', 'entity', 'company code', 'company'],
            
            'Target_Revenue': ['target', 'budget', 'planned revenue', 'expected sales', 'forecast'],
            'Travel_Exp': ['travel', 't&e', 'entertainment', 'flights', 'hotels'],
            'Fixed_Cost': ['fixed cost', 'rent', 'salary', 'insurance'],
            'Variable_Cost': ['variable cost', 'commission', 'utilities'],
            
            'Net_Revenue': ['revenue', 'total sales', 'invoice amount', 'invoice total', 'total amount', 'gross income', 'total payable', 'net sales', 'amount', 'total', 'amount due', 'balance', 'receipts', 'daily receipts'],
            'Amount': ['amount', 'invoice total', 'total amount', 'total', 'value', 'price'],
            'COGS': ['cogs', 'cost of goods', 'materials', 'direct cost'],
            'OpEx': ['opex', 'operating expense', 'expenses', 'amount payable', 'billed', 'costs', 'administrative'],
            
            'Receivables': ['receivables', 'ar', 'accounts receivable', 'unpaid', 'due', 'amount due', 'balance'],
            'Payables': ['payables', 'ap', 'accounts payable', 'owed', 'bill amount'],
            'Inventory': ['inventory', 'stock', 'goods'],
            'Cash_Inflow': ['inflow', 'received', 'cash in', 'payments collected'],
            'Cash_Outflow': ['outflow', 'paid', 'cash out', 'disbursements']
        }

    def _clean_for_json(self, data):
        """Converts Timestamps and complex objects to strings for JSON serialization."""
        if isinstance(data, dict):
            return {str(k): self._clean_for_json(v) for k, v in data.items()}
        elif isinstance(data, list):
            return [self._clean_for_json(v) for v in data]
        elif hasattr(data, 'isoformat'):
            return data.isoformat()
        elif pd.isna(data):
            return None
        return data

    def _safe_num(self, val):
        """Robust numeric conversion with CFO-grade guardrails."""
        try:
            if val is None: return 0.0
            if isinstance(val, (int, float)): 
                num = float(val)
            else:
                # Remove currency symbols, commas, and whitespace
                clean = re.sub(r'[^\d.-]', '', str(val))
                num = float(clean) if clean else 0.0
            
            # GUARDRAIL: Prevent Numeric Overflow (Postgres NUMERIC(18,2) limit)
            # Cap at 1 quadrillion - 1 (10^15 - 1)
            MAX_VAL = 999_999_999_999_999.0
            if num > MAX_VAL:
                logger.warning(f" [V6 Guardrail] Value {num} exceeds limit. Capping at {MAX_VAL}")
                return MAX_VAL
            if num < -MAX_VAL:
                return -MAX_VAL
                
            return round(num, 2)
        except:
            return 0.0


    def _ensure_metadata(self, df: pd.DataFrame, file_path: str = None) -> pd.DataFrame:
        """Ensures Date and BU identifiers exist via smart fallback and filename hints."""
        # 1. Date Detection & NaN Hardening
        date_cols = ["date", "invoice date", "transaction date", "period", "billing date"]
        found_date = False
        cols_lower = [str(c).lower() for c in df.columns]
        
        for c in df.columns:
            if str(c).lower() in date_cols:
                df["Date"] = pd.to_datetime(df[c], errors='coerce').dt.strftime('%Y-%m-%d')
                # Fix NaTs/NaNs in Date column
                df["Date"] = df["Date"].fillna(datetime.now().strftime('%Y-%m-%d'))
                found_date = True
                break
        if "Date" not in df.columns:
            df["Date"] = datetime.now().strftime('%Y-%m-%d')

        # 2. BU Resolution (Enterprise Identity Logic)
        # ✅ FIX 2 — DO NOT remap BU if BU_ID already exists
        if "BU_ID" not in df.columns:
            bu_cols = ["bu_name", "bu", "business unit", "company code", "company", "entity"]
            found_bu_name = "Zamil_Management"
            for c in df.columns:
                if str(c).lower() in bu_cols:
                    val = df[c].iloc[0] if not df.empty else None
                    if val and str(val).lower() not in ["nan", "none", "", "n/a"]:
                        found_bu_name = str(val).strip()
                        break
            
            # Filename Hinting Fallback
            if found_bu_name == "Zamil_Management" and file_path:
                fname = os.path.basename(file_path).lower()
                if "steel" in fname: found_bu_name = "Zamil Steel"
                elif "concrete" in fname: found_bu_name = "Zamil Concrete"
                elif "glass" in fname: found_bu_name = "Zamil Glass"

            # Resolve to stable BU_ID
            # Apply to entire column if it's multiple BUs per file
            df["BU_Name"] = found_bu_name # Fallback
            if any(c.lower() == "bu_name" for c in df.columns):
                df["BU_ID"] = df.apply(lambda row: db.resolve_bu_id(str(row.get("BU_Name", found_bu_name))), axis=1)
            else:
                df["BU_ID"] = db.resolve_bu_id(found_bu_name)
                df["BU_Name"] = found_bu_name

        # ✅ FIX 3 & 4 — Debug print and Safety Check
        unique_bus = df["BU_ID"].unique()
        logger.info(f" [Pipeline] Detected BUs: {unique_bus}")
        if len(unique_bus) == 1:
            logger.warning(f" [Pipeline] WARNING: Only one BU detected ({unique_bus[0]}) — possible mapping issue if multi-BU file.")

        assert df["BU_ID"].notnull().all(), "BU_ID missing!"
        return df

    # --- Modular Transformers ---

    def transform_target(self, df: pd.DataFrame, source_file: str) -> list:
        records = []
        for _, r in df.iterrows():
            records.append({
                "bu_id": r.get("BU_ID"),
                "date": r.get("Date"),
                "target_revenue": self._safe_num(r.get("Target_Revenue")),
                "target_ebitda": self._safe_num(r.get("Target_EBITDA")),
                "target_cash": self._safe_num(r.get("Target_Cash")),
                "_source_file": os.path.basename(source_file)
            })
        return records

    def transform_ar(self, df: pd.DataFrame, source_file: str) -> list:
        records = []
        for _, r in df.iterrows():
            records.append({
                "bu_id": r.get("BU_ID"),
                "invoice_number": str(r.get("Invoice No") or r.get("Invoice Number") or r.get("invoice_number", "N/A")),
                "customer_name": str(r.get("Customer Name") or r.get("Customer", "Unknown")),
                "date": r.get("Date"),
                "amount": self._safe_num(r.get("Invoice_Amount") or r.get("Amount") or r.get("Amount Due") or r.get("Balance")),
                "status": str(r.get("Status", "PENDING")).upper(),
                "extra_data": json.dumps(self._clean_for_json({
                    **{k: v for k, v in r.items() if k not in ["BU_ID", "BU_Name", "Date", "Amount", "Status"]},
                    "_source_file": os.path.basename(source_file)
                }))
            })
        return records

    def transform_cash(self, df: pd.DataFrame, source_file: str) -> list:
        records = []
        for _, r in df.iterrows():
            records.append({
                "bu_id": r.get("BU_ID"),
                "date": r.get("Date"),
                "amount": self._safe_num(r.get("Receipts (USD)") or r.get("Amount") or r.get("Total")),
                "transaction_type": str(r.get("Transaction_Type", "INFLOW" if self._safe_num(r.get("Receipts (USD)")) > 0 else "OUTFLOW")).upper(),
                "description": str(r.get("Bank Name") or r.get("Description", "Bank Transaction")),
                "extra_data": json.dumps(self._clean_for_json({
                    **{k: v for k, v in r.items() if k not in ["BU_ID", "BU_Name", "Date", "Amount"]},
                    "_source_file": os.path.basename(source_file)
                }))
            })
        return records

    def transform_ap(self, df: pd.DataFrame, source_file: str) -> list:
        records = []
        for _, r in df.iterrows():
            records.append({
                "bu_id": r.get("BU_ID"),
                "bill_number": str(r.get("Bill No") or r.get("Bill Number") or "N/A"),
                "vendor_name": str(r.get("Vendor Name") or r.get("Vendor", "Unknown")),
                "date": r.get("Date"),
                "amount": self._safe_num(r.get("Amount")),
                "status": str(r.get("Status", "PENDING")).upper(),
                "extra_data": json.dumps(self._clean_for_json({
                    **{k: v for k, v in r.items() if k not in ["BU_ID", "BU_Name", "Date", "Amount"]},
                    "_source_file": os.path.basename(source_file)
                }))
            })
        return records

    def transform_gl(self, df: pd.DataFrame, source_file: str) -> list:
        records = []
        for _, r in df.iterrows():
            # Use mapped columns if available, fallback to raw or defaults
            account_code = str(r.get("Account_Code") or r.get("Account Code") or "REV_100")
            account_name = str(r.get("Account_Name") or r.get("Account Name") or "General Entry")
            
            # Logic: If account name contains 'Revenue' or code starts with 'REV', it's likely CREDIT
            # If it contains 'Expense', 'Cost', 'Salary', 'Rent', it's likely DEBIT
            entry_type = str(r.get("Entry_Type") or r.get("entry_type") or "").upper()
            amount = self._safe_num(r.get("Net_Revenue") or r.get("Amount") or r.get("total_amount"))
            
            if not entry_type:
                if "REV" in account_code or "Revenue" in account_name:
                    entry_type = "CREDIT"
                else:
                    entry_type = "DEBIT" # Conservative fallback for GL
            
            # Preserve original description if available, otherwise fallback
            raw_desc = str(r.get("Description") or r.get("description") or r.get("Remarks") or r.get("Memo") or "")
            description = raw_desc if raw_desc else "GL Entry"
            
            records.append({
                "bu_id": r.get("BU_ID"),
                "date": r.get("Date"),
                "account_code": account_code,
                "account_name": account_name,
                "amount": amount,
                "entry_type": entry_type,
                "description": description,
                "extra_data": json.dumps(self._clean_for_json({
                    **{k: v for k, v in r.items() if k not in ["BU_ID", "BU_Name", "Date", "Amount", "Entry_Type", "Account_Code", "Account_Name", "Description", "description", "Remarks", "Memo"]},
                    "_source_file": os.path.basename(source_file)
                }))
            })
        return records

    def run(self, file_path: str) -> dict:
        """End-to-End ingestion with Enterprise Adaptive Routing."""
        if not os.path.exists(file_path): raise FileNotFoundError(file_path)

        raw_data = self.processor.process(file_path)
        if not raw_data: return {"total": 0, "bus": []}

        full_df = pd.DataFrame(raw_data)
        sheets = full_df["Sheet_Name"].unique() if "Sheet_Name" in full_df.columns else ["default"]
        results = {"total": 0, "bus": set(), "modules": set()}
        
        for sheet in sheets:
            df = full_df[full_df["Sheet_Name"] == sheet].copy() if sheet != "default" else full_df.copy()
            if df.empty: continue
            
            # 1. APPLY LEARNING MEMORY (Mapping)
            df = apply_mapping(df, self.mapping_store)
            
            # 2. DETECTION & CONFIDENCE
            # For AI Extracted sheets, we force confidence as it's already structured by LLM
            if sheet == "AI_Extracted":
                module, confidence = "GL", 1.0
            else:
                module, confidence = detect_module(sheet, df)
            
            decision = confidence_check(module, confidence)
            
            logger.info(f" [Router] {sheet} -> {module} (Confidence: {confidence}) -> Decision: {decision}")
            
            if decision == "REJECT":
                logger.warning(f" [Router] Sheet '{sheet}' rejected due to low confidence ({confidence})")
                continue

            # 3. METADATA & DEDUPLICATION (Enrich before validation)
            # CRITICAL: Drop columns that are entirely NaN to prevent 'pollution' from other sheets
            df = df.dropna(axis=1, how='all')
            
            df = self._ensure_metadata(df, file_path)
            df = deduplicate(df, module)

            # 4. SCHEMA VALIDATION (Strict)
            missing = validate_schema(df, module)
            if missing:
                logger.warning(f" [Router] Sheet '{sheet}' identified as {module} but missing critical columns: {missing}")
                # We still proceed but logs will show the issue
            
            # 5. ROUTE TO DB
            results["modules"].add(module)
            results["bus"].update(list(df["BU_Name"].unique()))
            results["total"] += len(df)

            if module == "TARGET":
                records = self.transform_target(df, file_path)
                db.upsert_targets(records)
            elif module == "AR":
                records = self.transform_ar(df, file_path)
                db.upsert_ar(records)
            elif module == "AP":
                records = self.transform_ap(df, file_path)
                db.upsert_ap(records)
            elif module == "CASH":
                records = self.transform_cash(df, file_path)
                db.upsert_cash(records)
            elif module == "GL":
                records = self.transform_gl(df, file_path)
                db.upsert_gl(records)
            else:
                logger.error(f" [V6 Pipeline] UNIDENTIFIED MODULE destination for '{sheet}'. Data was NOT ingested.")

        # 6. Global Analysis Trigger
        has_data = any(m != "TARGET" for m in results["modules"])
        if has_data:
            # Trigger analysis for the specific BU_IDs processed
            for bu_id in df["BU_ID"].unique():
                try: self.analyse_business(bu_id)
                except Exception as e: logger.error(f" [V6 Engine] Analysis failed for '{bu_id}': {e}")

        return {"total": results["total"], "bus": list(results["bus"]), "modules": list(results["modules"])}

    def _map_columns(self, raw_columns: list) -> dict:
        """Fuzzy column mapping for summary reports."""
        mapping = {}
        for raw_col in raw_columns:
            clean_col = str(raw_col).lower().replace('_', ' ').strip()
            for target, synonyms in self.adaptive_schema.items():
                if clean_col == target.lower() or any(clean_col == syn for syn in synonyms):
                    mapping[raw_col] = target
                    break
        return mapping

    def ingest_raw_records(self, raw_data: list) -> dict:
        """
        STAGE 1 (Email Entry Point):
        Accepts raw extracted records, applies Enterprise Adaptive Routing per Sheet.
        """
        if not raw_data: return {"total": 0, "bus": []}

        full_df = pd.DataFrame(raw_data)
        source = raw_data[0].get("_source_file", "email_attachment")
        
        sheets = full_df["Sheet_Name"].unique() if "Sheet_Name" in full_df.columns else ["default"]
        results = {"total": 0, "bus": set(), "modules": set()}

        for sheet in sheets:
            df = full_df[full_df["Sheet_Name"] == sheet].copy() if sheet != "default" else full_df.copy()
            if df.empty: continue
            
            # 1. APPLY LEARNING MEMORY (Mapping)
            df = apply_mapping(df, self.mapping_store)
            
            # 2. DETECTION & CONFIDENCE
            module, confidence = detect_module(sheet, df)
            decision = confidence_check(module, confidence)
            
            logger.info(f" [Email Router] {sheet} -> {module} (Confidence: {confidence}) -> Decision: {decision}")
            
            if decision == "REJECT":
                logger.warning(f" [Email Router] Sheet '{sheet}' rejected due to low confidence ({confidence})")
                continue

            # 3. METADATA & DEDUPLICATION (Enrich before validation)
            df = self._ensure_metadata(df, source)
            df = deduplicate(df, module)

            # 4. SCHEMA VALIDATION
            missing = validate_schema(df, module)
            if missing:
                logger.warning(f" [Email Router] Sheet '{sheet}' missing critical columns: {missing}")
            
            # 5. ROUTE TO DB
            results["modules"].add(module)
            results["bus"].update(list(df["BU_Name"].unique()))
            results["total"] += len(df)

            if module == "TARGET":
                records = self.transform_target(df, source)
                db.upsert_targets(records)
            elif module == "AR":
                records = self.transform_ar(df, source)
                db.upsert_ar(records)
            elif module == "AP":
                records = self.transform_ap(df, source)
                db.upsert_ap(records)
            elif module == "CASH":
                records = self.transform_cash(df, source)
                db.upsert_cash(records)
            elif module == "GL":
                records = self.transform_gl(df, source)
                db.upsert_gl(records)
            else:
                logger.error(f" [V6 Pipeline] UNIDENTIFIED MODULE destination for '{sheet}'. Data was NOT ingested.")

        # 6. Final Analysis Trigger
        has_data = any(m != "TARGET" for m in results["modules"])
        if has_data:
            for bu in results["bus"]:
                try: self.analyse_business(bu)
                except Exception as e: logger.error(f" [V6 Engine] Analysis failed for '{bu}': {e}")

        return {"total": results["total"], "bus": list(results["bus"]), "modules": list(results["modules"])}

    def analyse_business(self, bu_name: str) -> int:
        engine = IntelligenceEngine(bu_name)
        num_records = engine.process_insights()
        print(f" [OK] Intelligence Analysis Complete for '{bu_name}'.")
        return num_records

    def list_available_bus(self) -> list:
        all_bus = db.list_bus()
        return [bu for bu in all_bus if bu.lower() not in ('finsight_general', 'global_ingestion', 'zamil_group', 'zamil group')]
