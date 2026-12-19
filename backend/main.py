from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pathlib import Path

from backend.config import settings
from backend.routes.rescue import router as rescue_router
from backend.services import database


@asynccontextmanager
async def lifespan(_app):
    provider = settings.database_provider.strip().lower()
    if provider == "sqlite":
        database.initialize()
    elif provider == "dynamodb":
        from backend.services.dynamodb_repository import dynamodb_ngo_repository
        from backend.services.ngo_matching import NGO_DATA
        import json

        dynamodb_ngo_repository.seed_if_missing(json.loads(NGO_DATA.read_text(encoding="utf-8")))
    else:
        raise RuntimeError("DATABASE_PROVIDER must be 'sqlite' or 'dynamodb'.")
    yield


app = FastAPI(title="Festive Food Rescue API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_origin],
    allow_credentials=False,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(rescue_router, prefix="/api/rescue", tags=["rescue"])
UPLOAD_DIR = Path(__file__).parent / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=UPLOAD_DIR), name="uploads")


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
