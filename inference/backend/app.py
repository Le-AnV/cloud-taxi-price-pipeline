"""FastAPI application entrypoint with startup model loading via lifespan."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from backend.api.routes import router
from backend.config import get_settings
from backend.services.feature_engineering_service import FeatureEngineeringService
from backend.services.prediction_service import PredictionService
from backend.services.routing_service import RoutingService
from backend.utils.logging import configure_logging
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

settings = get_settings()
configure_logging(settings.log_level)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Load model and reusable services once at application startup."""
    app_settings = get_settings()
    app.state.routing_service = RoutingService(app_settings)
    app.state.feature_service = FeatureEngineeringService()
    app.state.prediction_service = PredictionService(app_settings, allow_missing=True)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(router, prefix=settings.api_v1_prefix)

frontend_dist_path = Path(__file__).resolve().parent / "frontend_dist"
frontend_index_path = frontend_dist_path / "index.html"

if frontend_dist_path.exists():
    app.mount(
        "/assets", StaticFiles(directory=frontend_dist_path / "assets"), name="assets"
    )


@app.get("/", include_in_schema=False, response_model=None)
async def root() -> Response:
    """Serve the built frontend when available."""

    if frontend_index_path.exists():
        return FileResponse(frontend_index_path)

    return JSONResponse(
        status_code=200,
        content={
            "message": (
                "Frontend not built into this image. "
                "Build the React app and copy dist/ into backend/frontend_dist."
            ),
        },
    )
