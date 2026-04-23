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
    # Start the automated Microsoft Graph monitor
    start_graph_monitor()

# Include Routers
app.include_router(ingestion_router, tags=["Ingestion"])
app.include_router(intelligence_router, tags=["Intelligence"])
app.include_router(chat_router, tags=["AI Chatbot"])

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
