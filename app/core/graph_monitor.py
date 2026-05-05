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
from datetime import datetime, timezone

# ─── Global Sync Status (read by /sync-status API endpoint) ──────────────────
sync_status = {
    "status":       "Idle",          # "Idle" | "Checking" | "Processing" | "Synced" | "Error"
    "last_checked": None,            # ISO timestamp
    "last_synced":  None,            # ISO timestamp of last successful ingest
    "last_file":    None,            # filename of last processed attachment
    "bus_updated":  [],              # list of BUs updated in last run
    "error":        None,            # last error message if any
    "skipped":      None,            # last skipped email subject
    "emails_processed": 0,           # total emails processed this session
    "pipeline": [
        {
            "id": 1, "title": "Stage 1: Extraction", "desc": "Extracting emails and attachments",
            "status": "Pending", "steps": [
                {"label": "Email fetched successfully", "status": "Pending", "time": None},
                {"label": "Attachments downloaded", "status": "Pending", "time": None},
                {"label": "File validated", "status": "Pending", "time": None},
            ]
        },
        {
            "id": 2, "title": "Stage 2: Analysis", "desc": "Analyzing data and business units",
            "status": "Pending", "steps": [
                {"label": "Data ingested", "status": "Pending", "time": None},
                {"label": "Processing business units", "status": "Pending", "time": None},
                {"label": "Analysis in progress", "status": "Pending", "time": None},
            ]
        },
        {
            "id": 3, "title": "Stage 3: Sync", "desc": "Updating system and dashboard",
            "status": "Pending", "steps": [
                {"label": "Updating dashboard", "status": "Pending", "time": None},
                {"label": "Pushing final status", "status": "Pending", "time": None},
                {"label": "Sync completed", "status": "Pending", "time": None},
            ]
        }
    ]
}

def update_pipeline_step(stage_idx, step_idx, status):
    """Helper to update pipeline status in real-time."""
    now = datetime.now().strftime("%I:%M:%S %p")
    stage = sync_status["pipeline"][stage_idx]
    step = stage["steps"][step_idx]
    step["status"] = status
    step["time"] = now if status in ["Completed", "In Progress"] else step.get("time")
    
    if any(s["status"] == "In Progress" for s in stage["steps"]): stage["status"] = "In Progress"
    elif all(s["status"] == "Completed" for s in stage["steps"]): stage["status"] = "Completed"
    elif any(s["status"] == "Completed" for s in stage["steps"]): stage["status"] = "In Progress"
    else: stage["status"] = "Pending"

