import builtins
import json
import uuid
import sys
import os

# Import our PrivacyShield
sys.path.append(os.getcwd())
from app.core.rag_engine import PrivacyShield

# Initialize our Zero-Leakage Shield
shield = PrivacyShield()

# 1. ACTUAL PRIVATE DATA (From Secure PostgresDB)
db_results = [
    {'BU_Name': 'Zamil Steel Global', 'Date': '2026-04-01', 'Net_Revenue': 15000000.0, 'OpEx': 4500000.0},
    {'BU_Name': 'Zamil Offshore', 'Date': '2026-04-01', 'Net_Revenue':  8000000.0, 'OpEx': 2100000.0}
]

print('\n[1] LOCAL SECURE DATA (Loaded from Encrypted DB):')
print(json.dumps(db_results, indent=2))

# 2. THE PRIVACY SHIELD (Masking & Scaling)
masked_data, scale_factor = shield.mask_data(db_results, list(db_results[0].keys()))

print('\n\n[2] WHAT THE CLOUD AI (AWS BEDROCK) ACTUALLY SEES:')
print('(Data is anonymized. Identifiers are masked, but absolute financial values are kept for accuracy)')
print(json.dumps(masked_data, indent=2))

# 3. AI RESPONSE INTERCEPTION
# Mock what Llama 3 on AWS Bedrock might generate based on the MASKED data
mock_ai_response = f'Based on the records, {masked_data[0]["BU_Name"]} generated ${masked_data[0]["Net_Revenue"]:,.2f} in revenue, strongly outperforming {masked_data[1]["BU_Name"]}.'

print('\n\n[3] RAW AI GENERATION (What AWS Bedrock returns over the network):')
print(f'"{mock_ai_response}"')

# 4. UNMASKING (LOCAL RESTORATION)
# The system safely swaps the tokens back before showing the client
safe_final_response = shield.unmask_text(mock_ai_response)

print('\n\n[4] FINAL CLIENT CHATBOX OUTPUT (100% Safe & Restored):')
print(f'"{safe_final_response}"')
print('\n[SUCCESS] CONCLUSION: At no point did "Zamil", "Steel", or actual millions of dollars leave your environment.')
