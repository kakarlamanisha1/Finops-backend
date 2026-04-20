import os
import logging
from app.core.graph_monitor import GraphEmailMonitor
from dotenv import load_dotenv

# Setup logging to see the Graph API handshakes
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("LiveTest")

def test_microsoft_connection():
    load_dotenv()
    
    print("\n" + "="*50)
    print(" STARTING MICROSOFT GRAPH LIVE CONNECTION TEST")
    print("="*50)
    
    try:
        monitor = GraphEmailMonitor()
        
        print("\n[Step 1] Authenticating with Microsoft Identity...")
        token = monitor.authenticate()
        if token:
            print(" [SUCCESS] AUTHENTICATION SUCCESSFUL! Your ClientID/Secret/Tenant are correct.")
        
        print("\n[Step 2] Testing Mailbox Access...")
        messages = monitor.get_delta_messages()
        
        if messages:
            print(f" [SUCCESS] ACCESS SUCCESSFUL! Found {len(messages)} messages in your inbox.")
            print("\n--- Recent Activity ---")
            # Show the top 3 recent messages
            for msg in messages[:3]:
                subject = msg.get("subject", "No Subject")
                sender = msg.get("from", {}).get("emailAddress", {}).get("address", "Unknown")
                has_att = "YES" if msg.get("hasAttachments") else "NO"
                print(f" [-] '{subject}' from {sender} [Has Attachment: {has_att}]")
        else:
            print(" [+] No messages found yet. Try sending a test email to this account!")

        print("\n" + "="*50)
        print(" 🎉 TEST COMPLETE: YOUR ENTERPRISE CONNECTION IS READY!")
        print("="*50)

    except Exception as e:
        print(f"\n [!] CONNECTION FAILED: {str(e)}")
        print("\n --- Troubleshooting Tips ---")
        print(" 1. Check CLIENT_ID and CLIENT_SECRET in your .env")
        print(" 2. Ensure the App Registration in Entra ID has 'Mail.Read' permissions.")
        print(" 3. Verify TENANT_ID is correct.")

if __name__ == "__main__":
    test_microsoft_connection()
