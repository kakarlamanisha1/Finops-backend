import os
from app.core.doc_processor import DocProcessor
from app.core.pipeline import FinancialPipeline
import pandas as pd
import json

# Ensure we have our test file
TEST_FILE = "data/attachments/chart_sample.png"

def run_multimodal_test():
    print(f"\n[#] Starting Multimodal AI Extraction Test...")
    print(f"Target: {TEST_FILE}")
    
    if not os.path.exists(TEST_FILE):
        print(f" [!] Error: Test file {TEST_FILE} not found. Ensure the copy command worked.")
        return

    # 1. Initialize Engines
    processor = DocProcessor()
    pipeline = FinancialPipeline()

    # 2. Run Dynamic Extraction
    # This will trigger: Image -> Classify (Gemini) -> Route (Gemini Vision if Chart) -> Extract
    print("\n[Step 1] Classifying and Extracting from Image...")
    raw_data = processor.process(TEST_FILE)
    
    if not raw_data:
        print(" [!] Extraction returned no data. Check GEMINI_API_KEY in .env")
        return

    print(f" [+] Data Extracted via: {raw_data[0].get('_extraction_method', 'OCR')}")
    print("\nRAW EXTRACTION PREVIEW:")
    print(json.dumps(raw_data[:2], indent=2))

    # 3. Apply Adaptive ETL
    print("\n[Step 2] Applying Adaptive ETL to normalize Chart Data...")
    df = pd.DataFrame(raw_data)
    cleaned_df = pipeline.refine_data(df)

    print("\n[FINAL STANDARDIZED DASHBOARD OUTPUT]:")
    print(cleaned_df.head())

if __name__ == "__main__":
    # Check for GEMINI_API_KEY first
    if not os.getenv("GEMINI_API_KEY"):
        print("\n [!] WARNING: GEMINI_API_KEY is not set. Extraction will fallback to PaddleOCR only.")
    
    run_multimodal_test()
