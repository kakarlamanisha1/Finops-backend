import os
import google.generativeai as genai
import logging
from PIL import Image
from dotenv import load_dotenv

load_dotenv()

# Standardized logging
logger = logging.getLogger("VisionEngine")

class VisionEngine:
    """
    Cognitive Vision Engine: Uses Gemini Flash to analyze financial 
    charts and graphs that standard OCR cannot handle.
    """
    
    def __init__(self):
        self.api_key = os.getenv("GEMINI_API_KEY")
        if not self.api_key:
            logger.warning(" [!] GEMINI_API_KEY not found in .env. Vision extraction will be disabled.")
            self.model = None
        else:
            genai.configure(api_key=self.api_key)
            self.model = None
            
            # Use Absolute Model Names to bypass SDK version mapping issues
            # We try a broad spectrum of Flash models to find one your key has quota for.
            model_candidates = [
                "models/gemini-1.5-flash", 
                "models/gemini-1.5-flash-latest",
                "models/gemini-1.5-flash-8b",
                "models/gemini-2.0-flash-exp",
                "models/gemini-2.5-flash-image" # Keeping this last as it showed 'Limit 0'
            ]
            
            for m_name in model_candidates:
                try:
                    logger.info(f" [Vision AI] Testing Absolute Path: {m_name}")
                    test_model = genai.GenerativeModel(m_name)
                    # Use a very simple count_tokens or generate_content to verify quota
                    test_model.generate_content("ping") 
                    self.model = test_model
                    logger.info(f" [Vision AI] Connected to: {m_name}")
                    break
                except Exception as e:
                    logger.debug(f" [!] {m_name} failed: {str(e)}")
                    continue
            
            if not self.model:
                logger.error(" [!] All Gemini models (1.5/2.5) are currently quota-restricted for this key.")

    def process_image_cognitively(self, image_path: str) -> list:
        """
        Universal Vision Cognitive Processor: 
        Uses Gemini Flash to extract financial data from ANY image 
        (Invoices, Tables, Charts, Graphs, Screenshots).
        """
        if not self.model:
            logger.warning(" [!] No Vision Model initialized. Skipping image extraction.")
            return []

        try:
            img = Image.open(image_path)
            
            # Universal High-Precision Financial Prompt
            prompt = """
            You are a Strategic Financial Extraction Specialist. 
            Analyze the provided image (which could be an Invoice, a Table, a Chart, or a Revenue Graph).
            
            GOAL: Extract all financial performance metrics into a clean JSON array of objects.
            
            Rules for Extraction:
            1. If it's a TABLE/INVOICE: Extract all rows and columns into key-value pairs.
            2. If it's a CHART/GRAPH: Estimate the data points (X-axis labels, Y-axis values) with high precision.
            3. Normalize all dates to YYYY-MM-DD format.
            4. Normalize all currencies to absolute float numbers (e.g. "SAR 5,400.00" -> 5400.0).
            5. Map fields to: Date, BU_Name, Net_Revenue, OpEx, COGS, Target_Revenue, Receivables, Payables, Inventory.
            6. Map 'Total Profit' or 'EBITDA' if found.
            7. If multiple months or BUs are visible, create one object per row/record.
            
            Return ONLY a valid JSON array. No text, no markdown, no triple backticks.
            """
            
            logger.info(f" [Vision AI] Cognitively processing {os.path.basename(image_path)}")
            response = self.model.generate_content([prompt, img])
            
            raw_text = response.text.strip()
            # Clean up markdown code blocks if the model ignored instructions
            if "```json" in raw_text:
                raw_text = raw_text.split("```json")[-1].split("```")[0].strip()
            elif "```" in raw_text:
                raw_text = raw_text.split("```")[-1].split("```")[0].strip()
            
            import json
            data = json.loads(raw_text)
            
            # Standardize records
            if isinstance(data, dict): data = [data] # Wrap if single object
            
            for record in data:
                record["_extraction_method"] = "GEMINI_COGNITIVE_VISION"
            
            return data
            
        except Exception as e:
            logger.error(f" [!] Cognitive Vision Error: {str(e)}")
            return []

    def classify_image(self, image_path: str) -> str:
        """
        Decision Logic: Decides whether to use local OCR or Gemini Vision.
        Now using an analytical prompt to avoid misclassification.
        """
        if not self.model:
            return "TEXT_DOCUMENT"

        try:
            img = Image.open(image_path)
            prompt = (
                "ACT AS A DOCUMENT ARCHITECT. Analyze the structure of this image carefully. "
                "IF the image contains ANY of these features: "
                "- Coordinate axes (X and Y lines) "
                "- Data bars, trend lines, or plotting points "
                "- Infographic style data visualization "
                "- A mix of charts and small descriptive tables "
                "THEN output exactly: CHART_GRAPH "
                "\n"
                "IF the image is primarily: "
                "- A standard black and white invoice "
                "- A raw spreadsheet-style table with no graphics "
                "- A paragraph of text/prose "
                "THEN output exactly: TEXT_DOCUMENT "
                "\n"
                "Final answer must be ONLY one of the two strings: 'CHART_GRAPH' or 'TEXT_DOCUMENT'."
            )
            response = self.model.generate_content([prompt, img])
            result = response.text.strip().upper()
            
            if "CHART" in result:
                return "CHART_GRAPH"
            return "TEXT_DOCUMENT"
        except Exception as e:
            logger.error(f" [!] Classification Error: {str(e)}")
            return "TEXT_DOCUMENT"
