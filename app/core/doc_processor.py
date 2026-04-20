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
# Mute Paddle, Google, and Python warnings
os.environ['GLOG_minloglevel'] = '3'
os.environ['PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK'] = 'True'
os.environ['GRPC_VERBOSITY'] = 'ERROR'
warnings.filterwarnings("ignore")

logging.getLogger("ppocr").setLevel(logging.ERROR)
logging.getLogger("paddlex").setLevel(logging.ERROR)
logging.getLogger("paddle").setLevel(logging.ERROR)

from app.core.vision_engine import VisionEngine
from app.core.image_analyzer import ImageAnalyzer

# Standardized logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("DocProcessor")

class DocProcessor:
    """
    Cognitive Extraction Engine: Extracts tabular and key-value data 
    from multiple file formats (PDF, Excel, Word, CSV, Images).
    Now upgraded with Vision AI for Charts and Graphs.
    """
    _instance = None

    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(DocProcessor, cls).__new__(cls)
            cls._instance._initialized = False
        return cls._instance
    
    def __init__(self):
        if self._initialized: return
        self.supported_extensions = {
            '.xlsx': self._process_excel,
            '.xls': self._process_excel,
            '.csv': self._process_csv,
            '.pdf': self._process_pdf,
            '.docx': self._process_word,
            '.png': self._process_image,
            '.jpg': self._process_image,
            '.jpeg': self._process_image
        }
        # Initialize PaddleOCR (Local extraction for standard text/invoices)
        try:
            # Fixing the 'double attribute' PIR error on CPUS by disabling MKLDNN
            # use_angle_cls=True helps with rotated images, lang='en' parses English text
            self.ocr_engine = PaddleOCR(use_angle_cls=True, lang='en', enable_mkldnn=False)
        except Exception as e:
            self.ocr_engine = None
            logger.warning(f" [!] PaddleOCR initialization failed: {str(e)}. Using Vision AI as primary.")

        # Initialize Vision Engine (Gemini 2.5 Series)
        self.vision_engine = VisionEngine()
        self.temp_img_dir = "data/temp_images"
        os.makedirs(self.temp_img_dir, exist_ok=True)

    def process(self, file_path: str) -> List[Dict]:
        """Entry point for processing any financial document."""
        if not os.path.exists(file_path):
            logger.error(f"File not found: {file_path}")
            return []

        ext = os.path.splitext(file_path)[1].lower()
        processor_func = self.supported_extensions.get(ext)

        if not processor_func:
            logger.warning(f"Unsupported file format: {ext} for {file_path}")
            return []

        try:
            logger.info(f" [+] Processing {ext} file: {os.path.basename(file_path)}")
            data = processor_func(file_path)
            # Add metadata about source
            for record in data:
                record['_source_file'] = os.path.basename(file_path)
                record['_source_type'] = ext.replace('.', '').upper()
            return data
        except Exception as e:
            logger.error(f" [!] Error processing {file_path}: {str(e)}")
            return []

    def _process_excel(self, path: str) -> List[Dict]:
        """Handles Excel sheets (XLSX, XLS)."""
        df = pd.read_excel(path)
        return df.to_dict(orient='records')

    def _process_csv(self, path: str) -> List[Dict]:
        """Handles standard CSV files."""
        # Try different encodings for robustness
        try:
            df = pd.read_csv(path)
        except UnicodeDecodeError:
            df = pd.read_csv(path, encoding='latin1')
        return df.to_dict(orient='records')

    def _process_pdf(self, path: str) -> List[Dict]:
        """
        Handles PDF extraction.
        1. Table Extraction (pdfplumber)
        2. Text Parsing (pdfplumber)
        3. Image/Chart Extraction (PyMuPDF + Vision AI)
        """
        data = []
        # --- 1. Tables & Text ---
        with pdfplumber.open(path) as pdf:
            for i, page in enumerate(pdf.pages):
                tables = page.extract_tables()
                if tables:
                    for table in tables:
                        if not table or len(table) < 2: continue
                        headers = [str(h or '').strip() for h in table[0]]
                        for row in table[1:]:
                            clean_row = [str(cell or '').strip() for cell in row]
                            data.append(dict(zip(headers, clean_row)))
                else:
                    text = page.extract_text()
                    if text:
                        data.append({"Raw_PDF_Content": text, "Page": i+1})

        # --- 2. Chart/Graph Detection (Vision AI) ---
        try:
            doc = fitz.open(path)
            for page_index in range(len(doc)):
                page = doc[page_index]
                image_list = page.get_images(full=True)
                
                for img_index, img in enumerate(image_list):
                    xref = img[0]
                    base_image = doc.extract_image(xref)
                    image_bytes = base_image["image"]
                    ext = base_image["ext"]
                    
                    # Store temp image for vision processing
                    temp_path = os.path.join(self.temp_img_dir, f"temp_pdf_{page_index}_{img_index}.{ext}")
                    with open(temp_path, "wb") as f:
                        f.write(image_bytes)
                    
                    # Process image cognitively using Gemini Vision
                    logger.info(f" [Vision AI] Extracting data from image on PDF page {page_index+1}...")
                    chart_data = self.vision_engine.process_image_cognitively(temp_path)
                    data.extend(chart_data)
                    
                    # Cleanup
                    if os.path.exists(temp_path): os.remove(temp_path)
            doc.close()
        except Exception as e:
            logger.error(f"PDF Image Extraction Error: {str(e)}")

        return data

    def _process_word(self, path: str) -> List[Dict]:
        """Handles DOCX files with tabular data."""
        doc = docx.Document(path)
        data = []
        for table in doc.tables:
            header_row = table.rows[0]
            headers = [cell.text.strip() for cell in header_row.cells]
            for row in table.rows[1:]:
                row_data = [cell.text.strip() for cell in row.cells]
                data.append(dict(zip(headers, row_data)))
        
        if not data:
            full_text = "\n".join([para.text for para in doc.paragraphs])
            if full_text.strip():
                data.append({"Raw_Word_Content": full_text})
        return data

    def _process_image(self, path: str) -> List[Dict]:
        """
        Dynamic Routing (Local First):
        - Uses OpenCV to detect if it's a Chart or Text internally (Free).
        - If Text: Cleans the image and uses local PaddleOCR.
        - If Chart/Noise: Uses Gemini 2.5 Vision (Premium).
        """
        try:
            # Step 1: Local Analysis (Saves Quota)
            category = ImageAnalyzer.classify_locally(path)
            
            if category == "CHART_GRAPH":
                logger.info(f" [+] Local Route: CHART_GRAPH -> Gemini 2.5 Vision")
                return self.vision_engine.process_image_cognitively(path)
            else:
                logger.info(f" [+] Local Route: TEXT_DOCUMENT -> PaddleOCR")
                if not self.ocr_engine:
                    return self.vision_engine.process_image_cognitively(path)
                
                # Step 2: Adaptive Pre-processing (Improves Accuracy)
                cleaned_path = ImageAnalyzer.preprocess_for_ocr(path)
                
                result = self.ocr_engine.ocr(cleaned_path)
                text_lines = []
                if result and result[0]:
                    for line in result[0]:
                        text = line[1][0]
                        text_lines.append(text)
                full_text = "\n".join(text_lines)
                
                # Cleanup temp cleaned image
                if cleaned_path != path and os.path.exists(cleaned_path):
                    os.remove(cleaned_path)

                # Step 3: Noise Trap (Still re-routes to Gemini if OCR fails local cleanup)
                is_noisy = (
                    len(full_text.strip()) < 15 or 
                    full_text.count("\n") > len(full_text) / 2 or
                    all(len(word) < 3 for word in full_text.split() if word)
                )
                
                if is_noisy and len(full_text.strip()) > 0:
                    logger.warning(" [!] OCR logic detected garbage. Escalating to Cognitive Vision.")
                    return self.vision_engine.process_image_cognitively(path)

                return [{"Raw_OCR_Text": full_text.strip(), "Data_Type": "OCR_IMAGE"}]
        except Exception as e:
            logger.error(f"Image Processing Error: {str(e)}")
            return []
