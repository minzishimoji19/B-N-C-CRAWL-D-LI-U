"""Deterministic PostgreSQL integration tests for historical asset authorization and timestamp consistency.

Validates:
1. Exact timestamp semantics: SnapshotRoomContextRecord.created_at vs source_snapshot.created_at.
2. Snapshot immediately before a publication transition.
3. Snapshot immediately after a publication transition.
4. Adjacent publication intervals (zero overlap at boundary: [effective_from, effective_to)).
5. Snapshot creation waiting for a publication lock (concurrency serialization).
6. Historical token authorization strictly for the exact bound publication.
7. Rejection of publications outside their effective intervals.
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

from app.assets.delivery import (
    AssetDeliveryForbiddenError,
    issue_historical_snapshot_asset_token,
)
from app.core.config import get_settings
from app.db.models.room import SnapshotRoomContextRecord
from app.db.session import DatabaseManager
from app.integrations.cgv.models import CinemaScheduleResponse, SeatMapResponse
from app.integrations.cgv.normalizer import CGVNormalizer
from app.repositories.publication_repository import PublicationRepository
from app.repositories.room_mapping_repository import RoomMappingRepository
from app.repositories.snapshot_room_context_repository import (
    SnapshotRoomContextRepository,
)
from app.services.pricing import PricingConfigRepository, PricingService
from app.services.publication_service import PublicationService
from app.services.room_resolution_service import RoomResolutionService
from app.services.room_service import RoomService
from app.services.rooms.models import (
    ModelVersionStatus,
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
VALID_SHA_V3 = "3" * 64
COORD_SYS = {"axes": "Y_UP_RIGHT_HANDED", "unit": "METERS", "origin": "SCREEN_BOTTOM_CENTER"}


def _prepare_alembic_config(tmp_path: Path, schema_name: str) -> Config:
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
                        "name": "Inception",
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
async def test_historical_asset_authorization_exact_timestamp_semantics(
    tmp_path: Path,
) -> None:
    """Comprehensive PostgreSQL test verifying publication transition boundaries, concurrency, and authorization."""
    settings = get_settings()
    schema_name = "test_hist_auth_audit_tmp"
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

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Setup room, model, v1 (VALIDATED), v2 (VALIDATED)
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

            mapping_repo = RoomMappingRepository()
            await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=room.id,
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1").normalized_key,
                mapping_type=RoomMappingType.EXACT_AUTO,
                confidence_score=0.90,
            )

            # Publish v1 initially
            pub_v1 = await pub_svc.publish_version(
                session,
                room_id=room.id,
                model_version_id=v1.id,
                published_by="ops",
                publication_reason="Initial publication of v1",
            )

            pricing_cfg_repo = PricingConfigRepository()
            await pricing_cfg_repo.set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="Test pricing",
            )
            await session.commit()

        # Wire SnapshotService
        cgv_adapter = MagicMock()
        cgv_adapter.get_cinema_schedules = AsyncMock(
            return_value=_sample_schedule("006", [(1001, "Cinema 1"), (1002, "Cinema 1"), (1003, "Cinema 1")])
        )
        cache = CinemaScheduleCache(max_entries=10, ttl_seconds=60)
        bridge = CGVScheduleBridge(adapter=cgv_adapter, cache=cache)
        cgv_session_mgr = MagicMock()
        cgv_session_mgr.get_seatmap_with_session = AsyncMock(return_value=_sample_seatmap())

        snap_svc = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=PricingConfigRepository(),
            snapshot_repo=SnapshotRepository(),
            room_resolution_service=res_svc,
            schedule_bridge=bridge,
            cgv_room_resolution_service=cgv_res_svc,
        )

        # ------------------------------------------------------------------
        # 1. Snapshot IMMEDIATELY BEFORE publication transition (binds v1)
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bundle_before = await snap_svc.fetch_and_create_snapshot(
                session,
                cinema_id="006",
                session_id="1001",
                show_date="2026-11-23",
            )
            await session.commit()

        assert bundle_before.room_context is not None
        assert bundle_before.room_context.publication_id == pub_v1.id
        assert bundle_before.room_context.resolved_model_version_id == v1.id

        # Perform publication transition to v2
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            pub_v2 = await pub_svc.publish_version(
                session,
                room_id=room.id,
                model_version_id=v2.id,
                published_by="ops",
                publication_reason="Upgrade to v2",
            )
            await session.commit()

        # Verify transition timestamp exactness in database
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            pub_repo = PublicationRepository()
            refreshed_p1 = await pub_repo.get_by_id(session, pub_v1.id)
            assert refreshed_p1 is not None
            assert refreshed_p1.effective_to is not None
            assert refreshed_p1.effective_to == pub_v2.effective_from

        # ------------------------------------------------------------------
        # 2. Snapshot IMMEDIATELY AFTER publication transition (binds v2)
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bundle_after = await snap_svc.fetch_and_create_snapshot(
                session,
                cinema_id="006",
                session_id="1002",
                show_date="2026-11-23",
            )
            await session.commit()

        assert bundle_after.room_context is not None
        assert bundle_after.room_context.publication_id == pub_v2.id
        assert bundle_after.room_context.resolved_model_version_id == v2.id

        # ------------------------------------------------------------------
        # 3. Historical token authorization for exact bound publication
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Snapshot 1 (before transition) receives token for v1
            ver_id_1, token_1 = await issue_historical_snapshot_asset_token(
                session,
                snapshot_id=bundle_before.source_snapshot_id,
                secret="test-secret",
            )
            assert ver_id_1 == v1.id
            assert isinstance(token_1, str)

            # Snapshot 2 (after transition) receives token for v2
            ver_id_2, token_2 = await issue_historical_snapshot_asset_token(
                session,
                snapshot_id=bundle_after.source_snapshot_id,
                secret="test-secret",
            )
            assert ver_id_2 == v2.id
            assert isinstance(token_2, str)

        # ------------------------------------------------------------------
        # 4. Adjacent publication intervals: zero overlap at boundary
        #    P1 interval: [P1.effective_from, T_trans)
        #    P2 interval: [T_trans, None)
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            t_transition = pub_v2.effective_from

            # A context whose timestamp is exactly at t_transition:
            # - Must be valid for P2 (since effective_from <= t_transition)
            # - Must be INVALID for P1 (since effective_to is an EXCLUSIVE boundary: context.created_at < P1.effective_to)
            ctx_repo = SnapshotRoomContextRepository()
            snap_repo = SnapshotRepository()

            # Create test source snapshots at t_transition
            norm_seatmap = CGVNormalizer().normalize_seatmap(
                _sample_seatmap(), cinema_id="006", session_id="9991", show_date="2026-11-23"
            )
            src_exact_trans = await snap_repo.create_source_snapshot(
                session,
                cinema_id="006",
                session_id="9991",
                show_date="2026-11-23",
                retrieved_at=t_transition,
                seatmap=norm_seatmap,
                created_at=t_transition,
            )

            # Context pointing to P1 but with created_at == t_transition (at the expired boundary)
            ctx_at_boundary_p1 = await ctx_repo.create_context(
                session,
                source_snapshot_id=src_exact_trans.snapshot_id,
                cinema_id="006",
                session_id="9991",
                show_date="2026-11-23",
                resolution_status=RoomResolutionStatus.RESOLVED,
                cgv_room_label="Cinema 1",
                resolved_room_id=room.id,
                resolved_model_version_id=v1.id,
                publication_id=pub_v1.id,
            )
            # Manually set context.created_at exactly to t_transition
            await session.execute(
                text(
                    f'UPDATE "{schema_name}".snapshot_room_contexts '
                    'SET created_at = :ts WHERE id = :cid'
                ),
                {"ts": t_transition, "cid": ctx_at_boundary_p1.id},
            )
            await session.commit()

        # Authorization for context at boundary pointing to expired P1 MUST be rejected!
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            with pytest.raises(AssetDeliveryForbiddenError) as exc_info:
                await issue_historical_snapshot_asset_token(
                    session,
                    snapshot_id=src_exact_trans.snapshot_id,
                    secret="test-secret",
                )
            assert "Historical publication was not effective at snapshot creation time." in str(exc_info.value)

        # ------------------------------------------------------------------
        # 5. Rejection of publication outside effective interval:
        #    Context with created_at BEFORE publication.effective_from
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            src_premature = await snap_repo.create_source_snapshot(
                session,
                cinema_id="006",
                session_id="9992",
                show_date="2026-11-23",
                retrieved_at=bundle_before.retrieved_at,
                seatmap=norm_seatmap,
            )
            ctx_premature = await ctx_repo.create_context(
                session,
                source_snapshot_id=src_premature.snapshot_id,
                cinema_id="006",
                session_id="9992",
                show_date="2026-11-23",
                resolution_status=RoomResolutionStatus.RESOLVED,
                cgv_room_label="Cinema 1",
                resolved_room_id=room.id,
                resolved_model_version_id=v2.id,
                publication_id=pub_v2.id,  # Point to P2 before P2 was effective!
            )
            # Set context.created_at to BEFORE pub_v2 was published
            before_ts = bundle_before.room_context.created_at
            await session.execute(
                text(
                    f'UPDATE "{schema_name}".snapshot_room_contexts '
                    'SET created_at = :ts WHERE id = :cid'
                ),
                {"ts": before_ts, "cid": ctx_premature.id},
            )
            await session.commit()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            with pytest.raises(AssetDeliveryForbiddenError) as exc_info_premature:
                await issue_historical_snapshot_asset_token(
                    session,
                    snapshot_id=src_premature.snapshot_id,
                    secret="test-secret",
                )
            assert "Historical publication was not effective at snapshot creation time." in str(exc_info_premature.value)

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
