from app.core.intelligence_engine import IntelligenceEngine
import sys
import os

# Add current dir to path
sys.path.append(os.getcwd())

print("Starting Global Intelligence Job for 'All BU'...")
eng = IntelligenceEngine('All BU')
count = eng.process_insights()
print(f"Global Job Complete. Processed {count} records.")
