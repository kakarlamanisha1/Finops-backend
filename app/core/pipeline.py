import re
import pandas as pd
import os
from app.database.db_manager import DatabaseManager
from app.core.intelligence_engine import IntelligenceEngine
from app.core.doc_processor import DocProcessor

db = DatabaseManager()   # single shared instance, single DB


class FinancialPipeline:
    def __init__(self):
        self.processor = DocProcessor()
        # Adaptive ETL Rules: Maps common variations to our golden schema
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

    # ─── Unstructured Text Parser ────────────────────────────────────────


    def _parse_unstructured_text(self, text: str, source_file: str = "") -> dict:
        """
        Extracts financial values from a raw text blob (PDF receipt / OCR invoice).
        Uses regex patterns to find amounts, dates, and labels.
        Maps them to golden schema columns.
        """
        rec = {}

        # ── 1. Extract Date ───────────────────────────────────────────────────
        date_patterns = [
            r'(?:Date paid|Invoice Date|Date|Period)[:\s]+([A-Za-z]+ ?\d{1,2},? ?\d{4})',
            r'(?:Date paid|Date)[:\s]+(\d{4}-\d{2}-\d{2})',
            r'(\d{1,2}[/-]\d{1,2}[/-]\d{2,4})',
            r'([A-Za-z]+ \d{1,2},? \d{4})',
        ]
        for pat in date_patterns:
            m = re.search(pat, text, re.IGNORECASE)
            if m:
                rec['Date'] = m.group(1).strip()
                break

        # ── 2. Extract Monetary Totals ────────────────────────────────────────
        # Priority order: Amount paid > Total > Subtotal
        amount_patterns = [
            (r'Amount paid[:\s]+\$?([\d,]+\.?\d*)',  'Net_Revenue'),
            (r'Total[:\s]+\$?([\d,]+\.?\d*)',         'Net_Revenue'),
            (r'Subtotal[:\s]+\$?([\d,]+\.?\d*)',      'Net_Revenue'),
            (r'Invoice Amount[:\s]+\$?([\d,]+\.?\d*)', 'Net_Revenue'),
            (r'Revenue[:\s]+\$?([\d,]+\.?\d*)',        'Net_Revenue'),
            (r'(?:COGS|Cost of Goods)[:\s]+\$?([\d,]+\.?\d*)', 'COGS'),
            (r'(?:Operating Expense|OpEx|Expenses)[:\s]+\$?([\d,]+\.?\d*)', 'OpEx'),
            (r'(?:Travel|T&E)[:\s]+\$?([\d,]+\.?\d*)', 'Travel_Exp'),
            (r'(?:Tax|Sales Tax)[:\s]+\$?([\d,]+\.?\d*)', 'OpEx'),  # treat tax as OpEx
            (r'(?:Cash Inflow|Received|Payments Collected)[:\s]+\$?([\d,]+\.?\d*)', 'Cash_Inflow'),
            (r'(?:Cash Outflow|Disbursements|Paid Out)[:\s]+\$?([\d,]+\.?\d*)', 'Cash_Outflow'),
            (r'(?:Receivables|AR|Accounts Receivable)[:\s]+\$?([\d,]+\.?\d*)', 'Receivables'),
            (r'(?:Payables|AP|Accounts Payable)[:\s]+\$?([\d,]+\.?\d*)', 'Payables'),
            (r'(?:Target|Budget)[:\s]+\$?([\d,]+\.?\d*)', 'Target_Revenue'),
        ]
        for pat, field in amount_patterns:
            if field not in rec:   # first match wins per field
                m = re.search(pat, text, re.IGNORECASE)
                if m:
                    try:
                        rec[field] = float(m.group(1).replace(',', ''))
                    except ValueError:
                        pass

        # ── 3. BU / Entity Detection ─────────────────────────────────────────
        bu_match = re.search(
            r'(?:Department|Business Unit|BU|Entity|Branch|Store)[:\s]+([A-Za-z0-9_ -]+)',
            text, re.IGNORECASE
        )
        rec['BU_Name'] = bu_match.group(1).strip() if bu_match else 'FinSight_General'

        # ── 4. Source metadata ────────────────────────────────────────────────
        rec['_source_file'] = source_file
        rec['_source_type'] = 'PDF_TEXT'

        return rec

    # ─── Adaptive ETL Cleaning ────────────────────────────────────────────────
    
    def _map_columns(self, raw_columns: list) -> dict:
        """Adapts incoming arbitrary column names to the target schema."""
        mapping = {}
        for raw_col in raw_columns:
            # Aggressively clean column names: replace underscores and newlines, collapse spaces
            clean_col = str(raw_col).lower().strip()
            clean_col = clean_col.replace('_', ' ').replace('\n', '').replace('\r', '')
            clean_col = ' '.join(clean_col.split()) # compress multiple espacios to 1

            matched = False
            for target, synonyms in self.adaptive_schema.items():
                if any(syn in clean_col for syn in synonyms):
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
        """Self-healing, adaptive cleaner for unstandardized data."""
        
        # 1. Schema Mapping
        col_map = self._map_columns(df.columns)
        df = df.rename(columns=col_map)
        df = df.loc[:, ~df.columns.duplicated()]

        # Ensure all required columns exist with safe defaults
        required = {
            'Date': '2000-01-01', 'BU_ID': 'N/A', 'BU_Name': 'Global_Ingestion',
            'Net_Revenue': 0.0, 'Target_Revenue': 0.0, 'Forecast_Revenue': 0.0,
            'COGS': 0.0, 'OpEx': 0.0, 'Fixed_Cost': 0.0, 'Variable_Cost': 0.0,
            'Cash_Inflow': 0.0, 'Cash_Outflow': 0.0, 'Receivables': 0.0,
            'Payables': 0.0, 'Inventory': 0.0, 'Credit_Sales': 0.0,
            'Credit_Purchases': 0.0, 'Travel_Exp': 0.0,
        }
        for col, default in required.items():
            if col not in df.columns:
                df[col] = default

        # 2. Context & String Cleaning
        for col in ['BU_ID', 'BU_Name']:
            df[col] = df[col].astype(str).str.strip().replace(['nan', 'None', ''], 'Global_Ingestion')

        # 3. Temporal Normalization (Handle weird Date formats)
        df['Date'] = pd.to_datetime(df['Date'], errors='coerce') \
                       .dt.strftime('%Y-%m-%d') \
                       .fillna('2000-01-01')

        # 4. Financial Value Extraction (Strip currencies, commas, trailing text)
        numeric_cols = [
            'Net_Revenue', 'Target_Revenue', 'Forecast_Revenue',
            'COGS', 'OpEx', 'Fixed_Cost', 'Variable_Cost',
            'Cash_Inflow', 'Cash_Outflow', 'Receivables', 'Payables',
            'Inventory', 'Credit_Sales', 'Credit_Purchases', 'Travel_Exp',
        ]
        for col in numeric_cols:
            # Extract only digits and decimal points, ignoring currencies and characters
            extracted = df[col].astype(str).str.extract(r'([-+]?[0-9,]+(?:\.[0-9]+)?)')[0]
            extracted = extracted.str.replace(',', '')
            df[col] = pd.to_numeric(extracted, errors='coerce').fillna(0.0)

        # De-duplicate by keeping the latest loaded record per Date + BU
        df = df.drop_duplicates(subset=['Date', 'BU_ID'], keep='last')

        # 5. ── GOLDEN SCHEMA WHITELIST ─────────────────────────────────────────
        # Drop ANY column that is not part of the official schema.
        # This prevents raw extraction artifacts (_source_file, Raw_PDF_Text,
        # Page, Data_Type, Raw_OCR_Text, etc.) from polluting the database.
        GOLDEN_COLUMNS = [
            'Date', 'BU_ID', 'BU_Name',
            'Net_Revenue', 'Target_Revenue', 'Forecast_Revenue',
            'COGS', 'OpEx', 'Fixed_Cost', 'Variable_Cost',
            'Cash_Inflow', 'Cash_Outflow',
            'Receivables', 'Payables', 'Inventory',
            'Credit_Sales', 'Credit_Purchases',
            'Travel_Exp',
        ]
        # Keep only columns that exist in the dataframe AND are in the whitelist
        cols_to_keep = [c for c in GOLDEN_COLUMNS if c in df.columns]
        return df[cols_to_keep]


    # ─── Upload ───────────────────────────────────────────────────────────────

    def run(self, file_path: str) -> dict:
        """
        Ingest any supported file (CSV/Excel/PDF/Word) into finops.db.
        Returns a dict: {"total": int, "bus": list[str]}
        """
        if not os.path.exists(file_path):
            raise FileNotFoundError(file_path)

        # Use Multimodal DocProcessor instead of raw pandas read
        raw_data = self.processor.process(file_path)
        if not raw_data:
            return {"total": 0, "bus": []}

        # ── Pre-process: Convert raw text blobs to structured records ─────────
        structured = []
        for rec in raw_data:
            raw_text = rec.get('Raw_PDF_Text') or rec.get('Raw_OCR_Text')
            if raw_text:
                # Parse unstructured text into financial fields
                parsed = self._parse_unstructured_text(
                    raw_text,
                    source_file=rec.get('_source_file', '')
                )
                if parsed.get('Net_Revenue') or parsed.get('COGS') or parsed.get('OpEx'):
                    structured.append(parsed)
                    import logging
                    logging.getLogger(__name__).info(
                        f" [Pipeline] Parsed unstructured PDF text → "
                        f"Net_Revenue={parsed.get('Net_Revenue', 0)}, "
                        f"COGS={parsed.get('COGS', 0)}, "
                        f"Date={parsed.get('Date', '?')}, "
                        f"BU={parsed.get('BU_Name', '?')}"
                    )
                else:
                    import logging
                    logging.getLogger(__name__).warning(
                        f" [Pipeline] Could not extract financial values from PDF text. "
                        f"Snippet: {raw_text[:120]}..."
                    )
            else:
                # Already structured (CSV row, table row, Vision output)
                structured.append(rec)

        if not structured:
            return {"total": 0, "bus": []}

        df = pd.DataFrame(structured)
        df = self.refine_data(df)

        if 'BU_Name' not in df.columns:
            return {"total": 0, "bus": []}

        total = 0
        updated_bus = []
        for bu_name, group_df in df.groupby('BU_Name'):
            bu_name = str(bu_name).strip()
            if not bu_name or bu_name.lower() in ('nan', 'global_ingestion', '0'):
                bu_name = 'FinSight_General'

            records = group_df.to_dict(orient='records')
            print(f" [Upload] BU='{bu_name}' → {len(records)} rows (upserting...)")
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
        """
        Run the Intelligence Engine for a specific BU.
        Reads from {bu}_raw, writes computed insights to {bu}_insights.
        """
        print(f" [*] Analysing: '{bu_name}'")

        raw_data = db.fetch_raw(bu_name)
        if not raw_data:
            raise ValueError(f"No raw data found for '{bu_name}'. Upload data first.")

        df = pd.DataFrame(raw_data)
        engine = IntelligenceEngine(bu_name)
        engine.process_insights(df)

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
