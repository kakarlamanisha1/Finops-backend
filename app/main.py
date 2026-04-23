from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.ingestion import router as ingestion_router
from app.api.intelligence import router as intelligence_router
from app.api.chat import router as chat_router
from app.core.graph_monitor import start_graph_monitor, scheduler

app = FastAPI(title="Zamil Financial Intelligence API")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Startup Events
@app.on_event("startup")
async def startup_event():
    # Ensure database is initialized and healthy (Postgres or SQLite)
    try:
        from app.database.db_manager import DatabaseManager
        db = DatabaseManager()
        db.list_bus()
        print(" [√] Database Health Check: Connection Successful.")
    except Exception as e:
        print(f" [!] CRITICAL: Database Health Check failed: {e}")
    
    # Initialise the background Microsoft Graph monitor
    start_graph_monitor()

@app.on_event("shutdown")
def shutdown_event():
    scheduler.shutdown()

# Include Routers with /api prefix (Production Standard)
app.include_router(ingestion_router, prefix="/api", tags=["Ingestion"])
app.include_router(intelligence_router, prefix="/api", tags=["Intelligence"])
app.include_router(chat_router, prefix="/api", tags=["AI Chatbot"])

# Compatibility Bridge: Allow existing UI to find suggested prompts at root
app.include_router(chat_router, tags=["Compatibility"])

@app.get("/")
async def root():
    return {"message": "Zamil Financial Intelligence API is Active", "status": "Ready", "worker": "Active"}
