import os
import pandas as pd
import logging
import warnings
from typing import List, Dict

# --- SILENCE THE NOISE ---
warnings.filterwarnings("ignore")

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("DocProcessor")

class DocProcessor:
    """
    Lean Cognitive Extraction Engine — Focus on Structured Data (Excel/CSV).
    OCR and Vision components removed for performance.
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
            logger.warning(f"Unsupported format: {ext} — {file_path}. (OCR/PDF disabled)")
            return []

        try:
            logger.info(f" [+] Processing {ext.upper()}: {os.path.basename(file_path)}")
            data = fn(file_path)
            for rec in data:
                rec['_source_file'] = os.path.basename(file_path)
                rec['_source_type'] = ext.replace('.', '').upper()
            return data
        except Exception as e:
            logger.error(f" [!] Error processing {file_path}: {e}")
            return []

    # ─── Excel / CSV ──────────────────────────────────────────────────────────

    def _process_excel(self, path: str) -> List[Dict]:
        """Reads ALL sheets from an Excel file and tags records with sheet names."""
        all_data = []
        try:
            # Read all sheets as a dictionary of DataFrames
            sheets_dict = pd.read_excel(path, sheet_name=None)
            for sheet_name, df in sheets_dict.items():
                if df.empty:
                    continue
                # Tag records with sheet name for adaptive routing context
                records = df.to_dict(orient='records')
                for rec in records:
                    rec['Sheet_Name'] = sheet_name
                all_data.extend(records)
            return all_data
        except Exception as e:
            logger.error(f" [Excel] Error reading sheets from {path}: {e}")
            # Fallback to first sheet
            try:
                df = pd.read_excel(path)
                return df.to_dict(orient='records')
            except:
                return []

    def _process_csv(self, path: str) -> List[Dict]:
        try:
            df = pd.read_csv(path)
        except UnicodeDecodeError:
            df = pd.read_csv(path, encoding='latin1')
        return df.to_dict(orient='records')
