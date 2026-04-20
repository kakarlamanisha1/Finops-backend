import logging
from app.core.graph_monitor import GraphEmailMonitor

# -------------------------------
# LOGGING SETUP (IMPORTANT)
# -------------------------------
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s"
)

logger = logging.getLogger("graph_test")


def run_graph_ingestion():
    try:
        logger.info("🚀 Starting Graph Email Ingestion Test")

        monitor = GraphEmailMonitor()

        # Step 1: Fetch emails
        messages = monitor.get_delta_messages()
        logger.info(f"Total messages fetched: {len(messages)}")

        # Step 2: Debug sample
        monitor.debug_messages(messages)

        # Step 3: Filter emails
        filtered = monitor.filter_messages(messages)
        logger.info(f"Filtered messages (with attachments): {len(filtered)}")

        if not filtered:
            logger.warning("⚠️ No emails with attachments found")
            return

        # Step 4: Download attachments
        files = monitor.download_attachments(filtered)

        if not files:
            logger.warning("⚠️ No downloadable file attachments found")
        else:
            logger.info("✅ Downloaded files:")
            for f in files:
                print(f"📄 {f}")

        logger.info("✅ Graph ingestion test completed")

    except Exception as e:
        logger.error(f"❌ Error during ingestion test: {str(e)}", exc_info=True)


if __name__ == "__main__":
    run_graph_ingestion()