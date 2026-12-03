"""FastAPI application: the research engine's internal API (``/internal/v1``)."""

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import v1 as internal_v1
from app.config import settings
from app.middleware.auth import verify_api_key


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize and cleanup application resources."""
    # Internal research API v1: shared engine objects (ports, evidence index).
    internal_v1.start(app, settings)

    yield

    internal_v1.stop(app)


# Disable docs in production
is_dev = os.getenv("ENVIRONMENT", "development") == "development"

# Create FastAPI app
app = FastAPI(
    title="Fixed Income Research Engine",
    description="Internal research API (/internal/v1) over the research_engine package",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/docs" if is_dev else None,
    redoc_url="/redoc" if is_dev else None,
    openapi_url="/openapi.json" if is_dev else None,
)

# Internal research API v1 (/internal/v1/*, X-API-Key required)
internal_v1.install(app)

# Add API key authentication middleware
app.middleware("http")(verify_api_key)

# Configure CORS based on environment
if settings.allowed_origin:
    origins = [settings.allowed_origin]
else:
    # Development fallback
    if os.getenv("ENVIRONMENT", "development") == "development":
        origins = ["http://localhost:5173", "http://localhost:3000"]
    else:
        origins = []  # No CORS in production without explicit config

if origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["POST", "GET"],
        allow_headers=["X-API-Key", "Content-Type"],
    )


@app.get("/health")
async def health_check():
    """
    Liveness check. Does not require API key authentication.

    Engine readiness is reported by ``GET /internal/v1/capabilities``.
    """
    return {"status": "healthy"}
