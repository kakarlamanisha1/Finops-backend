from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.api.ingestion import router as ingestion_router
from app.api.intelligence import router as intelligence_router

app = FastAPI(title="Zamil Financial Intelligence API")

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Include Routers
app.include_router(ingestion_router, tags=["Ingestion"])
app.include_router(intelligence_router, tags=["Intelligence"])

@app.get("/")
async def root():
    return {"message": "Zamil Financial Intelligence API is Active", "status": "Ready"}
