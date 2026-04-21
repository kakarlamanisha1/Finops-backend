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

        # Just trigger the main background loop once
        monitor.poll_and_process()

        logger.info("✅ Graph ingestion test completed")

    except Exception as e:
        logger.error(f"❌ Error during ingestion test: {str(e)}", exc_info=True)


if __name__ == "__main__":
    run_graph_ingestion()