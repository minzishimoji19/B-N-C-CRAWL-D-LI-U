"""Health check endpoints."""

import logging

from fastapi import APIRouter, Request, status
from fastapi.responses import JSONResponse

from app.core.config import Settings, get_settings
from app.db.session import DatabaseManager
from app.schemas.health import DatabaseHealthResponse, HealthResponse

logger = logging.getLogger("app.health")

router = APIRouter(tags=["health"])
db_router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse, summary="Service health check")
async def health_check(request: Request) -> HealthResponse:
    """Return service health metadata without exposing secrets or internal details."""
    settings: Settings = getattr(request.app.state, "settings", None) or get_settings()
    return HealthResponse(
        status="ok",
        app=settings.APP_NAME,
        environment=settings.APP_ENV,
    )


@db_router.get(
    "/health/db",
    response_model=DatabaseHealthResponse,
    response_model_exclude_none=True,
    summary="Database readiness check",
    responses={
        503: {"model": DatabaseHealthResponse, "description": "Database unavailable"},
    },
)
async def database_health_check(
    request: Request,
) -> DatabaseHealthResponse | JSONResponse:
    """Verify live PostgreSQL connectivity via SELECT 1 without leaking credentials."""
    db_manager: DatabaseManager | None = getattr(request.app.state, "db", None)
    if db_manager is None:
        logger.error("Database readiness check failed: DatabaseManager not initialized.")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=DatabaseHealthResponse(
                status="error",
                database="unavailable",
                detail="Database connection check failed.",
            ).model_dump(exclude_none=True),
        )

    try:
        await db_manager.check_connection()
    except Exception as exc:
        logger.warning("Database readiness check failed (%s).", type(exc).__name__)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content=DatabaseHealthResponse(
                status="error",
                database="unavailable",
                detail="Database connection check failed.",
            ).model_dump(exclude_none=True),
        )

    return DatabaseHealthResponse(
        status="ok",
        database="connected",
    )