def reset_pipeline():
    """Resets pipeline to initial state."""
    for stage in sync_status["pipeline"]:
        stage["status"] = "Pending"
        for step in stage["steps"]:
            step["status"] = "Pending"; step["time"] = None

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
                # 🛡️ HEALING: Validate URL to prevent null-byte corruption or invalid schemes
                if not str(delta_link).startswith("https://") or "\x00" in str(delta_link):
                    logger.warning(" [Graph] Detected corrupted delta link. Deleting and restarting sync...")
                    if os.path.exists(DELTA_FILE):
                        os.remove(DELTA_FILE)
                    url = f"{GRAPH_BASE_URL}/users/{self.user_email}/mailFolders/inbox/messages/delta"
                else:
                    url = delta_link
                    logger.info(" [Graph] Syncing incrementally (Delta)...")
            else:
                # 🚀 OPTIMIZATION: Start from today to avoid loading years of historical data
                today_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT00:00:00Z")
                url = f"{GRAPH_BASE_URL}/users/{self.user_email}/mailFolders/inbox/messages/delta?$filter=receivedDateTime ge {today_iso}"
                logger.info(f" [Graph] Starting fresh sync from {today_iso} onwards...")

            messages = []
            while url:
                # Extra safety check inside the loop
                if not str(url).startswith("https://"):
                    logger.error(f" [!] Aborting sync due to invalid URL: {url}")
                    break
                response = requests.get(url, headers=headers)
                if response.status_code != 200:
                    logger.error(f" [!] Graph API error: {response.text}")

                    # 🔥 SELF-HEALING: Delta token expired → restart full sync
                    if "SyncStateNotFound" in response.text or "ResyncRequired" in response.text:
                        logger.warning(" [Graph] Delta token expired. Deleting stale token and restarting full sync...")
                        if os.path.exists(DELTA_FILE):
                            os.remove(DELTA_FILE)
                        url = f"{GRAPH_BASE_URL}/users/{self.user_email}/mailFolders/inbox/messages/delta"
                        continue  # retry with fresh full sync URL

                    break  # non-recoverable error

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
        sync_status["status"] = "Checking"
        logger.info(" [Graph] Polling Microsoft 365 for new financial documents...")
        messages = self.get_delta_messages()
        
        logger.info(f" [Graph] Delta sync returned {len(messages)} total message(s).")
        
        if not messages:
            sync_status["status"] = "Idle"
            reset_pipeline()
            return
            
        # Filter for messages with attachments and log skipped ones
        work_list = []
        for m in messages:
            reset_pipeline() # Ensure a fresh start for the matched email
            # Stage 1, Step 1: Email fetched successfully
            update_pipeline_step(0, 0, "Completed")
            
            subject = m.get("subject", "No Subject")
            sender = m.get("from", {}).get("emailAddress", {}).get("address", "Unknown Sender")
            
            if not m.get("hasAttachments", False):
                logger.info(f"   [Skip] '{subject}' from {sender} (No attachments)")
            else:
                work_list.append(m)

        if work_list:
            logger.info(f" [Graph] Found {len(work_list)} email(s) with attachments. Analyzing keywords...")
            # Set to Processing to trigger the UI notification toast
            sync_status["status"] = "Processing"
            self.download_attachments(work_list)
            # Finish only after ALL work is done
            sync_status["status"] = "Synced"
            sync_status["last_checked"] = datetime.now(timezone.utc).isoformat()
        else:
            sync_status["status"] = "Idle"
            sync_status["last_checked"] = datetime.now(timezone.utc).isoformat()

    # =========================
    # DOWNLOAD ATTACHMENTS
    # =========================
    def download_attachments(self, messages):
        token = self.authenticate()
        headers = {"Authorization": f"Bearer {token}"}

        for msg in messages:
            message_id = msg.get("id")
            raw_subject = msg.get("subject") or "no_subject"
            subject_token = raw_subject.replace(" ", "_").lower()
            sender = msg.get("from", {}).get("emailAddress", {}).get("address", "Unknown Sender")

            # 🛡️ GATE 3: SENDER SANCTUARY (STRICT VIP LIST)
            # Only accept emails from specific approved addresses in .env
            authorized = os.getenv("AUTHORIZED_EMAILS", "").lower()
            authorized_list = [e.strip() for e in authorized.split(",") if e.strip()]

            if sender.lower() not in authorized_list:
                logger.info(f"   [BLOCKED: UNAUTHORIZED SENDER] '{raw_subject}' from {sender}.")
                sync_status["skipped"] = f"Unauthorized Sender: {sender}"
                sync_status["status"] = "Idle"
                continue

            # 🛡️ GATE 1: STRICT SUBJECT FILTER (ELITE FINANCE ONLY)
            finance_keywords = [
                "p&l", "ebitda", "revenue", "profit", "invoice", "bu ", "finops",
                "budget", "forecast", "expense", "receipt", "ledger", "statement",
                "balance", "cash flow", "ebitda", "target", "projection", "actuals",
                "variance", "p&l", "payable", "receivable", "payroll", "tax", "finance",
                "financial", "data", "monthly", "weekly", "quarterly",
                "sales", "business"
            ]
            
            subject_lower = raw_subject.lower()
            if not any(kw in subject_lower for kw in finance_keywords):
                logger.info(f"   [BLOCKED: NON-FINANCE] '{raw_subject}' from {sender}.")
                sync_status["skipped"] = f"Non-Financial Content: {raw_subject}"
                sync_status["status"] = "Idle"
                continue

            # 🛡️ GATE 4: MANDATORY ATTACHMENT LOCK
            if not msg.get("hasAttachments", False):
                logger.info(f"   [BLOCKED: NO ATTACHMENTS] '{raw_subject}' from {sender}.")
                sync_status["skipped"] = f"No Attachments Found: {raw_subject}"
                sync_status["status"] = "Idle"
                continue

            # Save to central data store
            attachments_url = f"{GRAPH_BASE_URL}/users/{self.user_email}/messages/{message_id}/attachments"
            # (Logic continues below...)
            response = requests.get(attachments_url, headers=headers)
            if response.status_code != 200: continue

            attachments = response.json().get("value", [])
            for att in attachments:
                if att.get("@odata.type") == "#microsoft.graph.fileAttachment":
                    file_name = att.get("name")
                    content_bytes = att.get("contentBytes")

                    if not content_bytes or not file_name: continue

                    # Save to central data store
                    safe_filename = f"{message_id[:8]}_{file_name}"
                    file_path = os.path.join(ATTACHMENT_DIR, safe_filename)

                    with open(file_path, "wb") as f:
                        f.write(base64.b64decode(content_bytes))

                    update_pipeline_step(0, 1, "Completed")

                    # Stage 1, Step 3: File validated
                    update_pipeline_step(0, 2, "Completed")

                    logger.info(f"     [+] Saved attachment: {file_name}")

                    # 🔥 TRIGGER INTELLIGENCE PIPELINE
                    self._trigger_pipeline(file_path, raw_subject, sender, message_id, safe_filename)
                    
                    # Stage 3, Step 2: Pushing final status
                    update_pipeline_step(2, 1, "Completed")
                    # Stage 3, Step 3: Sync completed
                    update_pipeline_step(2, 2, "Completed")
                    sync_status["last_synced"] = datetime.now(timezone.utc).isoformat()
                    sync_status["last_file"] = file_name

    # =========================
    # INTELLIGENCE PIPELINE TRIGGER
    # =========================
    def _trigger_pipeline(self, file_path, subject=None, sender=None, message_id=None, stored_filename=None):
        """
        Two-Stage Cognitive Pipeline:
          Stage 1 → Extract + store in Zamil_General_raw (inbox)
          Stage 2 → Auto-route to {BU_Name}_raw + run Intelligence Engine
        """
        file_name = os.path.basename(file_path)
        # Create a unique ID for this extraction (file-based)
        extraction_id = f"graph_{message_id or 'manual'}_{file_name}"
        
        # 🛡️ DE-DUPLICATION GUARD: Skip if already processed
        if self.db.is_extraction_processed(extraction_id):
            logger.info(f"     [Skip] Attachment {file_name} already processed.")
            return

        try:
            logger.info(f"     [+] Extracting: {file_name}")

            # Log as Pending initially
            self.db.log_extraction(extraction_id, stored_filename or file_name, "Graph API", subject, sender, 0, "PENDING")

            # Step 1: Multimodal Extraction (Vision / OCR / Excel)
            extracted_data = self.processor.process(file_path)
            if not extracted_data:
                logger.warning(f"     [!] Extraction yielded no data for {file_path}")
                self.db.log_extraction(extraction_id, file_name, "Graph API", subject, sender, 0, "ERROR", "No data extracted")
                return

            logger.info(f"     [+] Extracted {len(extracted_data)} records. Running two-stage ingestion...")

            # Step 2: Stage 1 → Zamil_General_raw  |  Stage 2 → {BU}_raw + Analysis
            # Stage 2, Step 1: Data ingested
            update_pipeline_step(1, 0, "In Progress")
            
            # Stage 3, Step 1: Updating dashboard
            update_pipeline_step(2, 0, "In Progress")
            
            result = self.pipeline.ingest_raw_records(extracted_data)
            update_pipeline_step(1, 0, "Completed")
            update_pipeline_step(2, 0, "Completed")

            routed_bus = result.get("bus", [])
            total = result.get("total", 0)

            # Mark as completed in the logs
            self.db.log_extraction(extraction_id, stored_filename or file_name, "Graph API", subject, sender, total, "COMPLETED")

            if routed_bus:
                # Stage 2, Step 2: Processing business units
                update_pipeline_step(1, 1, "Completed")
                # Stage 2, Step 3: Analysis in progress
                update_pipeline_step(1, 2, "Completed")
                logger.info(f"     [✓] Routed {total} records to BU tables: {routed_bus}")
                sync_status["bus_updated"] = routed_bus
            else:
                logger.warning(f"     [!] Data staged in Zamil_General_raw but no BU_Name detected for routing.")

        except Exception as e:
            logger.error(f"     [!] Pipeline Trigger Error: {str(e)}")
            self.db.log_extraction(extraction_id, stored_filename or file_name, "Graph API", subject, sender, 0, "ERROR", str(e))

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