"""Unit and PostgreSQL integration/concurrency tests for Sprint 1B.2.4 RoomAssetService."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import struct
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.ext.asyncio import AsyncSession

from app.assets import (
    AssetCommitAmbiguousError,
    AssetPromotionError,
    AssetValidationFailedError,
    ReconciliationAction,
    RoomAssetService,
)
from app.core.config import get_settings
from app.db.session import DatabaseManager
from app.exceptions.room_exceptions import RoomModelNotFoundError, RoomPersistenceError
from app.services.publication_service import PublicationService
from app.services.room_service import RoomService
from app.services.rooms.models import ModelVersionStatus, ScreenType, SeatTypeHint
from app.storage import (
    AssetAlreadyExistsError,
    AssetScope,
    LocalStorageProvider,
    PermanentKey,
    StorageIOError,
    build_permanent_key,
    build_staging_key,
)
from app.validation import GLBValidator
from app.validation.glb_validator import (
    CHUNK_TYPE_BIN,
    CHUNK_TYPE_JSON,
    GLB_MAGIC,
    GLB_VERSION_2,
)

COORD_SYS = {
    "axes": "Y_UP_RIGHT_HANDED",
    "unit": "METERS",
    "origin": "SCREEN_BOTTOM_CENTER",
}


def _build_valid_glb(tag: str = "v1") -> bytes:
    """Create a valid minimal GLB 2.0 binary with JSON + BIN chunks."""
    bin_raw = f"BIN_DATA_{tag}".encode("utf-8")
    bin_pad = bin_raw + (b"\x00" * ((4 - len(bin_raw) % 4) % 4))
    manifest = {
        "asset": {"version": "2.0", "generator": f"test-{tag}"},
        "buffers": [{"byteLength": len(bin_raw)}],
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "RoomRoot"}],
    }
    json_raw = json.dumps(manifest).encode("utf-8")
    json_pad = json_raw + (b" " * ((4 - len(json_raw) % 4) % 4))
    body = (
        struct.pack("<II", len(json_pad), CHUNK_TYPE_JSON)
        + json_pad
        + struct.pack("<II", len(bin_pad), CHUNK_TYPE_BIN)
        + bin_pad
    )
    return struct.pack("<III", GLB_MAGIC, GLB_VERSION_2, 12 + len(body)) + body


async def _stream_bytes(data: bytes, chunk_size: int = 1024) -> AsyncIterator[bytes]:
    for i in range(0, len(data), chunk_size):
        yield data[i : i + chunk_size]


def _prepare_alembic_config(tmp_path: Path, schema_name: str) -> Config:
    """Create an isolated Alembic config executing real project migrations inside schema_name."""
    repo_root = Path(__file__).resolve().parent.parent
    versions_src = repo_root / "alembic" / "versions"
    versions_dst = tmp_path / "versions"
    versions_dst.mkdir(parents=True, exist_ok=True)
    for mig in versions_src.glob("*.py"):
        (versions_dst / mig.name).write_text(
            mig.read_text(encoding="utf-8"), encoding="utf-8"
        )

    (tmp_path / "script.py.mako").write_text(
        (repo_root / "alembic" / "script.py.mako").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    (tmp_path / "env.py").write_text(
        f'''import asyncio
from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_engine_from_config
from app.core.config import get_settings
from app.db.base import Base
import app.db.models

config = context.config

def do_run(connection):
    connection.execute(text('SET search_path TO "{schema_name}"'))
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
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

    cfg = Config()
    cfg.set_main_option("script_location", str(tmp_path))
    return cfg


@pytest.fixture
async def isolated_pg_schema(tmp_path: Path):
    """Provision an isolated PostgreSQL schema migrated to head and drop it on teardown."""
    schema_name = f"test_asset_svc_{uuid4().hex[:10]}"
    settings = get_settings()
    db_mgr = DatabaseManager(settings.DATABASE_URL)

    async with db_mgr.session_factory() as admin_session:
        await admin_session.execute(text(f'CREATE SCHEMA "{schema_name}"'))
        await admin_session.commit()

    alembic_dir = tmp_path / "alembic_tmp"
    alembic_dir.mkdir(exist_ok=True)
    cfg = _prepare_alembic_config(alembic_dir, schema_name)
    await asyncio.to_thread(command.upgrade, cfg, "head")

    @asynccontextmanager
    async def _scoped_session() -> AsyncIterator[AsyncSession]:
        async with db_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            yield session

    try:
        yield _scoped_session
    finally:
        async with db_mgr.session_factory() as admin_session:
            await admin_session.execute(
                text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
            )
            await admin_session.commit()
        await db_mgr.dispose()


async def _create_room_and_model(
    session: AsyncSession,
    *,
    cinema_id: str = "006",
    room_code: str = "SCREEN_01",
    label: str = "Cinema 1",
):
    room_service = RoomService()
    room = await room_service.create_room(
        session,
        cinema_id=cinema_id,
        room_code=room_code,
        display_name=f"Room {room_code}",
        cgv_room_label=label,
        screen_type=ScreenType.STANDARD,
        total_physical_seats=100,
    )
    model = await room_service.create_room_model(
        session,
        room_id=room.id,
        name=f"3D Twin {room_code}",
    )
    return room, model


@pytest.mark.integration
async def test_upload_lifecycle_stage_validate_promote_persist(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Normal lifecycle: stage -> validate -> lock -> promote -> persist -> inspect."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(storage_provider=storage, glb_validator=GLBValidator())
    glb = _build_valid_glb("normal")

    async with isolated_pg_schema() as session:
        room, model = await _create_room_and_model(session)

    async with isolated_pg_schema() as session:
        result = await service.upload_room_model_asset(
            session,
            room_model_id=model.id,
            stream=_stream_bytes(glb),
            coordinate_system=COORD_SYS,
            geometry_metadata={"author": "test"},
        )

    assert result.version.version_number == 1
    assert result.version.status == ModelVersionStatus.DRAFT
    assert result.version.room_id == room.id
    assert result.version.asset_uri == "models/006/SCREEN_01/v1/model.glb"
    assert result.version.asset_sha256 == hashlib.sha256(glb).hexdigest()
    assert result.version.asset_file_size_bytes == len(glb)
    assert result.staging_cleaned is True
    assert result.validation.valid is True
    # Ensure no local filesystem path is leaked in permanent_key
    assert str(tmp_path) not in result.permanent_key

    # Inspect persisted version against physical storage
    async with isolated_pg_schema() as session:
        inspection = await service.inspect_version_asset(session, result.version.id)
    assert inspection.exists_in_storage is True
    assert inspection.integrity_matches is True
    assert inspection.storage_sha256 == hashlib.sha256(glb).hexdigest()


@pytest.mark.integration
async def test_invalid_glb_rejected_and_staging_cleaned(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Invalid GLB raises AssetValidationFailedError and discards staging file."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(storage_provider=storage)

    async with isolated_pg_schema() as session:
        _, model = await _create_room_and_model(session)

    async with isolated_pg_schema() as session:
        with pytest.raises(AssetValidationFailedError) as exc_info:
            await service.upload_room_model_asset(
                session,
                room_model_id=model.id,
                stream=_stream_bytes(b"NOT_A_GLB_AT_ALL_1234567890"),
                coordinate_system=COORD_SYS,
            )

    assert exc_info.value.validation_result.valid is False
    assert await storage.list_keys(AssetScope.STAGED) == []
    assert await storage.list_keys(AssetScope.PERMANENT) == []


@pytest.mark.integration
async def test_missing_room_model_cleans_staging(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Uploading for a non-existent RoomModel raises RoomModelNotFoundError and cleans staging."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(storage_provider=storage)

    async with isolated_pg_schema() as session:
        with pytest.raises(RoomModelNotFoundError):
            await service.upload_room_model_asset(
                session,
                room_model_id=uuid4(),
                stream=_stream_bytes(_build_valid_glb("missing-model")),
                coordinate_system=COORD_SYS,
            )

    assert await storage.list_keys(AssetScope.STAGED) == []
    assert await storage.list_keys(AssetScope.PERMANENT) == []


@pytest.mark.integration
async def test_storage_promotion_failure_rolls_back_and_cleans_staging(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Storage promotion error rolls back DB cleanly and discards staging."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(storage_provider=storage)

    async with isolated_pg_schema() as session:
        _, model = await _create_room_and_model(session)

    with patch.object(storage, "promote", side_effect=StorageIOError("disk full")):
        async with isolated_pg_schema() as session:
            with pytest.raises(AssetPromotionError):
                await service.upload_room_model_asset(
                    session,
                    room_model_id=model.id,
                    stream=_stream_bytes(_build_valid_glb("promo-fail")),
                    coordinate_system=COORD_SYS,
                )

    assert await storage.list_keys(AssetScope.STAGED) == []
    assert await storage.list_keys(AssetScope.PERMANENT) == []


@pytest.mark.integration
async def test_confirmed_pre_commit_db_failure_quarantines_promoted_asset(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Confirmed DB error during create_version rolls back and quarantines promoted file."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(storage_provider=storage)

    async with isolated_pg_schema() as session:
        _, model = await _create_room_and_model(session)

    with patch.object(
        service._model_repo,
        "create_version",
        side_effect=IntegrityError("INSERT", {}, Exception("constraint")),
    ):
        async with isolated_pg_schema() as session:
            with pytest.raises(RoomPersistenceError):
                await service.upload_room_model_asset(
                    session,
                    room_model_id=model.id,
                    stream=_stream_bytes(_build_valid_glb("db-fail")),
                    coordinate_system=COORD_SYS,
                )

    assert await storage.list_keys(AssetScope.STAGED) == []
    assert await storage.list_keys(AssetScope.PERMANENT) == []
    quarantine_root = tmp_path / "storage" / "quarantine"
    assert quarantine_root.exists()
    assert len(list(quarantine_root.rglob("*.glb"))) == 1


@pytest.mark.integration
async def test_ambiguous_commit_preserves_asset_and_recovers_when_committed(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Ambiguous commit error NEVER deletes permanent asset; recovers if DB committed."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(storage_provider=storage)

    async with isolated_pg_schema() as session:
        _, model = await _create_room_and_model(session)

    # Case 1: Commit raises error and DB did NOT commit -> asset preserved, raises AssetCommitAmbiguousError
    async with isolated_pg_schema() as session:
        with patch.object(
            session,
            "commit",
            side_effect=OperationalError("COMMIT", {}, Exception("connection lost")),
        ):
            with pytest.raises(AssetCommitAmbiguousError) as exc_info:
                await service.upload_room_model_asset(
                    session,
                    room_model_id=model.id,
                    stream=_stream_bytes(_build_valid_glb("ambig-lost")),
                    coordinate_system=COORD_SYS,
                    verify_session_factory=isolated_pg_schema,
                )
        await session.rollback()

    preserved_key = PermanentKey(exc_info.value.permanent_key)
    assert await storage.exists(preserved_key) is True

    # Case 2: Commit actually succeeded on DB before ack lost -> fresh session recovers cleanly
    async with isolated_pg_schema() as session:
        # First quarantine the uncommitted v1 so v1 key is free for Case 2
        await storage.quarantine_asset(preserved_key, reason="test_cleanup")

    async with isolated_pg_schema() as session:
        real_commit = session.commit

        async def _commit_then_drop() -> None:
            await real_commit()
            raise OperationalError("COMMIT", {}, Exception("ack lost after commit"))

        with patch.object(session, "commit", side_effect=_commit_then_drop):
            recovered = await service.upload_room_model_asset(
                session,
                room_model_id=model.id,
                stream=_stream_bytes(_build_valid_glb("ambig-recovered")),
                coordinate_system=COORD_SYS,
                verify_session_factory=isolated_pg_schema,
            )

    assert recovered.version.version_number == 1
    assert await storage.exists(PermanentKey(recovered.permanent_key)) is True


@pytest.mark.integration
async def test_staging_cleanup_failure_does_not_fail_committed_upload(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Failure to discard staging file after DB commit returns warning without failing upload."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(storage_provider=storage)

    async with isolated_pg_schema() as session:
        _, model = await _create_room_and_model(session)

    with patch.object(storage, "discard_staged", side_effect=StorageIOError("locked")):
        async with isolated_pg_schema() as session:
            result = await service.upload_room_model_asset(
                session,
                room_model_id=model.id,
                stream=_stream_bytes(_build_valid_glb("clean-warn")),
                coordinate_system=COORD_SYS,
            )

    assert result.version.version_number == 1
    assert result.staging_cleaned is False
    assert len(result.warnings) == 1


@pytest.mark.integration
async def test_reconciliation_orphans_grace_period_missing_assets_and_idempotency(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Reconciler cleans expired staging, respects grace period, quarantines orphans, detects missing assets."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(
        storage_provider=storage,
        staging_ttl_seconds=60,
        permanent_orphan_grace_seconds=120,
    )

    async with isolated_pg_schema() as session:
        room, model = await _create_room_and_model(session)

    # 1. Valid committed v1
    async with isolated_pg_schema() as session:
        res_v1 = await service.upload_room_model_asset(
            session,
            room_model_id=model.id,
            stream=_stream_bytes(_build_valid_glb("valid-v1")),
            coordinate_system=COORD_SYS,
        )

    # 2. Unreferenced permanent orphan v2 (placed directly via storage provider)
    orphan_stg = build_staging_key("orphan_stg_001")
    orphan_perm = build_permanent_key("006", "SCREEN_01", 2)
    await storage.stage_stream(orphan_stg, _stream_bytes(_build_valid_glb("orphan-v2")))
    await storage.promote(orphan_stg, orphan_perm)
    await storage.discard_staged(orphan_stg)

    # 3. Abandoned staging file
    stale_stg = build_staging_key("abandoned_stg_01")
    await storage.stage_stream(stale_stg, _stream_bytes(b"incomplete"))

    # Run reconciler immediately (within TTL and grace period -> both preserved)
    async with isolated_pg_schema() as session:
        report_now = await service.reconcile_room_assets(session, room_id=room.id)
    assert any(
        i.key == str(orphan_perm)
        and i.action == ReconciliationAction.PRESERVED_WITHIN_GRACE_PERIOD
        for i in report_now.items
    )
    assert await storage.exists(orphan_perm) is True
    assert await storage.exists(stale_stg) is True

    # Run reconciler with simulated future clock (+10 minutes -> expired staging discarded, orphan quarantined, v1 preserved)
    future_time = datetime.now(timezone.utc) + timedelta(minutes=10)
    async with isolated_pg_schema() as session:
        report_future = await service.reconcile_room_assets(
            session, room_id=room.id, now=future_time
        )

    assert any(
        i.key == str(stale_stg)
        and i.action == ReconciliationAction.DISCARDED_EXPIRED_STAGING
        for i in report_future.items
    )
    assert any(
        i.key == str(orphan_perm)
        and i.action == ReconciliationAction.QUARANTINED_ORPHAN_PERMANENT
        for i in report_future.items
    )
    assert any(
        i.key == res_v1.permanent_key
        and i.action == ReconciliationAction.PRESERVED_REFERENCED_PERMANENT
        for i in report_future.items
    )
    assert await storage.exists(orphan_perm) is False
    assert await storage.exists(PermanentKey(res_v1.permanent_key)) is True

    # Re-run reconciler (idempotency check)
    async with isolated_pg_schema() as session:
        report_repeat = await service.reconcile_room_assets(
            session, room_id=room.id, now=future_time
        )
    assert not any(
        i.action == ReconciliationAction.QUARANTINED_ORPHAN_PERMANENT
        for i in report_repeat.items
    )

    # Remove v1 from storage externally to verify missing-asset detection
    await storage.quarantine_asset(PermanentKey(res_v1.permanent_key), reason="sim_loss")
    async with isolated_pg_schema() as session:
        report_missing = await service.reconcile_room_assets(
            session, room_id=room.id, now=future_time
        )
    assert any(
        i.key == res_v1.permanent_key
        and i.action == ReconciliationAction.DETECTED_MISSING_PERMANENT_ASSET
        for i in report_missing.items
    )


@pytest.mark.integration
async def test_reconciliation_fails_closed_when_db_unavailable(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """If PostgreSQL is unreachable during reconciliation, fail closed and preserve assets."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(
        storage_provider=storage,
        permanent_orphan_grace_seconds=0,
    )
    stg = build_staging_key("db_down_stg_001")
    perm = build_permanent_key("006", "SCREEN_01", 1)
    await storage.stage_stream(stg, _stream_bytes(_build_valid_glb("db-down")))
    await storage.promote(stg, perm)
    await storage.discard_staged(stg)

    broken_session = AsyncMock(spec=AsyncSession)
    broken_session.in_transaction.return_value = False
    broken_session.begin = AsyncMock(
        side_effect=OperationalError("BEGIN", {}, Exception("db down"))
    )
    broken_session.execute = AsyncMock(
        side_effect=OperationalError("SELECT", {}, Exception("db down"))
    )

    report = await service.reconcile_room_assets(broken_session)
    assert any(
        i.action == ReconciliationAction.SKIPPED_DB_UNAVAILABLE for i in report.items
    )
    assert await storage.exists(perm) is True


