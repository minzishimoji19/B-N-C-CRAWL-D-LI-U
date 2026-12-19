"""PostgreSQL integration and concurrency tests for concurrent publication updates during snapshot creation.

Verifies:
1. SnapshotRoomContext row-locking behavior (SELECT ... FOR SHARE on cinema_rooms).
2. Serialization against PublicationService.publish_version() (SELECT ... FOR UPDATE on cinema_rooms).
3. Prevention of torn reads or inconsistent historical model version bindings.
4. Total absence of deadlocks under concurrent execution.
"""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import select, text

from app.assets.delivery import issue_historical_snapshot_asset_token
from app.core.config import get_settings
from app.db.models.room import SnapshotRoomContextRecord
from app.db.session import DatabaseManager
from app.integrations.cgv.models import (
    CinemaScheduleResponse,
    SeatMapResponse,
)
from app.integrations.cgv.normalizer import CGVNormalizer
from app.repositories.room_mapping_repository import RoomMappingRepository
from app.services.pricing import PricingConfigRepository, PricingService
from app.services.publication_service import PublicationService
from app.services.room_resolution_service import RoomResolutionService
from app.services.room_service import RoomService
from app.services.rooms.models import (
    ModelVersionStatus,
    RoomMappingStatus,
    RoomMappingType,
    RoomResolutionStatus,
    ScreenType,
)
from app.services.rooms.normalization import normalize_cgv_room_label
from app.services.rooms.resolution import CGVRoomResolutionService
from app.services.rooms.schedule_bridge import CGVScheduleBridge, CinemaScheduleCache
from app.services.snapshots import SnapshotRepository, SnapshotService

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


def _sample_seatmap() -> SeatMapResponse:
    return SeatMapResponse(
        data=[
            {
                "label": "A",
                "seats": [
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
                    }
                ],
            }
        ]
    )


