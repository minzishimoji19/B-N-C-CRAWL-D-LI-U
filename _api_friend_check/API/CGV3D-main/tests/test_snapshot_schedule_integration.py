"""PostgreSQL integration tests for SnapshotService Schedule Bridging & Room Resolution (Sprint 1B.3.3)."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from alembic import command
from alembic.config import Config
import httpx
import pytest
from sqlalchemy import select, text

from app.core.config import Settings, get_settings
from app.db.models.room import SnapshotRoomContextRecord
from app.db.models.snapshot import CGVSourceSnapshotRecord, PricingSnapshotRecord
from app.db.session import DatabaseManager
from app.exceptions.room_exceptions import SnapshotRoomContextConflictError
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.exceptions import CGVRequestTimeoutError
from app.integrations.cgv.models import CinemaScheduleResponse, SeatMapResponse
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
    SeatTypeHint,
)
from app.services.rooms.normalization import normalize_cgv_room_label
from app.services.rooms.resolution import (
    CONFIDENCE_SYSTEM_MIGRATED_RAW,
    CGVRoomResolutionService,
    RoomLabelResolutionOutcome,
)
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
async def test_snapshot_schedule_bridging_full_integration(tmp_path: Path) -> None:
    """Covers Cases 16–29 & 31 against real isolated PostgreSQL schema (migrations 0001–0005)."""
    settings = get_settings()
    schema_name = "snap_sched_bridge_1b33_tmp"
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
    mapping_repo = RoomMappingRepository()
    room_res_svc = RoomResolutionService()
    cgv_res_svc = CGVRoomResolutionService(mapping_repo=mapping_repo)
    pricing_cfg_repo = PricingConfigRepository()
    snapshot_repo = SnapshotRepository()

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")
        now = datetime.now(timezone.utc)

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await pricing_cfg_repo.set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                effective_at=now,
            )

            # Room 1: Resolved WITH published model v1 (later v2)
            room_pub = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="cin-1",
                display_name="Cinema 1",
                cgv_room_label="Cinema 1",
                screen_type=ScreenType.STANDARD,
            )
            await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1").normalized_key,
                room_id=room_pub.id,
                mapping_type=RoomMappingType.MANUAL_VERIFIED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                verified_by="admin@cgv3d",
                verified_at=now,
            )
            model = await room_svc.create_room_model(
                session, room_id=room_pub.id, name="Cinema 1 3D Model"
            )
            v1 = await room_svc.create_model_version(
                session,
                room_model_id=model.id,
                asset_uri="models/006/cin-1/v1.glb",
                asset_file_size_bytes=1024,
                asset_sha256=VALID_SHA_V1,
                coordinate_system=COORD_SYS,
            )
            a1 = await room_svc.add_seat_anchor(
                session,
                model_version_id=v1.id,
                anchor_key="A-1",
                row_label="A",
                seat_label="1",
                position_x=0.0,
                position_y=0.0,
                position_z=0.0,
                seat_type_hint=SeatTypeHint.STANDARD,
            )
            await room_svc.add_seat_mapping(
                session,
                model_version_id=v1.id,
                anchor_id=a1.id,
                cgv_areacode="00100101",
                cgv_row_label="A",
                cgv_seat_number="1",
            )
            await room_svc.validate_model_version(session, v1.id)
            pub_v1 = await pub_svc.publish_version(
                session,
                room_id=room_pub.id,
                model_version_id=v1.id,
                published_by="admin",
                publication_reason="Initial v1",
            )

            # Room 2: Resolved WITHOUT published model
            room_no_model = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="cin-2",
                display_name="Cinema 2",
                cgv_room_label="Cinema 2",
            )
            await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                raw_cgv_room_label="Cinema 2",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 2").normalized_key,
                room_id=room_no_model.id,
                mapping_type=RoomMappingType.MANUAL_VERIFIED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                verified_by="admin@cgv3d",
                verified_at=now,
            )

            # Room 3: SYSTEM_MIGRATED provenance
            room_mig = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="cin-3",
                display_name="Cinema 3",
                cgv_room_label="Cinema 3",
            )
            await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                raw_cgv_room_label="Cinema 3",
                normalized_cgv_room_label="cinema 3",
                room_id=room_mig.id,
                mapping_type=RoomMappingType.SYSTEM_MIGRATED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                verified_by="system_migration_0004",
                verified_at=now,
            )

            # Rooms 4A & 4B: AMBIGUOUS normalized candidates for "Room 04"
            await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="cin-4a",
                display_name="Cinema 4A",
                cgv_room_label="Cinema 4",
            )
            await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="cin-4b",
                display_name="Cinema 4B",
                cgv_room_label="Phòng 04",
            )

            # Room 5: CONFLICT mapping
            room_conf = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="cin-5",
                display_name="Cinema 5",
                cgv_room_label="Cinema 5",
            )
            await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                raw_cgv_room_label="Cinema 5",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 5").normalized_key,
                room_id=room_conf.id,
                mapping_type=RoomMappingType.SYSTEM_MIGRATED,
                status=RoomMappingStatus.CONFLICT,
                confidence_score=0.5,
            )
            await session.commit()

        # Prepare mocked CGV clients
        schedule_payload = _sample_schedule(
            "006",
            [
                (1001, "Cinema 1"),
                (1002, "Cinema 2"),
                (1003, "Cinema 3"),
                (1004, "Room 04"),
                (1005, "Cinema 5"),
            ],
        )
        cgv_adapter = MagicMock()
        cgv_session_mgr = MagicMock()

        # Case 31: Track whether DB session is in a transaction during CGV network calls
        tx_state_during_network_calls: list[tuple[str, bool]] = []
        active_session_ref: list = [None]

        async def _mock_get_schedule(cinema_id: str, date: str):
            if active_session_ref[0] is not None:
                tx_state_during_network_calls.append(
                    ("schedule", active_session_ref[0].in_transaction())
                )
            return schedule_payload

        async def _mock_get_seatmap(cinema_id: str, date: str, session_id: str):
            if active_session_ref[0] is not None:
                tx_state_during_network_calls.append(
                    ("seatmap", active_session_ref[0].in_transaction())
                )
            return _sample_seatmap()

        cgv_adapter.get_cinema_schedules = AsyncMock(side_effect=_mock_get_schedule)
        cgv_session_mgr.get_seatmap_with_session = AsyncMock(side_effect=_mock_get_seatmap)

        bridge = CGVScheduleBridge(cgv_adapter, cache=CinemaScheduleCache())
        snap_svc = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=pricing_cfg_repo,
            snapshot_repo=snapshot_repo,
            room_resolution_service=room_res_svc,
            schedule_bridge=bridge,
            cgv_room_resolution_service=cgv_res_svc,
        )

        # ------------------------------------------------------------------
        # Cases 16, 17, 18, 25, 31: Server-derived label wins over spoofed client label,
        # emits CLIENT_ROOM_LABEL_MISMATCH, binds exact v1 publication, and network calls
        # happen strictly OUTSIDE the DB transaction!
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            # Configure search_path on connection and commit so session.in_transaction() is False
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            active_session_ref[0] = session

            bundle_v1 = await snap_svc.fetch_and_create_snapshot(
                session,
                cinema_id="006",
                session_id="1001",
                show_date="2026-11-23",
                cgv_room_label="Cinema 2",  # Spoofed client hint! Server says "Cinema 1"
            )
            active_session_ref[0] = None

        assert tx_state_during_network_calls == [("schedule", False), ("seatmap", False)]
        assert bundle_v1.room_context is not None
        assert bundle_v1.room_context.resolution_status == RoomResolutionStatus.RESOLVED
        assert bundle_v1.room_context.cgv_room_label == "Cinema 1"
        assert bundle_v1.room_context.resolved_room_id == room_pub.id
        assert bundle_v1.room_context.resolved_model_version_id == v1.id
        assert bundle_v1.room_context.publication_id == pub_v1.id
        assert bundle_v1.room_resolution is not None
        assert "CLIENT_ROOM_LABEL_MISMATCH" in bundle_v1.room_resolution.warnings

        # ------------------------------------------------------------------
        # Case 26: Publish newer model v2 later -> existing snapshot stays bound to v1!
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            v2 = await room_svc.create_model_version(
                session,
                room_model_id=model.id,
                asset_uri="models/006/cin-1/v2.glb",
                asset_file_size_bytes=2048,
                asset_sha256=VALID_SHA_V2,
                coordinate_system=COORD_SYS,
            )
            a2 = await room_svc.add_seat_anchor(
                session,
                model_version_id=v2.id,
                anchor_key="A-1",
                row_label="A",
                seat_label="1",
                position_x=1.0,
                position_y=0.0,
                position_z=0.0,
                seat_type_hint=SeatTypeHint.STANDARD,
            )
            await room_svc.add_seat_mapping(
                session,
                model_version_id=v2.id,
                anchor_id=a2.id,
                cgv_areacode="00100101",
                cgv_row_label="A",
                cgv_seat_number="1",
            )
            await room_svc.validate_model_version(session, v2.id)
            await pub_svc.publish_version(
                session,
                room_id=room_pub.id,
                model_version_id=v2.id,
                published_by="admin",
                publication_reason="Upgrade to v2",
            )
            await session.commit()

        # Cases 28 & 29: GET snapshot & pricing refresh perform ZERO CGV calls
        # and preserve exact historical v1 binding!
        cgv_adapter.get_cinema_schedules.reset_mock()
        cgv_session_mgr.get_seatmap_with_session.reset_mock()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            fetched = await snap_svc.get_snapshot(
                session, source_snapshot_id=bundle_v1.source_snapshot_id
            )
            assert fetched.room_context is not None
            assert fetched.room_context.resolved_model_version_id == v1.id
            assert fetched.room_context.publication_id == pub_v1.id

            refreshed = await snap_svc.refresh_pricing(
                session, source_snapshot_id=bundle_v1.source_snapshot_id
            )
            assert refreshed.room_context is not None
            assert refreshed.room_context.resolved_model_version_id == v1.id

        cgv_adapter.get_cinema_schedules.assert_not_awaited()
        cgv_session_mgr.get_seatmap_with_session.assert_not_awaited()

        # ------------------------------------------------------------------
        # Case 24: Resolved room WITHOUT published model still succeeds
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            bundle_no_model = await snap_svc.fetch_and_create_snapshot(
                session, cinema_id="006", session_id="1002", show_date="2026-11-23"
            )
        assert bundle_no_model.room_context is not None
        assert bundle_no_model.room_context.resolution_status == RoomResolutionStatus.RESOLVED
        assert bundle_no_model.room_context.resolved_room_id == room_no_model.id
        assert bundle_no_model.room_context.resolved_model_version_id is None
        assert bundle_no_model.room_context.publication_id is None

        # ------------------------------------------------------------------
        # Case 23: SYSTEM_MIGRATED provenance & warning preserved
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            bundle_mig = await snap_svc.fetch_and_create_snapshot(
                session, cinema_id="006", session_id="1003", show_date="2026-11-23"
            )
        assert bundle_mig.room_context is not None
        assert bundle_mig.room_context.resolution_status == RoomResolutionStatus.RESOLVED
        assert bundle_mig.room_context.resolved_room_id == room_mig.id
        assert bundle_mig.room_resolution is not None
        assert bundle_mig.room_resolution.mapping_type == RoomMappingType.SYSTEM_MIGRATED
        assert bundle_mig.room_resolution.confidence_score == CONFIDENCE_SYSTEM_MIGRATED_RAW
        assert "SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE" in bundle_mig.room_resolution.warnings

        # ------------------------------------------------------------------
        # Case 21: AMBIGUOUS outcome persisted accurately
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            bundle_ambig = await snap_svc.fetch_and_create_snapshot(
                session, cinema_id="006", session_id="1004", show_date="2026-11-23"
            )
        assert bundle_ambig.room_context is not None
        assert bundle_ambig.room_context.resolution_status == RoomResolutionStatus.AMBIGUOUS
        assert bundle_ambig.room_context.resolved_room_id is None

        # ------------------------------------------------------------------
        # Case 22: CONFLICT outcome persisted accurately (verifies migration 0005)
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            bundle_conflict = await snap_svc.fetch_and_create_snapshot(
                session, cinema_id="006", session_id="1005", show_date="2026-11-23"
            )
        assert bundle_conflict.room_context is not None
        assert bundle_conflict.room_context.resolution_status == RoomResolutionStatus.CONFLICT
        assert bundle_conflict.room_context.resolved_room_id is None
        assert bundle_conflict.room_resolution is not None
        assert bundle_conflict.room_resolution.outcome == RoomLabelResolutionOutcome.CONFLICT

        # ------------------------------------------------------------------
        # Case 20: Missing session still creates snapshot with UNRESOLVED context
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            bundle_missing = await snap_svc.fetch_and_create_snapshot(
                session,
                cinema_id="006",
                session_id="99999",
                show_date="2026-11-23",
                cgv_room_label="Cinema 1",  # Must NOT be trusted as fallback!
            )
        assert bundle_missing.room_context is not None
        assert bundle_missing.room_context.resolution_status == RoomResolutionStatus.UNRESOLVED
        assert bundle_missing.room_context.resolved_room_id is None
        assert bundle_missing.room_context.cgv_room_label is None
        assert bundle_missing.room_resolution is not None
        assert "SCHEDULE_SESSION_NOT_FOUND" in bundle_missing.room_resolution.warnings
        assert "CLIENT_ROOM_LABEL_IGNORED_UNTRUSTED" in bundle_missing.room_resolution.warnings

        # ------------------------------------------------------------------
        # Case 19: Schedule failure (timeout) still creates snapshot with UNRESOLVED context
        # ------------------------------------------------------------------
        failing_adapter = MagicMock()
        failing_adapter.get_cinema_schedules = AsyncMock(
            side_effect=CGVRequestTimeoutError("schedule timeout")
        )
        snap_svc_sched_fail = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=pricing_cfg_repo,
            snapshot_repo=snapshot_repo,
            room_resolution_service=room_res_svc,
            schedule_bridge=CGVScheduleBridge(
                failing_adapter, cache=CinemaScheduleCache(enabled=False)
            ),
            cgv_room_resolution_service=cgv_res_svc,
        )
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            bundle_sched_fail = await snap_svc_sched_fail.fetch_and_create_snapshot(
                session,
                cinema_id="006",
                session_id="1001",
                show_date="2026-11-23",
                cgv_room_label="Cinema 1",  # Must NOT be trusted as fallback!
            )
        assert bundle_sched_fail.room_context is not None
        assert bundle_sched_fail.room_context.resolution_status == RoomResolutionStatus.UNRESOLVED
        assert bundle_sched_fail.room_context.resolved_room_id is None
        assert bundle_sched_fail.room_resolution is not None
        assert "SCHEDULE_FETCH_FAILED" in bundle_sched_fail.room_resolution.warnings
        assert "CLIENT_ROOM_LABEL_IGNORED_UNTRUSTED" in bundle_sched_fail.room_resolution.warnings

        # ------------------------------------------------------------------
        # Case 27: Atomic rollback on room context persistence failure
        # ------------------------------------------------------------------
        failing_room_res = MagicMock()
        failing_room_res.persist_snapshot_room_context = AsyncMock(
            side_effect=SnapshotRoomContextConflictError("Simulated room context persistence error")
        )
        snap_svc_rb = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=pricing_cfg_repo,
            snapshot_repo=snapshot_repo,
            room_resolution_service=failing_room_res,
            schedule_bridge=bridge,
            cgv_room_resolution_service=cgv_res_svc,
        )
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            with pytest.raises(SnapshotRoomContextConflictError):
                await snap_svc_rb.fetch_and_create_snapshot(
                    session, cinema_id="006", session_id="1001", show_date="2026-11-23"
                )

            # Verify ZERO source/pricing/context rows were persisted for session 1001 beyond bundle_v1
            src_rows = (
                await session.execute(
                    select(CGVSourceSnapshotRecord).where(
                        CGVSourceSnapshotRecord.session_id == "1001"
                    )
                )
            ).scalars().all()
            # Only bundle_v1 + bundle_sched_fail (2 rows) exist; the failed rollback left 0 rows!
            assert len(src_rows) == 2

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()


@pytest.mark.asyncio
async def test_seatmap_adapter_sends_yyyymmdd_wire_format() -> None:
    """Case 30: CGVAdapter.get_seatmap sends YYYYMMDD on the wire even when given ISO YYYY-MM-DD."""
    captured_payload: dict = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        from urllib.parse import parse_qs

        body = parse_qs(request.content.decode("utf-8"))
        captured_payload["date"] = body.get("date", [None])[0]
        return httpx.Response(200, json={"data": []})

    transport = httpx.MockTransport(_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        settings = Settings(CGV_SIGNATURE_SECRET_KEY="test-secret-key")
        adapter = CGVAdapter(settings, client=client)
        await adapter.get_seatmap(
            cinema_id="006",
            customer_id="cust1",
            u_token="tok1",
            date="2026-11-23",
            session_id="1001",
        )

    assert captured_payload["date"] == "20261123"
