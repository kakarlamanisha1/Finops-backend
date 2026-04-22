import os
import requests
import logging
import base64
from azure.identity import ClientSecretCredential
from dotenv import load_dotenv
from app.core.doc_processor import DocProcessor
from app.core.pipeline import FinancialPipeline
from app.database.db_manager import DatabaseManager
import pandas as pd

# Load environment variables
load_dotenv()

# Logger setup
logger = logging.getLogger("GraphMonitor")
logger.setLevel(logging.INFO)

# Constants
GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
DELTA_FILE = "delta_link.txt"
ATTACHMENT_DIR = os.path.join("data", "attachments")


class GraphEmailMonitor:
    def __init__(self):
        # Always initialize the AI Brain components first
        self.processor = DocProcessor()
        self.pipeline = FinancialPipeline()
        self.db = DatabaseManager()
        os.makedirs(ATTACHMENT_DIR, exist_ok=True)

        self.client_id = os.getenv("CLIENT_ID")
        self.client_secret = os.getenv("CLIENT_SECRET")
        self.tenant_id = os.getenv("TENANT_ID")
        self.user_email = os.getenv("USER_EMAIL")

        if not all([self.client_id, self.client_secret, self.tenant_id, self.user_email]):
            logger.error("Missing required Microsoft Graph environment variables in .env")
            # We don't initialize credentials if they are missing
            self.credential = None
            return

        self.credential = ClientSecretCredential(
            tenant_id=self.tenant_id,
            client_id=self.client_id,
            client_secret=self.client_secret
        )

    # =========================
    # AUTHENTICATION
    # =========================
    def authenticate(self):
        try:
            logger.info(" [Graph] Authenticating with Microsoft Identity...")
            token = self.credential.get_token("https://graph.microsoft.com/.default")
            return token.token
        except Exception as e:
            logger.error(f" [!] Auth failed: {str(e)}")
            raise

    # =========================
    # DELTA TOKEN STORAGE
    # =========================
    def _load_delta_link(self):
        if os.path.exists(DELTA_FILE):
            with open(DELTA_FILE, "r") as f:
                return f.read().strip()
        return None

    def _save_delta_link(self, link):
        with open(DELTA_FILE, "w") as f:
            f.write(link)

    # =========================
    # FETCH EMAILS (DELTA QUERY)
    # =========================
    def get_delta_messages(self):
        try:
            token = self.authenticate()
            headers = {"Authorization": f"Bearer {token}"}
            delta_link = self._load_delta_link()

            if delta_link:
                url = delta_link
                logger.info(" [Graph] Syncing incrementally (Delta)...")
            else:
                url = f"{GRAPH_BASE_URL}/users/{self.user_email}/mailFolders/inbox/messages/delta"
                logger.info(" [Graph] Starting initial mailbox sync...")

            messages = []
            while url:
                response = requests.get(url, headers=headers)
                if response.status_code != 200:
                    logger.error(f" [!] Graph API error: {response.text}")
                    break

                data = response.json()
                batch = data.get("value", [])
                messages.extend(batch)
                url = data.get("@odata.nextLink")

                if "@odata.deltaLink" in data:
                    self._save_delta_link(data["@odata.deltaLink"])

            return messages
        except Exception as e:
            logger.error(f" [!] Sync Error: {str(e)}")
            return []

    # =========================
    # PROCESS INBOX
    # =========================
    def poll_and_process(self):
        """Main entry point for background polling."""
        logger.info(" [Graph] Polling Microsoft 365 for new financial documents...")
        messages = self.get_delta_messages()
        
        logger.info(f" [Graph] Delta sync returned {len(messages)} total message(s).")
        
        if not messages:
            return
            
        # Filter for messages with attachments and log skipped ones
        work_list = []
        for m in messages:
            subject = m.get("subject", "No Subject")
            sender = m.get("from", {}).get("emailAddress", {}).get("address", "Unknown Sender")
            
            if not m.get("hasAttachments", False):
                logger.info(f"   [Skip] '{subject}' from {sender} (No attachments)")
            else:
                work_list.append(m)

        if work_list:
            logger.info(f" [Graph] Found {len(work_list)} email(s) with attachments. Analyzing keywords...")
            self.download_attachments(work_list)

    # =========================
    # DOWNLOAD ATTACHMENTS
    # =========================
    def download_attachments(self, messages):
        token = self.authenticate()
        headers = {"Authorization": f"Bearer {token}"}

        for msg in messages:
            message_id = msg.get("id")
            raw_subject = msg.get("subject") or "no_subject"
            subject = raw_subject.replace(" ", "_").lower()
            sender = msg.get("from", {}).get("emailAddress", {}).get("address", "Unknown Sender")
            
            # CONDITION-BASED FILTERING (Expanded for Finance)
            keywords = [
                "report", "invoice", "revenue", "profit", "bu", "zamil", "finops",
                "budget", "forecast", "expense", "receipt", "ledger", "statement",
                "balance", "cash flow", "ebitda", "target", "projection", "actuals",
                "variance", "p&l", "payable", "receivable", "payroll", "tax", "finance"
            ]
            if not any(kw in subject for kw in keywords):
                logger.info(f"   [Skip] '{raw_subject}' from {sender} (Subject failed finance keyword filter)")
                continue

            logger.info(f"   [MATCH] Processing attachments from '{raw_subject}' (Sender: {sender})")

            attachments_url = f"{GRAPH_BASE_URL}/users/{self.user_email}/messages/{message_id}/attachments"
            response = requests.get(attachments_url, headers=headers)
            if response.status_code != 200: continue

            attachments = response.json().get("value", [])
            for att in attachments:
                if att.get("@odata.type") == "#microsoft.graph.fileAttachment":
                    file_name = att.get("name")
                    content_bytes = att.get("contentBytes")

                    if not content_bytes: continue

                    # Save to central data store
                    safe_filename = f"{message_id[:8]}_{file_name}"
                    file_path = os.path.join(ATTACHMENT_DIR, safe_filename)

                    with open(file_path, "wb") as f:
                        f.write(base64.b64decode(content_bytes))

                    logger.info(f"     [+] Saved attachment: {file_name}")

                    # 🔥 TRIGGER INTELLIGENCE PIPELINE
                    self._trigger_pipeline(file_path)

    # =========================
    # INTELLIGENCE PIPELINE TRIGGER
    # =========================
    def _trigger_pipeline(self, file_path):
        """Cognitive Pipeline: Extraction -> Refinement -> Analysis"""
        try:
            logger.info(f"     [+] Triggering Intelligence Pipeline for {os.path.basename(file_path)}")
            
            # Step 1: Multimodal Extraction
            extracted_data = self.processor.process(file_path)
            if not extracted_data:
                logger.warning(f"     [!] Extraction failed for {file_path}")
                return

            # Step 2: Determine BU (Business Unit)
            bu_name = self._guess_bu_from_filename(file_path)
            
            # Step 3: Upsert into DB
            self.db.upsert_raw(bu_name, extracted_data)
            
            # Step 4: Run Intelligence engine (XGBoost + Forensics)
            self.pipeline.analyse_business(bu_name)
            logger.info(f"     [+] BI Analysis Complete for BU: '{bu_name}'")
            
        except Exception as e:
            logger.error(f"     [!] Pipeline Trigger Error: {str(e)}")

    def _guess_bu_from_filename(self, filename):
        """Simple heuristic to guess BU from filename or context."""
        fn = filename.lower()
        if "bu-1" in fn or "retail" in fn: return "BU-1"
        if "bu-2" in fn or "energy" in fn: return "BU-2"
        if "bu-3" in fn or "tech" in fn:   return "BU-3"
        return "Zamil_General"

# Scheduler helper (mimicking the old interface for main.py)
from apscheduler.schedulers.background import BackgroundScheduler
scheduler = BackgroundScheduler()
monitor = GraphEmailMonitor()

def start_graph_monitor():
    """Initializes the Microsoft Graph polling service."""
    logger.info(" [Monitor] Starting Microsoft Graph Ingestion Worker (Interval: 5m)")
    # We use a wrapper since scheduler doesn't like class methods directly easily in some setups
    scheduler.add_job(monitor.poll_and_process, 'interval', minutes=1)
    scheduler.start()