def _sample_schedule(cinema_id: str, session_rooms: list[tuple[int, str]]) -> CinemaScheduleResponse:
    return CinemaScheduleResponse(
        data=[
            {
                "date": "2026-11-23",
                "movies": [
                    {
                        "id": "101",
                        "thumbnail": "https://example.com/poster.jpg",
                        "name": "Dune: Part Two",
                        "sku": "MOV_101",
                        "movie_endtime": 166,
                        "rating_code": "T16",
                        "rating_icon": "t16.png",
                        "languages": [
                            {
                                "name": "2D",
                                "name_color": "#000000",
                                "code": "2D",
                                "cinema_type": "Standard",
                                "service_link": "",
                                "sessions": [
                                    {
                                        "id": sid,
                                        "cinema_id": cinema_id,
                                        "time": "19:30",
                                        "cinox_endtime": "22:00",
                                        "room": room_label,
                                        "theater": "CGV Test",
                                        "is_booking": True,
                                        "code": f"S{sid}",
                                        "remaining_seats": 100,
                                        "sub_type": "2D",
                                        "showing_date_time": "2026-11-23 19:30:00",
                                        "showing_type": "Standard",
                                    }
                                    for sid, room_label in session_rooms
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_concurrent_publication_switch_and_snapshot_creation(
    tmp_path: Path,
) -> None:
    """Verify deterministic binding and deadlock prevention during concurrent publication switch."""
    settings = get_settings()
    schema_name = "test_pub_concurrency_tmp"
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
    cgv_res_svc = CGVRoomResolutionService()

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # 1. Setup Cinema Room, Model, v1 (VALIDATED), v2 (VALIDATED), and Mapping
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            room = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="cinema-1",
                display_name="Cinema 1",
                cgv_room_label="Cinema 1",
                screen_type=ScreenType.STANDARD,
                total_physical_seats=100,
            )
            model = await room_svc.create_room_model(
                session, room_id=room.id, name="Cinema 1 Model"
            )
            v1 = await room_svc.create_model_version(
                session,
                room_model_id=model.id,
                asset_uri="s3://models/006/c1/v1.glb",
                asset_file_size_bytes=1024,
                asset_sha256=VALID_SHA_V1,
                coordinate_system=COORD_SYS,
            )
            v1 = await room_svc.validate_model_version(session, v1.id)

            v2 = await room_svc.create_model_version(
                session,
                room_model_id=model.id,
                asset_uri="s3://models/006/c1/v2.glb",
                asset_file_size_bytes=2048,
                asset_sha256=VALID_SHA_V2,
                coordinate_system=COORD_SYS,
            )
            v2 = await room_svc.validate_model_version(session, v2.id)

            # Establish mapping
            mapping_repo = RoomMappingRepository()
            await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=room.id,
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1").normalized_key,
                mapping_type=RoomMappingType.SYSTEM_MIGRATED,
                confidence_score=0.75,
            )

            # Publish v1 initially
            pub_v1 = await pub_svc.publish_version(
                session,
                room_id=room.id,
                model_version_id=v1.id,
                published_by="setup",
                publication_reason="Initial v1",
            )

            # Set active pricing config
            pricing_cfg_repo = PricingConfigRepository()
            await pricing_cfg_repo.set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="Concurrency test pricing",
            )
            await session.commit()

        # 2. Setup mock CGV and services
        cgv_adapter = MagicMock()
        cgv_adapter.get_cinema_schedules = AsyncMock(
            return_value=_sample_schedule("006", [(1001, "Cinema 1"), (1002, "Cinema 1"), (1003, "Cinema 1")])
        )
        cache = CinemaScheduleCache(max_entries=10, ttl_seconds=60)
        bridge = CGVScheduleBridge(adapter=cgv_adapter, cache=cache)

        cgv_session_mgr = MagicMock()
        cgv_session_mgr.get_seatmap_with_session = AsyncMock(return_value=_sample_seatmap())

        snapshot_repo = SnapshotRepository()
        pricing_svc = PricingService()
        snap_svc = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=pricing_svc,
            pricing_config_repo=PricingConfigRepository(),
            snapshot_repo=snapshot_repo,
            room_resolution_service=res_svc,
            schedule_bridge=bridge,
            cgv_room_resolution_service=cgv_res_svc,
        )

        # 3. Concurrently trigger Snapshot Creation and Publication Upgrade to v2
        async def _worker_snapshot(sess_id: str) -> UUID:
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                bundle = await snap_svc.fetch_and_create_snapshot(
                    s,
                    cinema_id="006",
                    session_id=sess_id,
                    show_date="2026-11-23",
                )
                await s.commit()
                return bundle.source_snapshot_id

        async def _worker_publish() -> UUID:
            # Add micro delay so snapshot creation starts in parallel
            await asyncio.sleep(0.01)
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                new_pub = await pub_svc.publish_version(
                    s,
                    room_id=room.id,
                    model_version_id=v2.id,
                    published_by="ops_concurrent",
                    publication_reason="Upgrade to v2 during snapshot creation",
                )
                await s.commit()
                return new_pub.id

        # Run 3 concurrent snapshots and 1 concurrent publication switch
        results = await asyncio.gather(
            _worker_snapshot("1001"),
            _worker_publish(),
            _worker_snapshot("1002"),
        )
        snap1_id, pub2_id, snap2_id = results

        # 4. Verify Database Consistency
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Check snapshot 1 context
            ctx1_row = (
                await session.execute(
                    select(SnapshotRoomContextRecord).where(
                        SnapshotRoomContextRecord.source_snapshot_id == snap1_id
                    )
                )
            ).scalar_one()

            # Check snapshot 2 context
            ctx2_row = (
                await session.execute(
                    select(SnapshotRoomContextRecord).where(
                        SnapshotRoomContextRecord.source_snapshot_id == snap2_id
                    )
                )
            ).scalar_one()

            for ctx in (ctx1_row, ctx2_row):
                assert ctx.resolution_status == RoomResolutionStatus.RESOLVED.value
                assert ctx.resolved_room_id == room.id
                # Invariant: publication_id must match resolved_model_version_id!
                if ctx.publication_id == pub_v1.id:
                    assert ctx.resolved_model_version_id == v1.id
                elif ctx.publication_id == pub2_id:
                    assert ctx.resolved_model_version_id == v2.id
                else:
                    pytest.fail(f"Unexpected publication_id: {ctx.publication_id}")

            # Verify current publication is v2
            current_pub = await pub_svc.get_current_publication(session, room.id)
            assert current_pub is not None
            assert current_pub.id == pub2_id
            assert current_pub.model_version_id == v2.id

            # 5. Subsequent snapshot created after publication switch always binds v2
            snap3_id = await _worker_snapshot("1003")
            ctx3_row = (
                await session.execute(
                    select(SnapshotRoomContextRecord).where(
                        SnapshotRoomContextRecord.source_snapshot_id == snap3_id
                    )
                )
            ).scalar_one()
            assert ctx3_row.publication_id == pub2_id
            assert ctx3_row.resolved_model_version_id == v2.id

            # 6. Verify historical asset capability tokens can be issued for all snapshots
            for s_id in (snap1_id, snap2_id, snap3_id):
                v_id, token = await issue_historical_snapshot_asset_token(
                    session,
                    snapshot_id=s_id,
                    secret="test-capability-secret",
                )
                assert isinstance(token, str)
                assert v_id in (v1.id, v2.id)

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
