import os
from app.core.graph_monitor import GraphEmailMonitor

def simulate_workflow():
    print("\n" + "="*60)
    print(" ZAMIL FINOPS: END-TO-END WORKFLOW SIMULATION")
    print("="*60)
    
    # 1. Setup the Brain
    monitor = GraphEmailMonitor()
    
    # 2. Pick a Test File (The 'Mock' Email Attachment)
    test_file = "data/attachments/sales_report.csv"
    
    if not os.path.exists(test_file):
        print(f" [!] Error: Need a test file at {test_file}. Run test_multiformat.py first.")
        return

    print(f"\n[STEP 1] Email Attachment Detected: {os.path.basename(test_file)}")
    print(" [Action] Triggering Cognitive Pipeline...")
    
    # 3. Trigger the Hand-off
    monitor._trigger_pipeline(test_file)
    
    print("\n" + "="*60)
    print(" WORKFLOW COMPLETE: Data is now in your Intelligence DB.")
    print("="*60)
    print("\n[TIP] Now start your server with 'uvicorn app.main:app --reload'")
    print("[TIP] to let the Microsoft Graph API do this for REAL emails!")

if __name__ == "__main__":
    simulate_workflow()
