from apscheduler.schedulers.background import BackgroundScheduler
from app.core.pipeline import FinancialPipeline
import os
from datetime import datetime
import time

class FinancialScheduler:
    def __init__(self):
        self.scheduler = BackgroundScheduler()
        self.pipeline = FinancialPipeline()

    def start(self):
        """Starts the nightly job scheduler."""
        print(" [Scheduler] Starting Nightly Intelligence Pipeline...")
        # Run every night at midnight
        self.scheduler.add_job(self.run_nightly_pipeline, 'cron', hour=0, minute=0)
        # Initial run on startup (optional for testing)
        self.scheduler.add_job(self.run_nightly_pipeline, 'date', run_date=datetime.now())
        self.scheduler.start()

    def stop(self):
        self.scheduler.shutdown()

    def run_nightly_pipeline(self):
        """Processes all business units through the AI Engine dynamically."""
        print(f" [Scheduler] Executing automated bulk analytics at {datetime.now()}")
        bu_files = self.pipeline.list_available_bus()
        
        if not bu_files:
            print(" [Scheduler] No Business Units found in database.")
            return

        for bu_name in bu_files:
            try:
                print(f" [Scheduler] Triggering automated analysis for: {bu_name}")
                self.pipeline.analyse_business(bu_name)
                print(f" [OK] {bu_name}: Synced intelligence features successfully.")
            except Exception as e:
                print(f" [ERROR] Failed to process {bu_name}: {e}")

finance_scheduler = FinancialScheduler()

if __name__ == "__main__":
    finance_scheduler.start()
    try:
        # Keep the main thread alive dynamically for the chron jobs
        while True:
            time.sleep(2)
    except (KeyboardInterrupt, SystemExit):
        finance_scheduler.stop()
