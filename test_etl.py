from app.core.pipeline import FinancialPipeline
from app.core.doc_processor import DocProcessor
import pandas as pd

pipeline = FinancialPipeline()
processor = DocProcessor()

def test_file(file_path):
    print(f"\n--- Testing File: {file_path} ---")
    
    # 1. Simulate the extraction
    raw_data = processor.process(file_path)
    if not raw_data:
        return
        
    df = pd.DataFrame(raw_data)
    print("BEFORE CLEANING (Raw Schema):")
    print(df.head())
    
    # 2. Simulate the Adaptive ETL
    cleaned_df = pipeline.refine_data(df)
    
    print("\nAFTER ADAPTIVE ETL (Standardized Schema):")
    cols_to_show = [c for c in ['Date', 'BU_ID', 'BU_Name', 'Net_Revenue', 'OpEx', 'Travel_Exp'] if c in cleaned_df.columns]
    print(cleaned_df[cols_to_show].head())

if __name__ == "__main__":
    test_file("data/attachments/vendor_invoice.csv")
    test_file("data/attachments/sales_report.csv")
