from fastapi import APIRouter, UploadFile, File, HTTPException, BackgroundTasks
import shutil
import os
from app.core.pipeline import FinancialPipeline
from app.core.graph_monitor import sync_status

router = APIRouter()
pipeline = FinancialPipeline()

UPLOAD_DIR = "data/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

@router.post("/upload")
async def upload_file(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    """
    Ingests a CSV/Excel file and automatically triggers the Analysis engine.
    The analysis runs in the background so the upload feels instant.
    """
    temp_path = os.path.join(UPLOAD_DIR, file.filename)
    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        # 1. Staging Data (Instant)
        result = pipeline.run(temp_path)
        modified_bus = result.get("bus", [])
        total_rows = result.get("total", 0)

        # 2. Trigger Auto-Analysis for every modified BU (Background)
        for bu in modified_bus:
            print(f" [+] Queuing background analysis for: {bu}")
            background_tasks.add_task(pipeline.analyse_business, bu)

        # 3. Update sync_status for the frontend indicator
        from datetime import datetime, timezone
        sync_status["status"]      = "Synced"
        sync_status["last_synced"] = datetime.now(timezone.utc).isoformat()
        sync_status["last_file"]   = file.filename
        sync_status["bus_updated"] = modified_bus

        # Log to the unified Ingestion/Invoice Log
        from app.database.db_manager import DatabaseManager
        db = DatabaseManager()
        db.log_extraction(
            f"manual_{datetime.now().strftime('%Y%m%d%H%M%S')}", 
            file.filename, "Manual Upload", "User Uploaded File", "Internal Admin", 
            total_rows, "COMPLETED"
        )

        return {
            "filename": file.filename,
            "status": "Success",
            "message": f"Ingested {total_rows} rows. ✦ Auto-Analysis triggered for: {', '.join(modified_bus)}",
            "bus": modified_bus
        }
    except Exception as e:
        print(f" [!] Upload Error: {str(e)}") 
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


@router.get("/graph-status")
async def get_graph_status():
    """Returns the current processing status of the Microsoft Graph Monitor."""
    return sync_status


@router.post("/trigger-reanalysis")
async def trigger_reanalysis(background_tasks: BackgroundTasks):
    """
    Manually re-runs analysis for ALL registered Business Units.
    Useful for CFO-on-demand refresh without needing to upload a new file.
    """
    from app.database.db_manager import DatabaseManager
    db = DatabaseManager()
    bus = db.list_bus()
    bus = [b for b in bus if b.lower() not in ('finsight_general', 'global_ingestion')]

    if not bus:
        raise HTTPException(status_code=404, detail="No business units found.")

    for bu in bus:
        background_tasks.add_task(pipeline.analyse_business, bu)

    from datetime import datetime, timezone
    sync_status["status"]      = "Processing"
    sync_status["last_checked"] = datetime.now(timezone.utc).isoformat()
    sync_status["bus_updated"] = bus

    return {
        "status": "Re-analysis triggered",
        "bus": bus,
        "message": f"Background analysis started for: {', '.join(bus)}"
    }

@router.get("/ingestion-logs")
async def get_ingestion_logs():
    """Returns the history of all files extracted from emails/uploads."""
    from app.database.db_manager import DatabaseManager
    db = DatabaseManager()
    return db.fetch_ingestion_logs()

from fastapi.responses import FileResponse
@router.get("/download-invoice/{filename}")
async def download_invoice(filename: str):
    """Serves the original attachment file for viewing."""
    # We look in the attachments directory
    ATTACHMENT_DIR = os.path.join("data", "attachments")
    file_path = os.path.join(ATTACHMENT_DIR, filename)
    
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File not found.")
    
    return FileResponse(file_path)

