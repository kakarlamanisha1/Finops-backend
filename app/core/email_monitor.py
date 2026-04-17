import imaplib
import email
import os
import time
import logging
from email.header import decode_header
from app.core.doc_processor import DocProcessor
from app.core.pipeline import FinancialPipeline
from apscheduler.schedulers.background import BackgroundScheduler
import os
from dotenv import load_dotenv

load_dotenv()

# Logging setup
logger = logging.getLogger("EmailIngestor")
logger.setLevel(logging.INFO)

# Configuration from ENV
IMAP_SERVER = os.getenv("IMAP_SERVER", "imap.gmail.com")
EMAIL_USER = os.getenv("EMAIL_USER", "finance-bot@company.com")
EMAIL_PASS = os.getenv("EMAIL_PASS", "secure-password")
ATTACHMENT_DIR = "data/attachments"

class EmailMonitor:
    """
    Automated Email Ingestion: Polling a mailbox for financial reports
    and extracting attachments for downstream processing.
    """
    
    def __init__(self):
        self.processor = DocProcessor()
        self.pipeline = FinancialPipeline()
        os.makedirs(ATTACHMENT_DIR, exist_ok=True)

    def check_emails(self):
        """Polls the inbox for UNSEEN financial emails."""
        try:
            logger.info(" [*] Polling mailbox for new financial documents...")
            
            # Connect to the server
            mail = imaplib.IMAP4_SSL(IMAP_SERVER)
            mail.login(EMAIL_USER, EMAIL_PASS)
            mail.select("inbox")

            # Search for unseen messages
            status, messages = mail.search(None, 'UNSEEN')
            if status != "OK":
                logger.warning(" [!] Could not search inbox.")
                return

            msg_ids = messages[0].split()
            logger.info(f" [+] Found {len(msg_ids)} new emails.")

            for m_id in msg_ids:
                status, msg_data = mail.fetch(m_id, "(RFC822)")
                if status != "OK": continue

                for response_part in msg_data:
                    if isinstance(response_part, tuple):
                        msg = email.message_from_bytes(response_part[1])
                        subject, encoding = decode_header(msg["Subject"])[0]
                        if isinstance(subject, bytes):
                            subject = subject.decode(encoding or "utf-8")
                        
                        sender = msg.get("From")
                        logger.info(f"   [-] Processing email: '{subject}' from {sender}")

                        # CONDITION-BASED FILTERING
                        # Only process if subject contains certain keywords
                        keywords = ["report", "invoice", "revenue", "profit", "bu", "zamil"]
                        if not any(kw in subject.lower() for kw in keywords):
                            logger.info("    [!] Skipping: Subject does not match conditions.")
                            continue

                        self._process_attachments(msg, sender, subject)

            mail.logout()
        except Exception as e:
            logger.error(f" [!] Mail Polling Error: {str(e)}")

    def _process_attachments(self, msg, sender, subject):
        """Extracts and triggers processing for each attachment."""
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            if part.get("Content-Disposition") is None:
                continue

            filename = part.get_filename()
            if filename:
                decode_file, encoding = decode_header(filename)[0]
                if isinstance(decode_file, bytes):
                    filename = decode_file.decode(encoding or "utf-8")
                
                # Save attachment
                file_path = os.path.join(ATTACHMENT_DIR, filename)
                with open(file_path, "wb") as f:
                    f.write(part.get_payload(decode=True))
                
                logger.info(f"     [+] Saved attachment: {filename}")

                # Trigger Multimodal Extraction & Analysis
                self._trigger_analysis(file_path, sender)

    def _trigger_analysis(self, file_path, sender):
        """
        Cognitive Pipeline: 
        1. Extract Raw JSON from file
        2. Feed into FinancialPipeline for normalization & DB storage
        """
        try:
            # Step 1: Extract from varied format
            extracted_data = self.processor.process(file_path)
            if not extracted_data:
                logger.warning(f"     [!] No data extracted from {file_path}")
                return

            # Step 2: Push to current pipeline logic
            # We wrap the data in a temporary dataframe (as the pipeline expects df/file)
            # Or we can update pipeline.run to handle raw list of dicts.
            import pandas as pd
            df = pd.DataFrame(extracted_data)
            
            # Identify BU from filename or subject (Simulation)
            bu_name = self._guess_bu_from_filename(file_path)
            
            # Upsert into DB
            from app.database.db_manager import DatabaseManager
            db = DatabaseManager()
            db.upsert_raw(bu_name, extracted_data)
            
            # Run Intelligence engine
            self.pipeline.analyse_business(bu_name)
            logger.info(f"     [+] Successfully analysed BU: '{bu_name}' from {file_path}")
            
        except Exception as e:
            logger.error(f"     [!] Extraction Workflow Error: {str(e)}")

    def _guess_bu_from_filename(self, filename):
        """Simple heuristic to guess BU from filename or context."""
        fn = filename.lower()
        if "bu-1" in fn or "retail" in fn: return "BU-1"
        if "bu-2" in fn or "energy" in fn: return "BU-2"
        if "bu-3" in fn or "tech" in fn:   return "BU-3"
        return "Global_Ingestion"

# Scheduler integration
scheduler = BackgroundScheduler()
monitor = EmailMonitor()

def start_email_monitor():
    """Initializes the background polling service."""
    logger.info(" [Monitor] Starting Background Email Ingestion Worker (Interval: 5m)")
    scheduler.add_job(monitor.check_emails, 'interval', minutes=5)
    scheduler.start()
