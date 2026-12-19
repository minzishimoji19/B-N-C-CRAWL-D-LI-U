"""Unit and PostgreSQL/Alembic integration tests for Sprint 1A.2."""

import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.config import Settings, get_settings
from app.db import Base, DatabaseManager, get_db
from app.main import create_app


def make_test_settings(**overrides) -> Settings:
    """Create isolated Settings without reading local .env secrets."""
    defaults = {
        "APP_NAME": "CGV 3D Test API",
        "APP_ENV": "test",
        "DEBUG": False,
        "API_V1_PREFIX": "/api/v1",
        "DATABASE_URL": "postgresql+asyncpg://testuser:testpass@localhost:5432/cgv3d_test",
        "CORS_ORIGINS": "http://localhost:5173",
        "LOG_LEVEL": "INFO",
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


# ---------------------------------------------------------------------------
# Unit tests (no live PostgreSQL required)
# ---------------------------------------------------------------------------


def test_database_url_parsing_and_validation() -> None:
    """Settings validates postgresql+asyncpg URLs and rejects invalid ones safely."""
    valid = make_test_settings()
    parsed = make_url(valid.DATABASE_URL)
    assert parsed.drivername == "postgresql+asyncpg"
    assert parsed.database == "cgv3d_test"

    with pytest.raises(ValueError, match="postgresql\\+asyncpg"):
        make_test_settings(DATABASE_URL="sqlite+aiosqlite:///./test.db")

    with pytest.raises(ValueError, match="postgresql\\+asyncpg"):
        make_test_settings(DATABASE_URL="postgresql://user:pass@localhost:5432/db")

    with pytest.raises(ValueError, match="%40") as exc_info:
        make_test_settings(
            DATABASE_URL="postgresql+asyncpg://cgv_app:secret@123@localhost:5432/cgv_booking_dev"
        )
    assert "secret@123" not in str(exc_info.value)

    with pytest.raises(ValueError, match="empty"):
        make_test_settings(DATABASE_URL="   ")


def test_async_engine_pool_configuration() -> None:
    """DatabaseManager configures AsyncEngine with explicit pool defaults."""
    manager = DatabaseManager(
        "postgresql+asyncpg://testuser:testpass@localhost:5432/cgv3d_test"
    )
    assert isinstance(manager.engine, AsyncEngine)
    pool = manager.engine.sync_engine.pool
    assert pool.size() == 5
    assert pool._max_overflow == 10
    assert pool._pre_ping is True


@pytest.mark.asyncio
async def test_get_db_rolls_back_and_closes_on_exception() -> None:
    """get_db rolls back and closes the AsyncSession if the request fails."""
    mock_session = AsyncMock(spec=AsyncSession)
    mock_cm = AsyncMock()
    mock_cm.__aenter__.return_value = mock_session
    mock_cm.__aexit__.return_value = False

    mock_request = SimpleNamespace(
        app=SimpleNamespace(
            state=SimpleNamespace(
                db=SimpleNamespace(session_factory=MagicMock(return_value=mock_cm))
            )
        )
    )

    gen = get_db(mock_request)
    yielded = await anext(gen)
    assert yielded is mock_session

    with pytest.raises(RuntimeError, match="boom"):
        await gen.athrow(RuntimeError("boom"))

    mock_session.rollback.assert_awaited_once()
    mock_cm.__aexit__.assert_awaited_once()


def test_db_health_endpoint_unit_success_and_failure() -> None:
    """GET /api/v1/health/db returns 200 on success and sanitized 503 on failure."""
    settings = make_test_settings()
    app = create_app(custom_settings=settings)

    with TestClient(app) as client:
        # Mock healthy connection
        app.state.db.check_connection = AsyncMock(return_value=None)
        ok_resp = client.get("/api/v1/health/db")
        assert ok_resp.status_code == 200
        assert ok_resp.json() == {"status": "ok", "database": "connected"}

        # Mock failed connection with sensitive exception text
        app.state.db.check_connection = AsyncMock(
            side_effect=SQLAlchemyError("password authentication failed for secretpw")
        )
        err_resp = client.get("/api/v1/health/db")
        assert err_resp.status_code == 503
        assert err_resp.json() == {
            "status": "error",
            "database": "unavailable",
            "detail": "Database connection check failed.",
        }
        assert "secretpw" not in err_resp.text
        assert "SQLAlchemyError" not in err_resp.text

        # Lightweight /health remains independent of DB
        original_db = app.state.db
        app.state.db = None
        try:
            root_resp = client.get("/health")
            assert root_resp.status_code == 200
        finally:
            app.state.db = original_db


def test_alembic_configuration_and_metadata_discovery() -> None:
    """alembic.ini has no hardcoded credentials and discovers Base.metadata."""
    repo_root = Path(__file__).resolve().parent.parent
    alembic_ini = repo_root / "alembic.ini"
    assert alembic_ini.is_file()

    cfg = Config(str(alembic_ini))
    assert not cfg.get_main_option("sqlalchemy.url")

    script = ScriptDirectory.from_config(cfg)
    assert Path(script.dir).name == "alembic"
    assert Base.metadata is not None


# ---------------------------------------------------------------------------
# Integration tests (require live PostgreSQL 19.0 configured in .env)
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.asyncio
async def test_live_postgresql_connection_select_1_and_cleanup() -> None:
    """Verify real PostgreSQL connection, SELECT 1, and session cleanup."""
    settings = get_settings()
    manager = DatabaseManager(settings.DATABASE_URL)
    try:
        await manager.check_connection()

        mock_request = SimpleNamespace(
            app=SimpleNamespace(state=SimpleNamespace(db=manager))
        )
        gen = get_db(mock_request)
        session = await anext(gen)
        result = await session.execute(text("SELECT 1"))
        assert result.scalar_one() == 1
        await gen.aclose()
    finally:
        await manager.dispose()


@pytest.mark.integration
def test_live_db_health_endpoint() -> None:
    """Verify GET /api/v1/health/db against the live PostgreSQL database."""
    app = create_app()
    with TestClient(app) as client:
        root_resp = client.get("/health")
        v1_resp = client.get("/api/v1/health")
        db_resp = client.get("/api/v1/health/db")

    assert root_resp.status_code == 200
    assert v1_resp.status_code == 200
    assert db_resp.status_code == 200
    assert db_resp.json() == {"status": "ok", "database": "connected"}


@pytest.mark.integration
@pytest.mark.asyncio
async def test_alembic_upgrade_and_downgrade_in_isolated_schema(tmp_path: Path) -> None:
    """Verify Alembic upgrade/downgrade in a temporary isolated PostgreSQL schema."""
    settings = get_settings()
    schema_name = "alembic_test_tmp"
    manager = DatabaseManager(settings.DATABASE_URL)

    try:
        async with manager.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await manager.dispose()

    # Build an isolated Alembic script directory in tmp_path
    versions_dir = tmp_path / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    repo_root = Path(__file__).resolve().parent.parent
    (tmp_path / "script.py.mako").write_text(
        (repo_root / "alembic" / "script.py.mako").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    env_py = tmp_path / "env.py"
    env_py.write_text(
        f'''import asyncio
from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_engine_from_config
from app.core.config import get_settings

config = context.config

def do_run(connection):
    connection.execute(text('SET search_path TO "{schema_name}"'))
    context.configure(
        connection=connection,
        target_metadata=None,
        version_table_schema="{schema_name}",
    )
    with context.begin_transaction():
        context.run_migrations()

async def run_async():
    section = config.get_section(config.config_ini_section, {{}})
    section["sqlalchemy.url"] = get_settings().DATABASE_URL
    connectable = async_engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run)
        await connection.commit()
    await connectable.dispose()

asyncio.run(run_async())
''',
        encoding="utf-8",
    )

    migration_file = versions_dir / "0001_tmp_probe.py"
    migration_file.write_text(
        '''"""temp probe"""
from alembic import op
import sqlalchemy as sa

revision = "0001_tmp_probe"
down_revision = None
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.create_table(
        "tmp_probe",
        sa.Column("id", sa.Integer(), primary_key=True),
        schema="alembic_test_tmp",
    )

def downgrade() -> None:
    op.drop_table("tmp_probe", schema="alembic_test_tmp")
''',
        encoding="utf-8",
    )

    cfg = Config()
    cfg.set_main_option("script_location", str(tmp_path))

    try:
        await asyncio.to_thread(command.upgrade, cfg, "head")

        # Confirm table exists in isolated schema
        verify_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with verify_mgr.engine.connect() as conn:
                res = await conn.execute(
                    text(
                        "SELECT to_regclass('alembic_test_tmp.tmp_probe')"
                    )
                )
                assert res.scalar_one() is not None
        finally:
            await verify_mgr.dispose()

        await asyncio.to_thread(command.downgrade, cfg, "base")

        # Confirm table removed after downgrade
        verify_mgr2 = DatabaseManager(settings.DATABASE_URL)
        try:
            async with verify_mgr2.engine.connect() as conn:
                res = await conn.execute(
                    text(
                        "SELECT to_regclass('alembic_test_tmp.tmp_probe')"
                    )
                )
                assert res.scalar_one() is None
        finally:
            await verify_mgr2.dispose()
    finally:
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
