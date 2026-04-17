from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.ingestion import router as ingestion_router
from app.api.intelligence import router as intelligence_router
from app.core.email_monitor import start_email_monitor, scheduler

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
    # Initialise the background email monitor
    start_email_monitor()

@app.on_event("shutdown")
def shutdown_event():
    scheduler.shutdown()

# Include Routers
app.include_router(ingestion_router, tags=["Ingestion"])
app.include_router(intelligence_router, tags=["Intelligence"])

@app.get("/")
async def root():
    return {"message": "Zamil Financial Intelligence API is Active", "status": "Ready", "worker": "Active"}
