from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.ingestion import router as ingestion_router
from app.api.intelligence import router as intelligence_router
from app.api.chat import router as chat_router
from app.core.graph_monitor import start_graph_monitor
from app.core.pipeline import FinancialPipeline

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
<<<<<<< HEAD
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
=======
    # Start the automated Microsoft Graph monitor
    start_graph_monitor()

# Include Routers
app.include_router(ingestion_router, tags=["Ingestion"])
app.include_router(intelligence_router, tags=["Intelligence"])
app.include_router(chat_router, tags=["AI Chatbot"])
>>>>>>> e29c638dac84e959ecfe2f2b500fe5993ad03624

@app.get("/")
async def root():
    return {"message": "Zamil Financial Intelligence API is Active", "status": "Ready", "worker": "Active"}

if __name__ == "__main__":
    import uvicorn
    import os
    from dotenv import load_dotenv
    
    # Load environment variables from .env file
    load_dotenv()
    
    # Read host and port from .env (fallback to 0.0.0.0:8000 if not found)
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 8000))
    
    # Host exposes the server to your local WiFi network
    uvicorn.run("app.main:app", host=host, port=port, reload=True)