@pytest.mark.integration
async def test_concurrent_uploads_serialized_by_postgres_room_lock(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Two concurrent uploads on independent PG sessions serialize cleanly into v1 and v2."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(storage_provider=storage)

    async with isolated_pg_schema() as session:
        _, model = await _create_room_and_model(session)

    async def _run_upload(tag: str):
        async with isolated_pg_schema() as session:
            return await service.upload_room_model_asset(
                session,
                room_model_id=model.id,
                stream=_stream_bytes(_build_valid_glb(tag)),
                coordinate_system=COORD_SYS,
            )

    res_a, res_b = await asyncio.gather(_run_upload("conc-a"), _run_upload("conc-b"))
    versions = sorted([res_a.version.version_number, res_b.version.version_number])
    assert versions == [1, 2]
    assert res_a.permanent_key != res_b.permanent_key
    assert await storage.exists(PermanentKey(res_a.permanent_key)) is True
    assert await storage.exists(PermanentKey(res_b.permanent_key)) is True


@pytest.mark.integration
async def test_upload_racing_with_reconciler_preserves_committed_asset(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Reconciler blocks on PostgreSQL room row lock during in-flight upload and never quarantines committed asset."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    # Grace period 0 to maximize race pressure if locking were broken!
    service = RoomAssetService(
        storage_provider=storage,
        permanent_orphan_grace_seconds=0,
    )

    async with isolated_pg_schema() as session:
        room, model = await _create_room_and_model(session)

    promoted_event = asyncio.Event()
    allow_commit_event = asyncio.Event()
    real_promote = storage.promote

    async def _slow_promote(stg_key, perm_key, **kwargs):
        meta = await real_promote(stg_key, perm_key, **kwargs)
        promoted_event.set()
        await allow_commit_event.wait()
        return meta

    async def _uploader():
        async with isolated_pg_schema() as session:
            with patch.object(storage, "promote", side_effect=_slow_promote):
                return await service.upload_room_model_asset(
                    session,
                    room_model_id=model.id,
                    stream=_stream_bytes(_build_valid_glb("race-v1")),
                    coordinate_system=COORD_SYS,
                )

    async def _reconciler():
        # Wait until uploader has promoted permanent file on disk BEFORE committing DB tx
        await promoted_event.wait()
        async with isolated_pg_schema() as session:
            return await service.reconcile_room_assets(session, room_id=room.id)

    uploader_task = asyncio.create_task(_uploader())
    reconciler_task = asyncio.create_task(_reconciler())

    # Give reconciler time to hit the PostgreSQL row lock
    await asyncio.sleep(0.2)
    assert not reconciler_task.done(), "Reconciler must block on parent cinema_rooms row lock!"

    allow_commit_event.set()
    upload_res, recon_report = await asyncio.gather(uploader_task, reconciler_task)

    assert upload_res.version.version_number == 1
    assert await storage.exists(PermanentKey(upload_res.permanent_key)) is True
    assert not any(
        i.action == ReconciliationAction.QUARANTINED_ORPHAN_PERMANENT
        for i in recon_report.items
    )


@pytest.mark.integration
async def test_two_concurrent_reconcilers_on_same_orphan_are_idempotent(
    isolated_pg_schema, tmp_path: Path
) -> None:
    """Two concurrent reconciler workers targeting the same orphan succeed cleanly without errors."""
    storage = LocalStorageProvider(root_dir=tmp_path / "storage")
    service = RoomAssetService(
        storage_provider=storage,
        permanent_orphan_grace_seconds=0,
    )

    async with isolated_pg_schema() as session:
        room, _ = await _create_room_and_model(session)

    stg = build_staging_key("dual_recon_stg_1")
    orphan_perm = build_permanent_key("006", "SCREEN_01", 1)
    await storage.stage_stream(stg, _stream_bytes(_build_valid_glb("dual-orphan")))
    await storage.promote(stg, orphan_perm)
    await storage.discard_staged(stg)

    async def _run_recon():
        async with isolated_pg_schema() as session:
            return await service.reconcile_room_assets(session, room_id=room.id)

    r1, r2 = await asyncio.gather(_run_recon(), _run_recon())
    quarantined_count = sum(
        1
        for rep in (r1, r2)
        for item in rep.items
        if item.action == ReconciliationAction.QUARANTINED_ORPHAN_PERMANENT
    )
    assert quarantined_count == 1
    assert await storage.exists(orphan_perm) is False
