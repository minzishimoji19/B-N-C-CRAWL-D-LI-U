"""Tests for Sprint 1A.1 backend foundation."""

from collections.abc import AsyncGenerator
import importlib
from unittest.mock import MagicMock

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession
from sqlalchemy.orm import DeclarativeBase

from app.core.config import Settings
from app.db import Base, DatabaseManager, get_db
from app.main import create_app


def make_test_settings(**overrides) -> Settings:
    """Create isolated Settings without reading local .env secrets."""
    defaults = {
        "APP_NAME": "CGV 3D Test API",
        "APP_ENV": "test",
        "DEBUG": False,
        "API_V1_PREFIX": "/api/v1",
        "DATABASE_URL": "postgresql+asyncpg://testuser:testpass@db.internal:5432/cgv3d_test",
        "CORS_ORIGINS": "http://localhost:5173,http://127.0.0.1:5173",
        "ADMIN_API_KEY": "test-operator-admin-api-key-2026",
        "LOG_LEVEL": "INFO",
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


def test_app_initialization_and_health_endpoints() -> None:
    """FastAPI app initializes cleanly and exposes /health and /api/v1/health."""
    settings = make_test_settings()
    app = create_app(custom_settings=settings)

    with TestClient(app) as client:
        root_resp = client.get("/health")
        v1_resp = client.get("/api/v1/health")

    assert root_resp.status_code == 200
    assert v1_resp.status_code == 200

    expected = {
        "status": "ok",
        "app": "CGV 3D Test API",
        "environment": "test",
    }
    assert root_resp.json() == expected
    assert v1_resp.json() == expected

    # Ensure no credentials or DB URLs leak in health payloads
    serialized = root_resp.text
    assert "testpass" not in serialized
    assert "postgresql" not in serialized


def test_api_router_registration_with_custom_prefix() -> None:
    """Versioned API router honors API_V1_PREFIX setting."""
    settings = make_test_settings(API_V1_PREFIX="api/v2/")
    assert settings.API_V1_PREFIX == "/api/v2"

    app = create_app(custom_settings=settings)
    with TestClient(app) as client:
        resp = client.get("/api/v2/health")

    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_configuration_loading_and_cors_parsing() -> None:
    """Settings parses comma-separated and JSON array CORS origins cleanly."""
    csv_settings = make_test_settings(
        CORS_ORIGINS="https://example.com, https://admin.example.com"
    )
    assert csv_settings.cors_origins_list == [
        "https://example.com",
        "https://admin.example.com",
    ]

    json_settings = make_test_settings(
        CORS_ORIGINS='["https://one.example.com", "https://two.example.com"]'
    )
    assert json_settings.cors_origins_list == [
        "https://one.example.com",
        "https://two.example.com",
    ]


def test_production_configuration_validation() -> None:
    """Production mode rejects debug mode, default local DB URLs, and wildcard CORS."""
    with pytest.raises(ValueError, match="DEBUG must be False"):
        make_test_settings(
            APP_ENV="production",
            DEBUG=True,
            DATABASE_URL="postgresql+asyncpg://prod:secret@prod-db.internal:5432/cgv3d",
            CORS_ORIGINS="https://cgv3d.example.com",
        )

    with pytest.raises(ValueError, match="DATABASE_URL"):
        make_test_settings(
            APP_ENV="production",
            DEBUG=False,
            DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/cgv3d",
            CORS_ORIGINS="https://cgv3d.example.com",
        )

    with pytest.raises(ValueError, match="CORS_ORIGINS"):
        make_test_settings(
            APP_ENV="production",
            DEBUG=False,
            DATABASE_URL="postgresql+asyncpg://prod:secret@prod-db.internal:5432/cgv3d",
            CORS_ORIGINS="*",
        )

    valid_prod = make_test_settings(
        APP_ENV="production",
        DEBUG=False,
        DATABASE_URL="postgresql+asyncpg://prod:secret@prod-db.internal:5432/cgv3d",
        CORS_ORIGINS="https://cgv3d.example.com",
    )
    assert valid_prod.APP_ENV == "production"


@pytest.mark.asyncio
async def test_database_foundation_structure_without_live_db() -> None:
    """SQLAlchemy async base, DatabaseManager, and get_db dependency work without live DB."""
    assert issubclass(Base, DeclarativeBase)

    manager = DatabaseManager(
        "postgresql+asyncpg://testuser:testpass@localhost:5432/cgv3d_test"
    )
    assert isinstance(manager.engine, AsyncEngine)

    mock_request = MagicMock()
    mock_request.app.state.db = manager

    gen = get_db(mock_request)
    assert isinstance(gen, AsyncGenerator)

    session = await anext(gen)
    assert isinstance(session, AsyncSession)

    await gen.aclose()
    await manager.dispose()


def test_cgv_mcp_package_preserved_and_non_blocking() -> None:
    """Existing cgv_mcp package imports cleanly without auto-starting MCP server."""
    pkg = importlib.import_module("cgv_mcp")
    srv = importlib.import_module("cgv_mcp.server")
    models = importlib.import_module("cgv_mcp.models")

    assert pkg is not None
    assert hasattr(srv, "get_cinema_list")
    assert hasattr(srv, "get_movie_list")
    assert hasattr(srv, "get_seatmap")
    assert hasattr(srv, "generate_signature")
    assert hasattr(models, "SeatMapResponse")
