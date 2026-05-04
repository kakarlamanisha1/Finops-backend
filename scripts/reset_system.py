import os
import sys
import shutil
import logging
from app.database.db_manager import DatabaseManager

# Add parent directory to path for imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

logging.basicConfig(level=logging.INFO, format='%(levelname)s: %(message)s')
logger = logging.getLogger("ResetSystem")

def reset_system(full_wipe=False, clear_sync=True):
    db = DatabaseManager()
    
    tables_to_truncate = [
        "group_insights",
        "group_forecasts",
        "ar_transactions",
        "ap_transactions",
        "gl_entries",
        "cash_transactions",
        "recommendations",
        "Email_data_Extracter",
        "chat_history",
        "chat_audit_log",
        "targets",
        "_bu_registry"
    ]
    
    if full_wipe:
        tables_to_truncate.extend(["dim_business_units", "dim_accounts"])
        logger.warning(" [!] Full wipe requested. Core registries will be deleted.")

    logger.info(" [DB] Starting database truncation...")
    
    try:
        with db._conn() as conn:
            with conn.cursor() as cur:
                for table in tables_to_truncate:
                    logger.info(f"   [-] Truncating table: {table}")
                    cur.execute(f"TRUNCATE TABLE {table} CASCADE")
            conn.commit()
        logger.info(" [✓] Database truncation complete.")
    except Exception as e:
        logger.error(f" [!] Database truncation failed: {e}")

    if clear_sync:
        logger.info(" [Sync] Clearing Graph synchronization state...")
        
        # 1. Delete delta_link.txt
        if os.path.exists("delta_link.txt"):
            os.remove("delta_link.txt")
            logger.info("   [-] Deleted delta_link.txt")
        
        # 2. Clear attachments
        attachment_dir = os.path.join("data", "attachments")
        if os.path.exists(attachment_dir):
            shutil.rmtree(attachment_dir)
            os.makedirs(attachment_dir)
            logger.info("   [-] Cleared data/attachments/ directory")
            
    logger.info("\n [OK] System reset complete. The next Graph sync will be a fresh full sync.")

if __name__ == "__main__":
    print("\n" + "="*50)
    print("      FINOPS INTELLIGENCE SYSTEM RESET")
    print("="*50)
    print(" This will delete financial data from the database.")
    
    confirm = input("\n Are you sure you want to proceed? (y/N): ").lower()
    if confirm != 'y':
        print(" Aborted.")
        sys.exit(0)
        
    full_wipe_choice = input(" Do you want a FULL WIPE? (Deletes BU Registry) (y/N): ").lower()
    full_wipe = full_wipe_choice == 'y'
    
    clear_sync_choice = input(" Do you want to reset Graph sync state? (y/N): ").lower()
    clear_sync = clear_sync_choice == 'y'
    
    reset_system(full_wipe=full_wipe, clear_sync=clear_sync)
