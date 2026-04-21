import os
import pandas as pd
import pdfplumber
import docx
import fitz  # PyMuPDF
from PIL import Image
from paddleocr import PaddleOCR
import json
import logging
import warnings
from typing import List, Dict

# --- SILENCE THE NOISE ---
os.environ['GLOG_minloglevel'] = '3'
os.environ['PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK'] = 'True'
os.environ['GRPC_VERBOSITY'] = 'ERROR'
warnings.filterwarnings("ignore")

logging.getLogger("ppocr").setLevel(logging.ERROR)
logging.getLogger("paddlex").setLevel(logging.ERROR)
logging.getLogger("paddle").setLevel(logging.ERROR)

from app.core.vision_engine import VisionEngine
from app.core.image_analyzer import ImageAnalyzer

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("DocProcessor")


class DocProcessor:
    """
    Cognitive Extraction Engine — Rule-Based Routing.

    Classification Policy (NO vision API for classification):
      - Rule-based OpenCV classifier (ImageAnalyzer.classify_locally) decides routing.
      - TEXT / SCAN   → PaddleOCR (local, free)
      - CHART / GRAPH → Gemini Vision (cloud, only when confirmed by rules)
      - Fallback      → Gemini Vision only if PaddleOCR output is unintelligible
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
            '.docx': self._process_word,
            '.png':  self._process_image,
            '.jpg':  self._process_image,
            '.jpeg': self._process_image,
        }

        # PaddleOCR — used for all text/invoice/scanned document images
        try:
            self.ocr_engine = PaddleOCR(use_angle_cls=True, lang='en', enable_mkldnn=False)
            logger.debug(" [DocProcessor] PaddleOCR initialized successfully.")
        except Exception as e:
            self.ocr_engine = None
            logger.warning(f" [!] PaddleOCR init failed: {e}. Scanned docs will fall back to Gemini Vision.")

        # Gemini Vision — used ONLY for confirmed charts/graphs
        self.vision_engine = VisionEngine()

        self.temp_img_dir = "data/temp_images"
        os.makedirs(self.temp_img_dir, exist_ok=True)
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
            logger.warning(f"Unsupported format: {ext} — {file_path}")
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
        return pd.read_excel(path).to_dict(orient='records')

    def _process_csv(self, path: str) -> List[Dict]:
        try:
            df = pd.read_csv(path)
        except UnicodeDecodeError:
            df = pd.read_csv(path, encoding='latin1')
        return df.to_dict(orient='records')

    # ─── Word ─────────────────────────────────────────────────────────────────

    def _process_word(self, path: str) -> List[Dict]:
        doc  = docx.Document(path)
        data = []
        for table in doc.tables:
            headers = [c.text.strip() for c in table.rows[0].cells]
            for row in table.rows[1:]:
                data.append(dict(zip(headers, [c.text.strip() for c in row.cells])))
        if not data:
            text = "\n".join(p.text for p in doc.paragraphs)
            if text.strip():
                data.append({"Raw_Word_Content": text})
        return data

    # ─── PDF ──────────────────────────────────────────────────────────────────

    def _process_pdf(self, path: str) -> List[Dict]:
        """
        3-stage PDF extraction:
          1. pdfplumber   → text-layer tables and paragraphs
          2. PyMuPDF      → extracts embedded images from each page
          3. For each image  → rule-based classifier decides OCR vs Vision
        No vision API is used for classification — only for confirmed charts.
        """
        data = []

        # ── Stage 1: Text layer (works for digital / native PDFs) ─────────────
        with pdfplumber.open(path) as pdf:
            for i, page in enumerate(pdf.pages):
                tables = page.extract_tables()
                if tables:
                    for table in tables:
                        if not table or len(table) < 2:
                            continue
                        headers = [str(h or '').strip() for h in table[0]]
                        for row in table[1:]:
                            data.append(dict(zip(headers, [str(c or '').strip() for c in row])))
                else:
                    text = page.extract_text()
                    if text and text.strip():
                        data.append({"Raw_PDF_Text": text.strip(), "Page": i + 1})

        # ── Stage 2 & 3: Embedded image extraction with rule-based routing ────
        try:
            doc = fitz.open(path)
            for page_idx in range(len(doc)):
                page      = doc[page_idx]
                img_list  = page.get_images(full=True)

                for img_idx, img in enumerate(img_list):
                    xref         = img[0]
                    base_image   = doc.extract_image(xref)
                    image_bytes  = base_image["image"]
                    ext          = base_image["ext"]

                    temp_path = os.path.join(
                        self.temp_img_dir,
                        f"pdf_p{page_idx}_i{img_idx}.{ext}"
                    )
                    with open(temp_path, "wb") as f:
                        f.write(image_bytes)

                    # Route using rules — no vision model for classification
                    extracted = self._route_image(temp_path, source=f"PDF page {page_idx + 1}")
                    data.extend(extracted)

                    if os.path.exists(temp_path):
                        os.remove(temp_path)

            doc.close()
        except Exception as e:
            logger.error(f" [PDF Image] Extraction error: {e}")

        return data

    # ─── Standalone Image ─────────────────────────────────────────────────────

    def _process_image(self, path: str) -> List[Dict]:
        """
        Entry point for PNG/JPG/JPEG attachments.
        Uses rule-based classifier — no vision API for the routing decision.
        """
        return self._route_image(path, source="image attachment")

    # ─── Core Routing Logic ───────────────────────────────────────────────────

    def _route_image(self, path: str, source: str = "") -> List[Dict]:
        """
        Rule-Based Router — Gemini Vision is NEVER called for classification.

        Decision tree (pure OpenCV rules via ImageAnalyzer):
          ┌─ CHART_GRAPH  ──────────────────────────► Gemini Vision
          │
          └─ TEXT_DOCUMENT (scanned invoice/table)
               ├─ PaddleOCR available ──────────────► PaddleOCR (local, free)
               │     └─ Output unintelligible? ──────► Gemini Vision (fallback only)
               └─ PaddleOCR unavailable ────────────► Gemini Vision (fallback)
        """
        # ── Step 1: Rule-based classification (zero API calls) ─────────────
        category = ImageAnalyzer.classify_locally(path)
        logger.info(f" [Router] {source} classified as: {category}")

        # ── Step 2a: Charts & Graphs → Gemini Vision ───────────────────────
        if category == "CHART_GRAPH":
            logger.info(f" [Router] CHART_GRAPH confirmed by rules → Gemini Vision")
            return self.vision_engine.process_image_cognitively(path)

        # ── Step 2b: Scanned text / invoice → PaddleOCR (local) ────────────
        logger.info(f" [Router] TEXT_DOCUMENT confirmed by rules → PaddleOCR")

        if not self.ocr_engine:
            logger.warning(" [Router] PaddleOCR unavailable → Gemini Vision fallback")
            return self.vision_engine.process_image_cognitively(path)

        # Enhance image quality before OCR
        cleaned_path = ImageAnalyzer.preprocess_for_ocr(path)
        try:
            result = self.ocr_engine.ocr(cleaned_path)
        except Exception as e:
            logger.error(f" [OCR] PaddleOCR failed: {e} → Gemini Vision fallback")
            return self.vision_engine.process_image_cognitively(path)
        finally:
            if cleaned_path != path and os.path.exists(cleaned_path):
                os.remove(cleaned_path)

        # Assemble text from OCR lines
        lines = []
        if result and result[0]:
            for line in result[0]:
                text = line[1][0].strip()
                if text:
                    lines.append(text)
        full_text = "\n".join(lines)

        # ── Step 3: Quality check — escalate only if OCR output is garbage ──
        is_garbage = self._is_ocr_garbage(full_text)
        if is_garbage:
            logger.warning(
                f" [Router] OCR output unintelligible ({len(full_text)} chars) "
                f"→ Gemini Vision fallback (last resort)"
            )
            return self.vision_engine.process_image_cognitively(path)

        logger.info(f" [Router] PaddleOCR succeeded — {len(lines)} lines extracted.")
        return [{"Raw_OCR_Text": full_text, "Data_Type": "OCR_SCANNED"}]

    # ─── OCR Quality Check ────────────────────────────────────────────────────

    @staticmethod
    def _is_ocr_garbage(text: str) -> bool:
        """
        Pure rule-based quality check — no API calls.
        Returns True (garbage) if the OCR output is clearly unusable.
        Rules:
          - Less than 15 meaningful characters
          - More newlines than characters / 3 (extremely fragmented)
          - All individual words are < 2 chars (symbol noise)
        """
        stripped = text.strip()
        if len(stripped) < 15:
            return True
        words = [w for w in stripped.split() if w]
        if not words:
            return True
        if all(len(w) < 2 for w in words):
            return True
        newline_ratio = stripped.count("\n") / max(len(stripped), 1)
        if newline_ratio > 0.4:
            return True
        return False
