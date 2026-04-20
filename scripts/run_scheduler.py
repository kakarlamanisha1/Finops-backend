import sys
import os
import logging

# Fix import path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.scheduler import EmailIngestionScheduler

# Logging setup
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(levelname)s - %(name)s - %(message)s"
)


if __name__ == "__main__":
    scheduler = EmailIngestionScheduler(interval_seconds=60)  # 5 min
    scheduler.start()