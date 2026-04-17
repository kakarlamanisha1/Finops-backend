import os
import requests
import logging
import base64
from azure.identity import ClientSecretCredential
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Logger setup
logger = logging.getLogger(__name__)

# Constants
GRAPH_BASE_URL = "https://graph.microsoft.com/v1.0"
DELTA_FILE = "delta_link.txt"
UPLOAD_DIR = os.path.join("data", "uploads")


class GraphEmailMonitor:
    def __init__(self):
        self.client_id = os.getenv("CLIENT_ID")
        self.client_secret = os.getenv("CLIENT_SECRET")
        self.tenant_id = os.getenv("TENANT_ID")
        self.user_email = os.getenv("USER_EMAIL")

        if not all([self.client_id, self.client_secret, self.tenant_id, self.user_email]):
            raise ValueError("Missing required environment variables")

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
            logger.info("Authenticating with Microsoft Graph API...")
            token = self.credential.get_token("https://graph.microsoft.com/.default")
            logger.info("Authentication successful")
            return token.token
        except Exception as e:
            logger.error(f"Authentication failed: {str(e)}")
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
        token = self.authenticate()

        headers = {
            "Authorization": f"Bearer {token}"
        }

        delta_link = self._load_delta_link()

        if delta_link:
            url = delta_link
            logger.info("Using existing delta link (incremental sync)")
        else:
            url = f"{GRAPH_BASE_URL}/users/{self.user_email}/mailFolders/inbox/messages/delta"
            logger.info("Starting initial delta sync")

        messages = []

        while url:
            response = requests.get(url, headers=headers)

            if response.status_code != 200:
                logger.error(f"Failed to fetch emails: {response.text}")
                raise Exception("Graph API error")

            data = response.json()

            batch = data.get("value", [])
            messages.extend(batch)

            logger.info(f"Fetched batch of {len(batch)} messages")

            url = data.get("@odata.nextLink")

            if "@odata.deltaLink" in data:
                self._save_delta_link(data["@odata.deltaLink"])
                logger.info("Delta link updated")

        logger.info(f"Total messages fetched: {len(messages)}")
        return messages

    # =========================
    # DEBUG HELPER
    # =========================
    def debug_messages(self, messages, limit=5):
        logger.info("Debugging message structure...")

        for msg in messages[:limit]:
            print({
                "subject": msg.get("subject"),
                "isRead": msg.get("isRead"),
                "hasAttachments": msg.get("hasAttachments")
            })

    # =========================
    # FILTER EMAILS
    # =========================
    def filter_messages(self, messages):
        filtered = []

        for msg in messages:
            if msg.get("hasAttachments", False):
                filtered.append(msg)

        logger.info(f"Filtered {len(filtered)} messages with attachments")
        return filtered


    # =========================
    # DOWNLOAD ATTACHMENTS (FIXED + ROBUST)
    # =========================
    def download_attachments(self, messages):
        token = self.authenticate()

        headers = {
            "Authorization": f"Bearer {token}"
        }

        os.makedirs(UPLOAD_DIR, exist_ok=True)

        saved_files = []

        for msg in messages:
            message_id = msg.get("id")
            subject = (msg.get("subject") or "no_subject").replace(" ", "_")

            logger.info(f"Processing message: {subject}")

            attachments_url = f"{GRAPH_BASE_URL}/users/{self.user_email}/messages/{message_id}/attachments"

            response = requests.get(attachments_url, headers=headers)

            if response.status_code != 200:
                logger.error(f"Failed to fetch attachments for message {message_id}")
                continue

            attachments = response.json().get("value", [])

            if not attachments:
                logger.warning(f"No attachments found for message {subject}")
                continue

            for att in attachments:
                att_type = att.get("@odata.type")
                file_name = att.get("name")

                logger.info(f"Found attachment: {file_name} ({att_type})")

                # ✅ HANDLE REAL FILES ONLY
                if att_type == "#microsoft.graph.fileAttachment":
                    content_bytes = att.get("contentBytes")

                    if not content_bytes:
                        logger.warning(f"No content found in {file_name}")
                        continue

                    safe_filename = f"{message_id}_{file_name}"
                    file_path = os.path.join(UPLOAD_DIR, safe_filename)

                    with open(file_path, "wb") as f:
                        f.write(base64.b64decode(content_bytes))

                    logger.info(f"Saved attachment: {file_path}")
                    saved_files.append(file_path)

                    # 🔥 OPTIONAL PIPELINE TRIGGER
                    # self._trigger_pipeline(file_path)

                else:
                    # 🚨 THIS IS WHAT YOU WERE MISSING
                    logger.warning(
                        f"Skipping non-file attachment: {file_name} ({att_type})"
                    )

        logger.info(f"Total attachments downloaded: {len(saved_files)}")
        return saved_files

    # =========================
    # OPTIONAL PIPELINE TRIGGER
    # =========================
    def _trigger_pipeline(self, file_path):
        try:
            from app.core.doc_processor import DocProcessor

            logger.info(f"Triggering DocProcessor for {file_path}")
            DocProcessor().process(file_path)

        except Exception as e:
            logger.error(f"Pipeline processing failed: {str(e)}")