import re
import pandas as pd
import os
import logging
from app.database.db_manager import DatabaseManager
from app.core.intelligence_engine import IntelligenceEngine
from app.core.doc_processor import DocProcessor

# Configure Logger for Pipeline
logger = logging.getLogger(__name__)

db = DatabaseManager()

class FinancialPipeline:
    def __init__(self):
        self.processor = DocProcessor()
        # Elite Adaptive Schema: Enterprise Variations for Golden Schema Mapping
        self.adaptive_schema = {
            'Date': ['date', 'invoice date', 'period', 'month', 'transaction date', 'billing date'],
            'BU_ID': ['bu id', 'dept id', 'store code', 'branch code'], # MUST be above BU_Name to prevent 'bu' matching first
            'BU_Name': ['bu', 'business unit', 'department', 'dept', 'branch', 'store', 'entity'],
            
            # Specialized fields MUST come before General fields (Net_Revenue / OpEx)
            'Target_Revenue': ['target', 'budget', 'planned revenue', 'expected sales', 'forecast', 'revenue target', 'target revenue', 'sales target'],
            'Travel_Exp': ['travel', 't&e', 'entertainment', 'flights', 'hotels'],
            'Fixed_Cost': ['fixed cost', 'rent', 'salary', 'insurance'],
            'Variable_Cost': ['variable cost', 'commission', 'utilities'],
            
            'Net_Revenue': ['revenue', 'total sales', 'invoice amount', 'gross income', 'total payable', 'net sales', 'amount', 'total'],
            'COGS': ['cogs', 'cost of goods', 'materials', 'direct cost'],
            'OpEx': ['opex', 'operating expense', 'expenses', 'amount payable', 'billed', 'costs', 'administrative'],
            
            'Receivables': ['receivables', 'ar', 'accounts receivable', 'unpaid', 'due'],
            'Payables': ['payables', 'ap', 'accounts payable', 'owed'],
            'Inventory': ['inventory', 'stock', 'goods'],
            'Cash_Inflow': ['inflow', 'received', 'cash in', 'payments collected'],
            'Cash_Outflow': ['outflow', 'paid', 'cash out', 'disbursements']
        }

    def _parse_unstructured_text(self, text: str, source_file: str = "") -> dict:
        """Extracts financial values from raw text via regex patterns."""
        rec = {}
        # 1. Date Extraction
        date_patterns = [
            r'(?i)(?:Date paid|Invoice Date|Date|Period|As of)[:\s]+([A-Za-z0-9, ]+)',
            r'(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})',
            r'(\d{4}-\d{2}-\d{2})'
        ]
        for pat in date_patterns:
            m = re.search(pat, text)
            if m:
                rec['Date'] = m.group(1).strip()
                break

        # 2. Monetary Extraction
        amount_patterns = [
            (r'(?i)(?:Amount paid|Total|Subtotal|Revenue|Gross Income)[:\s]+\$?([\d,]+\.?\d*)', 'Net_Revenue'),
            (r'(?i)(?:COGS|Cost of Goods|Direct Cost|Materials)[:\s]+\$?([\d,]+\.?\d*)', 'COGS'),
            (r'(?i)(?:OpEx|Admin|Expenses|Mktg)[:\s]+\$?([\d,]+\.?\d*)', 'OpEx'),
            (r'(?i)(?:Travel|T&E)[:\s]+\$?([\d,]+\.?\d*)', 'Travel_Exp'),
            (r'(?i)(?:Target|Budget)[:\s]+\$?([\d,]+\.?\d*)', 'Target_Revenue')
        ]
        for pat, field in amount_patterns:
            if field not in rec:
                m = re.search(pat, text)
                if m:
                    try:
                        rec[field] = float(m.group(1).replace(',', ''))
                    except: pass

        # ── 3. BU / Entity Detection ─────────────────────────────────────────
        bu_match = re.search(
            r'(?:Department|Business Unit|BU|Entity|Branch|Store)[:\s]+([A-Za-z0-9_ -]+)',
            text, re.IGNORECASE
        )
        rec['BU_Name'] = bu_match.group(1).strip() if bu_match else 'FinSight_General'

        # ── 4. Source metadata ────────────────────────────────────────────────
        rec['_source_file'] = source_file
        return rec

    def _map_columns(self, raw_columns: list) -> dict:
        """Improved fuzzy column mapping."""
        mapping = {}
        for raw_col in raw_columns:
            clean_col = str(raw_col).lower().replace('_', ' ').strip()
            clean_col = ' '.join(clean_col.split())
            
            # Exact Match First
            matched = False
            for target, synonyms in self.adaptive_schema.items():
                if clean_col == target.lower() or any(clean_col == syn for syn in synonyms):
                    mapping[raw_col] = target
                    print(f" [ETL] Matched: '{raw_col}' → {target}")
                    matched = True
                    break
            # If no match but it already perfectly matches our schema by name
            if not matched and raw_col in self.adaptive_schema.keys():
                mapping[raw_col] = raw_col
                print(f" [ETL] Direct Match: '{raw_col}'")
        return mapping

    def refine_data(self, df: pd.DataFrame) -> pd.DataFrame:
        """Advanced Refinement: Handles multi-BU collation and schema enforcement."""
        col_map = self._map_columns(df.columns)
        df = df.rename(columns=col_map)
        
        # Combine duplicated columns by taking the first non-null value per row
        # This prevents data loss if e.g. 'Revenue' and 'Total Sales' both exist and map to 'Net_Revenue'
        df = df.T.groupby(level=0).first().T

        defaults = {
            'Date': '2026-01-01', 'BU_ID': 'N/A', 'BU_Name': 'Global_Ingestion',
            'Net_Revenue': 0.0, 'Target_Revenue': 0.0, 'Forecast_Revenue': 0.0,
            'COGS': 0.0, 'OpEx': 0.0, 'Travel_Exp': 0.0,
            'Cash_Inflow': 0.0, 'Cash_Outflow': 0.0, 'Receivables': 0.0, 'Payables': 0.0, 'Inventory': 0.0
        }
        for col, default in defaults.items():
            if col not in df.columns:
                df[col] = default

        # Clean Identifiers
        for col in ['BU_ID', 'BU_Name']:
            df[col] = df[col].astype(str).str.strip().replace(['nan', 'None', '', '0', '0.0'], 'Global_Ingestion')

        # Temporal Normalization
        df['Date'] = pd.to_datetime(df['Date'], errors='coerce').dt.strftime('%Y-%m-%d').fillna('2026-01-01')

        # Numeric Extraction
        numeric_cols = [
            'Net_Revenue', 'Target_Revenue', 'Forecast_Revenue', 'COGS', 'OpEx', 'Travel_Exp',
            'Cash_Inflow', 'Cash_Outflow', 'Receivables', 'Payables', 'Inventory'
        ]
        for col in numeric_cols:
            extracted = df[col].astype(str).str.extract(r'([-+]?[0-9,]+(?:\.[0-9]+)?)')[0]
            extracted = extracted.str.replace(',', '', regex=False)
            df[col] = pd.to_numeric(extracted, errors='coerce').fillna(0.0)

        # SECURITY FIX: Use Date + BU_ID + BU_Name to prevent over-dropping duplicates
        # This ensures multiple BUs with the same date are PRESERVED.
        df = df.drop_duplicates(subset=['Date', 'BU_ID', 'BU_Name'], keep='last')

        GOLDEN_COLUMNS = [
            'Date', 'BU_ID', 'BU_Name', 'Net_Revenue', 'Target_Revenue', 'Forecast_Revenue',
            'COGS', 'OpEx', 'Travel_Exp', 'Cash_Inflow', 'Cash_Outflow', 'Receivables', 'Payables', 'Inventory'
        ]
        return df[[c for c in GOLDEN_COLUMNS if c in df.columns]]

    def run(self, file_path: str) -> dict:
        """End-to-End ingestion with multimodal support."""
        if not os.path.exists(file_path): raise FileNotFoundError(file_path)

        raw_data = self.processor.process(file_path)
        if not raw_data: return {"total": 0, "bus": []}

        all_records = []
        for rec in raw_data:
            text = rec.get('Raw_PDF_Text') or rec.get('Raw_OCR_Text')
            if text:
                parsed = self._parse_unstructured_text(text, source_file=rec.get('_source_file', ''))
                
                # Retire Gate 4: Now accept ANY record with a core metric
                if any(parsed.get(f) for f in ['Net_Revenue', 'COGS', 'OpEx']):
                    all_records.append(parsed)
            else:
                all_records.append(rec)

        if not all_records: return {"total": 0, "bus": []}

        df = pd.DataFrame(all_records)
        df = self.refine_data(df)

        total = 0
        updated_bus = []
        for bu_name, group_df in df.groupby('BU_Name'):
            bu_name = str(bu_name).strip()
            if not bu_name or bu_name.lower() in ('nan', 'global_ingestion', '0'):
                bu_name = 'FinSight_General'

            records = group_df.to_dict(orient='records')
            db.upsert_raw(bu_name, records)
            total += len(records)
            updated_bus.append(bu_name)

        return {"total": total, "bus": list(set(updated_bus))}

    # ─── Email Two-Stage Ingestion ────────────────────────────────────────────

    def ingest_raw_records(self, raw_data: list) -> dict:
        """
        STAGE 1 (Email Entry Point):
        Accepts raw extracted records (from DocProcessor), stores them ALL
        in Zamil_General_raw first, then auto-routes to per-BU tables.
        """
        if not raw_data:
            return {"total": 0, "bus": []}

        # Step A: Build structured DataFrame
        structured = []
        for rec in raw_data:
            raw_text = rec.get('Raw_PDF_Text') or rec.get('Raw_OCR_Text')
            if raw_text:
                parsed = self._parse_unstructured_text(raw_text, rec.get('_source_file', ''))
                if parsed.get('Net_Revenue') or parsed.get('COGS') or parsed.get('OpEx'):
                    structured.append(parsed)
            else:
                structured.append(rec)

        if not structured:
            return {"total": 0, "bus": []}

        df = pd.DataFrame(structured)
        df = self.refine_data(df)

        # Step B: ALWAYS dump everything into Zamil_General first (inbox/staging table)
        all_records = df.to_dict(orient='records')
        print(f" [Email] Staging {len(all_records)} records into 'FinSight_General_raw' (inbox)...")
        db.upsert_raw('FinSight_General', all_records)

        # Step C: Route to per-BU tables
        return self.route_from_general(df)

    def route_from_general(self, df: pd.DataFrame = None) -> dict:
        """
        STAGE 2 (Auto-Router):
        Reads Zamil_General_raw (or an existing DataFrame), groups by BU_Name,
        and routes each group to its correct {bu_name}_raw table.
        Then triggers Intelligence Engine analysis per BU.
        """
        if df is None:
            # Pull directly from the general inbox table
            raw = db.fetch_raw('FinSight_General')
            if not raw:
                print(" [Router] Zamil_General_raw is empty — nothing to route.")
                return {"total": 0, "bus": []}
            df = pd.DataFrame(raw)

        total = 0
        updated_bus = []

        for bu_name, group_df in df.groupby('BU_Name'):
            bu_name = str(bu_name).strip()
            # Skip generic placeholder rows — they live in General only
            if not bu_name or bu_name.lower() in ('nan', 'global_ingestion', 'finsight_general', '0'):
                continue

            records = group_df.to_dict(orient='records')
            print(f" [Router] BU='{bu_name}' → Routing {len(records)} records to '{bu_name}_raw'...")
            db.upsert_raw(bu_name, records)
            total += len(records)
            updated_bus.append(bu_name)

        # Run Intelligence analysis for every BU that received data
        for bu in set(updated_bus):
            try:
                print(f" [Router] Triggering analysis for '{bu}'...")
                self.analyse_business(bu)
            except Exception as e:
                print(f" [Router] ⚠ Analysis failed for '{bu}': {e}")

        print(f" [Router] ✓ Routing complete. {total} records → {list(set(updated_bus))}")
        return {"total": total, "bus": list(set(updated_bus))}

    # ─── Analyse ─────────────────────────────────────────────────────────────

    def analyse_business(self, bu_name: str) -> int:
        raw_data = db.fetch_raw(bu_name)
        if not raw_data: raise ValueError(f"No data for '{bu_name}'")
        engine = IntelligenceEngine(bu_name)
        engine.process_insights(pd.DataFrame(raw_data))
        return len(raw_data)

        return len(df)

    # ─── List ─────────────────────────────────────────────────────────────────

    def list_available_bus(self) -> list:
        """Lists all BUs that have raw data (can be analysed). Excludes internal units."""
        all_bus = db.list_bus()
        return [bu for bu in all_bus if bu.lower() not in ('finsight_general', 'global_ingestion')]

    def list_analysed_bus(self) -> list:
        """Lists all BUs that have completed insights. Excludes internal units."""
        all_bus = db.list_analysed_bus()
        return [bu for bu in all_bus if bu.lower() not in ('finsight_general', 'global_ingestion')]
