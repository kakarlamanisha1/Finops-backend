from fastapi import APIRouter, UploadFile, File, HTTPException
import shutil
import os
from app.core.pipeline import FinancialPipeline

router = APIRouter()
pipeline = FinancialPipeline()

UPLOAD_DIR = "data/uploads"
os.makedirs(UPLOAD_DIR, exist_ok=True)

@router.post("/upload")
async def upload_file(file: UploadFile = File(...)):
    """
    Ingests a CSV/Excel file into finops.db.
    - Auto-detects BU names from the BU_Name column.
    - If {bu}_raw table exists → upserts (update existing rows, add new ones).
    - If new BU → creates {bu}_raw table automatically.
    """
    temp_path = os.path.join(UPLOAD_DIR, file.filename)
    with open(temp_path, "wb") as buffer:
        shutil.copyfileobj(file.file, buffer)

    try:
        count = pipeline.run(temp_path)
        return {
            "filename": file.filename,
            "status": "Success",
            "message": f"Stored {count} rows. Available BUs: {pipeline.list_available_bus()}",
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)
