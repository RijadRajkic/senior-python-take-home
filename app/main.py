import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.routes.extractions import router as extractions_router
from app.db.base import init_db

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s - %(message)s",
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(
    title="Contract Clause Extractor",
    version="0.1.0",
    description="Extracts structured clauses from legal contracts using an LLM.",
    lifespan=lifespan,
)


@app.get("/api/health", tags=["health"])
async def health() -> dict:
    return {"status": "ok"}


app.include_router(extractions_router)
