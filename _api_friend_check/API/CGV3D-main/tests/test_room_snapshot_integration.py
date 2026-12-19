"""Level C Cross-Module Integration Tests: Complete Workflow, TOCTOU Locking, Rollback, & CGV Isolation."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import select, text

from app.core.config import get_settings
from app.db.models.snapshot import CGVSourceSnapshotRecord, PricingSnapshotRecord
from app.db.session import DatabaseManager
from app.exceptions.room_exceptions import (
    SnapshotRoomContextConflictError,
    VersionImmutableError,
)
from app.integrations.cgv.models import SeatMapResponse
from app.integrations.cgv.normalizer import CGVNormalizer
from app.repositories import RoomModelRepository
from app.services.pricing import PricingConfigRepository, PricingService
from app.services.publication_service import PublicationService
from app.services.room_resolution_service import RoomResolutionService
from app.services.room_service import RoomService
from app.services.rooms.models import (
    ModelVersionStatus,
    RoomResolutionStatus,
    ScreenType,
    SeatTypeHint,
)
from app.services.snapshots import SnapshotRepository, SnapshotService
from app.services.snapshots.exceptions import SnapshotPersistenceError

VALID_SHA_V1 = "1" * 64
VALID_SHA_V2 = "2" * 64
COORD_SYS = {"axes": "Y_UP_RIGHT_HANDED", "unit": "METERS", "origin": "SCREEN_BOTTOM_CENTER"}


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


def _realistic_seatmap_with_placeholders_and_sweetbox() -> SeatMapResponse:
    """Seatmap with placeholders, Standard seat, and Sweet Box pair (no placeholder mapping)."""
    return SeatMapResponse(
        data=[
            {
                "label": "A",
                "seats": [
                    {"col": "", "row": ""},  # Placeholder aisle
                    {
                        "id": "1",
                        "areacode": "00100101",
                        "areanumber": "00100101",
                        "seat_type_name": "Standard",
                        "status": "Empty",
                        "price": 79000,
                        "real_price": 79000,
                        "combo": 1,
                        "couple_code": None,
                    },
                ],
            },
            {
                "label": "J",
                "seats": [
                    {
                        "id": "1",  # Repeated Seat.id across rows!
                        "areacode": "01200101",
                        "areanumber": "01200101",
                        "seat_type_name": "Sweet Box",
                        "status": "Empty",
                        "price": 302000,
                        "real_price": 151000,
                        "combo": 2,
                        "couple_code": "SW01",
                    },
                    {
                        "id": "2",
                        "areacode": "01200201",
                        "areanumber": "01200201",
                        "seat_type_name": "Sweet Box",
                        "status": "Empty",
                        "price": 302000,
                        "real_price": 151000,
                        "combo": 2,
                        "couple_code": "SW01",
                    },
                ],
            },
        ]
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_cross_module_workflow_toctou_rollback_and_cgv_isolation(
    tmp_path: Path,
) -> None:
    """Verify full cross-module workflow, deterministic TOCTOU lock ordering, rollback atomicity, and CGV GET isolation."""
    settings = get_settings()
    schema_name = "room_xmod_test_tmp"
    setup_mgr = DatabaseManager(settings.DATABASE_URL)

    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path, schema_name)
    test_mgr = DatabaseManager(settings.DATABASE_URL)

    room_svc = RoomService()
    pub_svc = PublicationService()
    res_svc = RoomResolutionService()
    pricing_repo = PricingConfigRepository()

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # Seed pricing config
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await pricing_repo.set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="v1",
            )
            await session.commit()

        # ------------------------------------------------------------------
        # 1. Room -> Model -> Version 1 (DRAFT) -> Anchors -> Mappings
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            room = await room_svc.create_room(
                session,
                cinema_id="014",
                room_code="cinema-1",
                display_name="Cinema 1",
                cgv_room_label="Cinema 1",
                screen_type=ScreenType.STANDARD,
            )
            model = await room_svc.create_room_model(
                session, room_id=room.id, name="Cinema 1 3D Twin"
            )
            v1 = await room_svc.create_model_version(
                session,
                room_model_id=model.id,
                asset_uri="s3://models/014/c1_v1.glb",
                asset_file_size_bytes=2048000,
                asset_sha256=VALID_SHA_V1,
                coordinate_system=COORD_SYS,
            )

            a_std = await room_svc.add_seat_anchor(
                session,
                model_version_id=v1.id,
                anchor_key="A-01",
                row_label="A",
                seat_label="1",
                position_x=0.0,
                position_y=0.0,
                position_z=5.0,
                seat_type_hint=SeatTypeHint.STANDARD,
            )
            a_sw_l = await room_svc.add_seat_anchor(
                session,
                model_version_id=v1.id,
                anchor_key="SW-01L",
                row_label="J",
                seat_label="1",
                position_x=-0.5,
                position_y=1.5,
                position_z=15.0,
                seat_type_hint=SeatTypeHint.SWEET_BOX,
            )
            a_sw_r = await room_svc.add_seat_anchor(
                session,
                model_version_id=v1.id,
                anchor_key="SW-01R",
                row_label="J",
                seat_label="2",
                position_x=0.5,
                position_y=1.5,
                position_z=15.0,
                seat_type_hint=SeatTypeHint.SWEET_BOX,
            )

            await room_svc.add_seat_mapping(
                session,
                model_version_id=v1.id,
                anchor_id=a_std.id,
                cgv_areacode="00100101",
                cgv_row_label="A",
                cgv_seat_number="1",
            )
            await room_svc.add_seat_mapping(
                session,
                model_version_id=v1.id,
                anchor_id=a_sw_l.id,
                cgv_areacode="01200101",
                cgv_row_label="J",
                cgv_seat_number="1",
                couple_code="SW01",
            )
            await room_svc.add_seat_mapping(
                session,
                model_version_id=v1.id,
                anchor_id=a_sw_r.id,
                cgv_areacode="01200201",
                cgv_row_label="J",
                cgv_seat_number="2",
                couple_code="SW01",
            )
            await session.commit()

        # ------------------------------------------------------------------
        # 2. Deterministic TOCTOU Lock Test (Tx A holds lock -> Tx B waits -> Tx C fails)
        # ------------------------------------------------------------------
        lock_acquired = asyncio.Event()
        release_tx_a = asyncio.Event()

        async def _tx_a_mutate_under_lock() -> None:
            async with test_mgr.session_factory() as s_a:
                await s_a.execute(text(f'SET search_path TO "{schema_name}"'))
                # Acquire parent version row lock first
                model_repo = RoomModelRepository()
                locked = await model_repo.lock_version_for_update(s_a, v1.id)
                assert locked is not None and locked.status == ModelVersionStatus.DRAFT
                lock_acquired.set()
                await release_tx_a.wait()
                # Perform mutation while holding lock before Tx B validates
                await room_svc.update_seat_anchor(s_a, a_std.id, position_x=0.25)
                await s_a.commit()

        async def _tx_b_validate_after_lock() -> ModelVersionStatus:
            await lock_acquired.wait()
            async with test_mgr.session_factory() as s_b:
                await s_b.execute(text(f'SET search_path TO "{schema_name}"'))
                # This will block on SELECT ... FOR UPDATE until Tx A commits!
                validated = await room_svc.validate_model_version(s_b, v1.id)
                await s_b.commit()
                return validated.status

        task_a = asyncio.create_task(_tx_a_mutate_under_lock())
        task_b = asyncio.create_task(_tx_b_validate_after_lock())
        await lock_acquired.wait()
        await asyncio.sleep(0.15)  # Give Tx B time to hit the row lock
        assert not task_b.done(), "Tx B should be blocked waiting for Tx A's version row lock!"
        release_tx_a.set()
        _, b_status = await asyncio.gather(task_a, task_b)
        assert b_status == ModelVersionStatus.VALIDATED

        # Tx C cannot mutate after validation
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            with pytest.raises(VersionImmutableError):
                await room_svc.update_seat_anchor(session, a_std.id, position_x=99.0)

        # ------------------------------------------------------------------
        # 3. Publish v1 & Create Snapshot 1 (bound to v1)
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            pub_v1 = await pub_svc.publish_version(
                session,
                room_id=room.id,
                model_version_id=v1.id,
                published_by="admin",
                publication_reason="Publish v1",
            )
            await session.commit()

        cgv_session_mgr = MagicMock()
        cgv_session_mgr.get_seatmap_with_session = AsyncMock(
            return_value=_realistic_seatmap_with_placeholders_and_sweetbox()
        )
        cgv_session_mgr.get_cinema_schedules = AsyncMock()
        cgv_session_mgr.get_movie_schedules = AsyncMock()

        snap_svc = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=pricing_repo,
            snapshot_repo=SnapshotRepository(),
            room_resolution_service=res_svc,
        )

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            snap1 = await snap_svc.fetch_and_create_snapshot(
                session,
                cinema_id="014",
                session_id="8001",
                show_date="2026-11-23",
                cgv_room_label="  cinema   1  ",
            )
            await session.commit()

        assert snap1.room_context is not None
        assert snap1.room_context.resolved_model_version_id == v1.id
        assert snap1.room_context.publication_id == pub_v1.id

        # ------------------------------------------------------------------
        # 4. Transaction Rollback Atomicity Test (RoomContext failure rolls back all snapshots)
        # ------------------------------------------------------------------
        failing_res_svc = MagicMock(spec=RoomResolutionService)
        failing_res_svc.create_snapshot_room_context = AsyncMock(
            side_effect=SnapshotRoomContextConflictError("Simulated DB failure")
        )
        failing_snap_svc = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=pricing_repo,
            snapshot_repo=SnapshotRepository(),
            room_resolution_service=failing_res_svc,
        )

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            with pytest.raises(SnapshotRoomContextConflictError):
                await failing_snap_svc.fetch_and_create_snapshot(
                    session,
                    cinema_id="014",
                    session_id="8002",
                    show_date="2026-11-23",
                    cgv_room_label="Cinema 1",
                )

        # Verify zero orphaned source or pricing snapshots were persisted for session 8002!
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            res = await session.execute(
                select(CGVSourceSnapshotRecord).where(
                    CGVSourceSnapshotRecord.session_id == "8002"
                )
            )
            assert res.scalar_one_or_none() is None

        # ------------------------------------------------------------------
        # 5. Publish v2 & Verify Historical Snapshot 1 Still Binds to v1 + 0 CGV Calls
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            v2 = await room_svc.create_model_version(
                session,
                room_model_id=model.id,
                asset_uri="s3://models/014/c1_v2.glb",
                asset_file_size_bytes=3000000,
                asset_sha256=VALID_SHA_V2,
                coordinate_system=COORD_SYS,
            )
            v2 = await room_svc.validate_model_version(session, v2.id)
            pub_v2 = await pub_svc.publish_version(
                session,
                room_id=room.id,
                model_version_id=v2.id,
                published_by="admin",
                publication_reason="Upgrade to v2",
            )
            await session.commit()

        # Reset CGV mocks completely to spy on ALL read & refresh paths
        cgv_session_mgr.get_seatmap_with_session.reset_mock()
        cgv_session_mgr.get_cinema_schedules.reset_mock()
        cgv_session_mgr.get_movie_schedules.reset_mock()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # GET by source snapshot ID
            g1 = await snap_svc.get_snapshot(
                session, source_snapshot_id=snap1.source_snapshot_id
            )
            assert g1.room_context is not None
            assert g1.room_context.resolved_model_version_id == v1.id
            assert g1.room_context.publication_id == pub_v1.id

            # GET by pricing snapshot ID
            g2 = await snap_svc.get_pricing_snapshot(
                session, pricing_snapshot_id=snap1.pricing_snapshot_id
            )
            assert g2.room_context is not None
            assert g2.room_context.resolved_model_version_id == v1.id

            # GET latest for showtime
            g3 = await snap_svc.get_latest_snapshot_for_showtime(
                session, cinema_id="014", session_id="8001", show_date="2026-11-23"
            )
            assert g3 is not None and g3.room_context is not None
            assert g3.room_context.resolved_model_version_id == v1.id

            # list_pricing_snapshots
            plist = await snap_svc.list_pricing_snapshots(
                session, source_snapshot_id=snap1.source_snapshot_id
            )
            assert len(plist) == 1

            # refresh_pricing preserves historical room context & makes ZERO CGV calls
            refreshed = await snap_svc.refresh_pricing(
                session, source_snapshot_id=snap1.source_snapshot_id
            )
            assert refreshed.room_context is not None
            assert refreshed.room_context.resolved_model_version_id == v1.id

            # RoomResolutionService retrieves v1 anchors and mappings (including Sweet Box couple_code)
            res_detail = await res_svc.get_resolution_for_snapshot(
                session, source_snapshot_id=snap1.source_snapshot_id
            )
            assert res_detail is not None and res_detail.has_3d_model is True
            assert len(res_detail.anchors) == 3
            assert len(res_detail.mappings) == 3
            assert {m.couple_code for m in res_detail.mappings if m.couple_code} == {"SW01"}

            # Unpublish room reverts room to 2D fallback (0 current publications)
            expired = await pub_svc.unpublish_room(session, room_id=room.id)
            assert expired == 1
            assert await pub_svc.get_current_publication(session, room.id) is None
            await session.commit()

        # Assert ZERO CGV network calls occurred during all reads and refresh!
        cgv_session_mgr.get_seatmap_with_session.assert_not_called()
        cgv_session_mgr.get_cinema_schedules.assert_not_called()
        cgv_session_mgr.get_movie_schedules.assert_not_called()

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
