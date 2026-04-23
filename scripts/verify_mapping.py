import pandas as pd
from app.core.pipeline import FinancialPipeline

pipeline = FinancialPipeline()

dirty_data = pd.DataFrame([
    {'Date': '01-15-2026', 'BU': 'Retail Branch A', 'BU ID': 'BR-01', 'total sales': 50000.0, 'mktg': 5000.0, 'admin': 2000.0, 'materials': 15000.0},
    {'Date': '01-16-2026', 'BU': 'Retail Branch B', 'BU ID': 'BR-02', 'Gross Income': 60000.0, 'Expenses': 8000.0, 'Cost of Goods': 18000.0}
])

print('\n--- 1. RAW DATA (As received from CSV/PDF) ---')
print(dirty_data.to_string())

print('\n\n--- 2. COLUMN MAPPING (Identifying strict Golden Schema) ---')
col_map = pipeline._map_columns(dirty_data.columns)
for raw, clean in col_map.items():
    print(f'   {raw:<15} mapped to   {clean:<15}')

print('\n\n--- 3. REFINED DATA (Ready for Database Operations) ---')
clean_df = pipeline.refine_data(dirty_data.copy())
print(clean_df[['Date', 'BU_ID', 'BU_Name', 'Net_Revenue', 'OpEx', 'COGS']].to_string())

# Proof of mathematical operations
print('\n\n--- 4. PROOF OF MATHEMATICAL OPERATIONS ---')
net_rev = clean_df["Net_Revenue"].sum()
opex = clean_df["OpEx"].sum()
cogs = clean_df["COGS"].sum()

print(f'Total Consolidated Net_Revenue: $ {net_rev:,.2f}')
print(f'Total Consolidated OpEx:        $ {opex:,.2f}')
print(f'Total Consolidated COGS:        $ {cogs:,.2f}')
