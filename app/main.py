from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.ingestion import router as ingestion_router
from app.api.intelligence import router as intelligence_router
from app.api.chat import router as chat_router
from app.api.modules import router as modules_router
from app.api.benchmarking import router as benchmarking_router
from app.core.graph_monitor import start_graph_monitor
from app.core.pipeline import FinancialPipeline
from app.core.graph_monitor import scheduler

app = FastAPI(title="Zamil Financial Intelligence API")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
async def startup_event():
    # Ensure database is initialized
    try:
        from app.database.db_manager import DatabaseManager
        DatabaseManager()
        print(" [OK] Database Health Check: Connection Successful.")
    except Exception as e:
        print(f" [!] CRITICAL: Database Health Check failed: {e}")
    
    # 1. Start the Microsoft Graph monitor ONLY ONCE here
    start_graph_monitor()

@app.on_event("shutdown")
def shutdown_event():
    if scheduler.running:
        scheduler.shutdown()

# Include Routers at root level to match frontend hardcoded paths
app.include_router(ingestion_router, tags=["Ingestion"])
app.include_router(intelligence_router, tags=["Intelligence"])
app.include_router(chat_router, tags=["AI Chatbot"])
app.include_router(modules_router, tags=["Modules"])
app.include_router(benchmarking_router, tags=["Benchmarking"])

@app.get("/")
async def root():
    return {"message": "Zamil Financial Intelligence API is Active", "status": "Ready", "worker": "Active"}

# Legacy Compatibility Bridges (Fixes Frontend 404s)
@app.get("/available-bus")
async def available_bus_legacy():
    from app.api.intelligence import get_available_bus
    return await get_available_bus()

@app.get("/dashboard-formatted/{bu_name}")
async def dashboard_formatted_legacy(bu_name: str, mode: str = "Forecast", time_filter: str = "MTD"):
    if bu_name.lower() != "all bu":
        bu_name = bu_name.replace(" ", "_")
    from app.api.intelligence import get_formatted_dashboard
    return await get_formatted_dashboard(bu_name, mode, time_filter)

@app.post("/ai-predictions/{bu_name}")
async def ai_predictions_legacy(bu_name: str, context: dict = None):
    if bu_name.lower() != "all bu":
        bu_name = bu_name.replace(" ", "_")
    from app.api.intelligence import get_ai_predictions
    return await get_ai_predictions(bu_name, context)

if __name__ == "__main__":
    import uvicorn
    import os
    from dotenv import load_dotenv
    
    load_dotenv()
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("app.main:app", host=host, port=port, reload=True)
