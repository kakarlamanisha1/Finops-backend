import time
import logging
from app.core.graph_monitor import GraphEmailMonitor

logger = logging.getLogger(__name__)


class EmailIngestionScheduler:
    def __init__(self, interval_seconds=300):  # 5 minutes
        self.interval = interval_seconds
        self.monitor = GraphEmailMonitor()

    def run_once(self):
        """
        Run one ingestion cycle
        """
        try:
            logger.info("🚀 Running email ingestion cycle...")

            messages = self.monitor.get_delta_messages()
            logger.info(f"Fetched {len(messages)} messages")

            if not messages:
                logger.info("No new messages found")
                return

            filtered = self.monitor.filter_messages(messages)
            logger.info(f"Filtered {len(filtered)} messages")

            if not filtered:
                logger.info("No messages with attachments")
                return

            files = self.monitor.download_attachments(filtered)

            if files:
                logger.info(f"Downloaded {len(files)} files")
                for f in files:
                    logger.info(f"📄 {f}")
            else:
                logger.info("No valid file attachments found")

        except Exception as e:
            logger.error(f"Scheduler error: {str(e)}", exc_info=True)

    def start(self):
        """
        Start continuous scheduler
        """
        logger.info(f"🕒 Starting scheduler (interval: {self.interval} seconds)")

        while True:
            self.run_once()
            time.sleep(self.interval)