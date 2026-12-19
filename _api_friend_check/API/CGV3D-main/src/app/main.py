"""FastAPI application factory and entrypoint."""

from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.dependencies import get_request_id
from app.api.errors import register_exception_handlers
from app.api.router import api_router
from app.api.routes.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import DatabaseManager
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.normalizer import CGVNormalizer


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage application startup and shutdown lifecycle."""
    settings: Settings = app.state.settings
    logger = configure_logging(settings.LOG_LEVEL)
    app.state.db = DatabaseManager(settings.DATABASE_URL, echo=settings.DEBUG)
    app.state.cgv_adapter = CGVAdapter(settings)
    app.state.cgv_normalizer = CGVNormalizer()
    logger.info(
        "Starting %s (env=%s)",
        settings.APP_NAME,
        settings.APP_ENV,
    )
    try:
        yield
    finally:
        cgv_adapter = getattr(app.state, "cgv_adapter", None)
        if cgv_adapter is not None:
            await cgv_adapter.aclose()
        db = getattr(app.state, "db", None)
        if db is not None:
            await db.dispose()
        logging.getLogger("app").info("Shutdown complete for %s", settings.APP_NAME)


def create_app(custom_settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    settings = custom_settings or get_settings()

    application = FastAPI(
        title=settings.APP_NAME,
        version="0.2.0",
        description=(
            "Independent CGV 3D seat selection assistance backend API "
            "(read-only catalog/showtimes + static 3D auditorium layouts)."
        ),
        debug=settings.DEBUG,
        lifespan=lifespan,
        docs_url="/docs" if settings.APP_ENV != "production" else None,
        redoc_url=None,
    )
    application.state.settings = settings

    @application.middleware("http")
    async def attach_request_id(request: Request, call_next):
        req_id = get_request_id(request)
        response = await call_next(request)
        response.headers.setdefault("X-Request-ID", req_id)
        return response

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    register_exception_handlers(application)

    # Root health check and versioned API routes
    application.include_router(health_router)
    application.include_router(api_router, prefix=settings.API_V1_PREFIX)

    return application


app = create_app()
