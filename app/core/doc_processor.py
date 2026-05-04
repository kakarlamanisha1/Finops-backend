import os
import pandas as pd
import logging
import warnings
import pdfplumber
import fitz  # PyMuPDF
from typing import List, Dict

# --- SILENCE THE NOISE ---
warnings.filterwarnings("ignore")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("DocProcessor")

class DocProcessor:
    """
    Cognitive Extraction Engine — Supports Excel, CSV, and AI-Driven PDF Parsing.
    """
    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(DocProcessor, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return

        self.supported_extensions = {
            '.xlsx': self._process_excel,
            '.xls':  self._process_excel,
            '.csv':  self._process_csv,
            '.pdf':  self._process_pdf,
        }

        self._initialized = True

    # ─── Public Entry Point ───────────────────────────────────────────────────

    def process(self, file_path: str) -> List[Dict]:
        """Routes any file to the correct extractor and tags each record with source metadata."""
        if not os.path.exists(file_path):
            logger.error(f"File not found: {file_path}")
            return []

        ext = os.path.splitext(file_path)[1].lower()
        fn  = self.supported_extensions.get(ext)

        if not fn:
            logger.warning(f"Unsupported format: {ext} — {file_path}.")
            return []

        try:
            logger.info(f" [+] Processing {ext.upper()}: {os.path.basename(file_path)}")
            data = fn(file_path)
            
            # Global cleanup and source tagging
            if not data: return []
            
            for rec in data:
                rec['_source_file'] = os.path.basename(file_path)
                rec['_source_type'] = ext.replace('.', '').upper()
            return data
        except Exception as e:
            logger.error(f" [!] Error processing {file_path}: {e}")
            return []

    # ─── PDF / Invoice Extraction ─────────────────────────────────────────────

    def _process_pdf(self, path: str) -> List[Dict]:
        """
        Deep-Scrape PDF for tables and text. 
        Uses a 'Best-Effort' strategy: Table Extraction -> Text Scraping.
        """
        extracted_records = []
        
        # 1. Try Table Extraction (Best for Structured Invoices)
        try:
            with pdfplumber.open(path) as pdf:
                for page in pdf.pages:
                    tables = page.extract_tables()
                    for table in tables:
                        if len(table) < 2: continue # Skip empty/headerless
                        df = pd.DataFrame(table[1:], columns=table[0])
                        # Clean column names (remove \n and junk)
                        df.columns = [str(c).replace('\n', ' ').strip() for c in df.columns]
                        extracted_records.extend(df.to_dict(orient='records'))
        except Exception as e:
            logger.warning(f" [PDF] Table extraction failed: {e}. Falling back to text scrape.")

        # 2. Fallback: Text Scrape (If no tables found or empty)
        if not extracted_records:
            try:
                doc = fitz.open(path)
                text = ""
                for page in doc:
                    text += page.get_text()
                
                # If we have text, we wrap it in a single record for the AI Pipeline to handle
                # The IntelligenceEngine later uses Bedrock to map this raw text to our schema.
                if text.strip():
                    extracted_records.append({
                        "raw_text": text,
                        "processed_as": "NARRATIVE_INVOICE"
                    })
            except Exception as e:
                logger.error(f" [PDF] Text scrape failed: {e}")

        return extracted_records

    # ─── Excel / CSV ──────────────────────────────────────────────────────────

    def _process_excel(self, path: str) -> List[Dict]:
        all_data = []
        try:
            sheets_dict = pd.read_excel(path, sheet_name=None)
            for sheet_name, df in sheets_dict.items():
                if df.empty: continue
                records = df.to_dict(orient='records')
                for rec in records:
                    rec['Sheet_Name'] = sheet_name
                all_data.extend(records)
            return all_data
        except Exception as e:
            logger.error(f" [Excel] Error reading {path}: {e}")
            try:
                df = pd.read_excel(path)
                return df.to_dict(orient='records')
            except: return []

    def _process_csv(self, path: str) -> List[Dict]:
        try:
            df = pd.read_csv(path)
        except UnicodeDecodeError:
            df = pd.read_csv(path, encoding='latin1')
        return df.to_dict(orient='records')
