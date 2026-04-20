import os
import pandas as pd
from app.core.doc_processor import DocProcessor
from app.core.pipeline import FinancialPipeline

def run_multiformat_demo():
    print("\n[#] Starting Multi-Format Ingestion Demo...")
    
    processor = DocProcessor()
    pipeline = FinancialPipeline()

    # 1. Simulate Different Attachments
    test_files = [
        "data/attachments/sales_report.csv",
        "data/attachments/chart_sample.png"
    ]

    all_extracted_records = []

    for file_path in test_files:
        if not os.path.exists(file_path):
            print(f" [!] Skipping missing file: {file_path}")
            continue
        
        print(f"\n[Step] Processing Format: {os.path.basename(file_path).split('.')[-1].upper()}")
        raw_data = processor.process(file_path)
        
        if raw_data:
            # Add a tag so we know the source
            for r in raw_data:
                r["_original_source"] = os.path.basename(file_path)
            all_extracted_records.extend(raw_data)

    # 2. Trigger the "Refinement" (ETL)
    print("\n[Step] Running Adaptive ETL (Cleaning & Normalizing)...")
    master_df = pd.DataFrame(all_extracted_records)
    cleaned_df = pipeline.refine_data(master_df)

    # 3. Display the "Forecasting-Ready" Data
    print("\n[FINAL FORCASTING-READY DATASET]:")
    cols_of_interest = ["Date", "BU_Name", "Net_Revenue", "COGS", "OpEx", "_original_source"]
    print(cleaned_df[cols_of_interest].head(10))

    print("\n[#] Demo Complete. All formats have been merged into one clean financial sheet.")

if __name__ == "__main__":
    run_multiformat_demo()
