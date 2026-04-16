from fastapi import APIRouter, UploadFile, File, HTTPException, BackgroundTasks
import shutil
import os
from app.core.pipeline import FinancialPipeline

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
