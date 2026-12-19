"""Unit and PostgreSQL integration tests for Sprint 1B.3.4:
- Migration 0005 -> 0006 -> 0005 -> 0006 upgrade/downgrade and legacy {} preservation
- Full resolution provenance persistence (MANUAL_VERIFIED, SYSTEM_MIGRATED, EXACT_AUTO, ALIAS, AMBIGUOUS, CONFLICT, UNRESOLVED)
- Atomic transaction rollback on provenance persistence failure
- Timestamp invariants (fail-closed missing context.created_at, no snapshot.created_at fallback, strict [effective_from, effective_to), zero tolerance, PG clock_timestamp())
"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import select, text

from app.assets.capability_token import sign_capability_token
from app.assets.delivery import (
    AssetDeliveryForbiddenError,
    authorize_asset_delivery,
    issue_historical_snapshot_asset_token,
)
from app.core.config import get_settings
from app.db.clock import get_db_clock_timestamp
from app.db.models.room import SnapshotRoomContextRecord
from app.db.models.snapshot import CGVSourceSnapshotRecord
from app.db.session import DatabaseManager
from app.exceptions.room_exceptions import RoomPersistenceError
from app.integrations.cgv.models import CinemaScheduleResponse, SeatMapResponse
from app.integrations.cgv.normalizer import CGVNormalizer
from app.repositories.room_mapping_repository import RoomMappingRepository
from app.repositories.snapshot_room_context_repository import (
    SnapshotRoomContextRepository,
)
from app.services.pricing import PricingConfigRepository, PricingService
from app.services.publication_service import PublicationService
from app.services.room_resolution_service import (
    PROVENANCE_SCHEMA_VERSION,
    RoomResolutionService,
    build_resolution_provenance_metadata,
)
from app.services.room_service import RoomService
from app.services.rooms.models import (
    ModelVersionStatus,
    RoomMappingStatus,
    RoomMappingType,
    RoomResolutionStatus,
    ScreenType,
)
from app.services.rooms.normalization import normalize_cgv_room_label
from app.services.rooms.resolution import (
    CGVRoomResolutionResult,
    CGVRoomResolutionService,
    RoomLabelResolutionOutcome,
    RoomResolutionMatchMethod,
)
from app.services.rooms.schedule_bridge import CGVScheduleBridge, CinemaScheduleCache
from app.services.snapshots import SnapshotRepository, SnapshotService

VALID_SHA_V1 = "1" * 64
VALID_SHA_V2 = "2" * 64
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


# ---------------------------------------------------------------------------
# Unit Tests: Provenance Serialization & Fail-Closed Missing Context Timestamp
# ---------------------------------------------------------------------------


def test_provenance_serialization_missing_optional_values() -> None:
    """Missing optional values and None resolution_result serialize deterministically and safely."""
    payload_none = build_resolution_provenance_metadata(None)
    assert payload_none["schema_version"] == PROVENANCE_SCHEMA_VERSION
    assert payload_none["resolution"] == {
        "normalized_key": "",
        "matched_mapping_id": None,
        "mapping_type": None,
        "match_method": "NONE",
        "confidence_score": 0.0,
        "candidate_room_ids": [],
        "warnings": [],
        "reason": "No room resolution result provided.",
    }

    cand1 = uuid4()
    cand2 = uuid4()
    ambig_res = CGVRoomResolutionResult(
        outcome=RoomLabelResolutionOutcome.AMBIGUOUS,
        cinema_id="006",
        raw_cgv_room_label="Room X",
        normalized_key="room x",
        resolved_room_id=None,
        matched_mapping_id=None,
        mapping_type=None,
        match_method=RoomResolutionMatchMethod.NORMALIZED_CANDIDATE,
        confidence_score=0.0,
        candidate_room_ids=(cand1, cand2),
        warnings=("MULTIPLE_CANDIDATES",),
        reason="Ambiguous candidate rooms.",
    )
    payload_ambig = build_resolution_provenance_metadata(ambig_res)
    assert payload_ambig["schema_version"] == 1
    assert payload_ambig["resolution"]["matched_mapping_id"] is None
    assert payload_ambig["resolution"]["mapping_type"] is None
    assert payload_ambig["resolution"]["candidate_room_ids"] == [str(cand1), str(cand2)]
    assert payload_ambig["resolution"]["warnings"] == ["MULTIPLE_CANDIDATES"]


@pytest.mark.asyncio
async def test_missing_context_created_at_fails_closed_no_snapshot_fallback() -> None:
    """Missing context.created_at MUST fail closed in both token issuance and delivery; never falls back to snapshot.created_at."""
    room_id = uuid4()
    ver_id = uuid4()
    pub_id = uuid4()
    snap_id = uuid4()
    now = datetime.now(timezone.utc)

    context_missing_ts = SimpleNamespace(
        resolved_room_id=room_id,
        resolved_model_version_id=ver_id,
        publication_id=pub_id,
        created_at=None,  # Missing binding timestamp!
    )
    snapshot_valid_ts = SimpleNamespace(
        id=snap_id,
        created_at=now,  # Valid snapshot timestamp must NOT be used as fallback!
    )
    version = SimpleNamespace(
        id=ver_id,
        room_id=room_id,
        status=ModelVersionStatus.VALIDATED.value,
        asset_sha256=VALID_SHA_V1,
        asset_uri="rooms/test/v1.glb",
        asset_file_size_bytes=1024,
    )
    publication = SimpleNamespace(
        id=pub_id,
        room_id=room_id,
        model_version_id=ver_id,
        effective_from=now - timedelta(hours=1),
        effective_to=now + timedelta(hours=1),
    )

    # 1. issue_historical_snapshot_asset_token must fail closed
    mock_result_issue = MagicMock()
    mock_result_issue.first.return_value = (
        context_missing_ts,
        snapshot_valid_ts,
        version,
        publication,
    )
    mock_session_issue = MagicMock()
    mock_session_issue.execute = AsyncMock(return_value=mock_result_issue)

    with pytest.raises(AssetDeliveryForbiddenError, match="missing its binding timestamp"):
        await issue_historical_snapshot_asset_token(
            mock_session_issue,
            snapshot_id=snap_id,
            secret="test-secret",
        )

    # 2. authorize_asset_delivery must also fail closed
    token = sign_capability_token(
        secret="test-secret",
        version_id=ver_id,
        room_id=room_id,
        publication_id=pub_id,
        asset_sha256=VALID_SHA_V1,
        snapshot_id=snap_id,
        ttl_seconds=3600,
        now=now,
    )
    res_version = MagicMock()
    res_version.scalar_one_or_none.return_value = version
    res_hist = MagicMock()
    res_hist.first.return_value = (context_missing_ts, snapshot_valid_ts, publication)

    mock_session_deliver = MagicMock()
    mock_session_deliver.execute = AsyncMock(side_effect=[res_version, res_hist])
    mock_storage = MagicMock()

    with pytest.raises(AssetDeliveryForbiddenError, match="missing its binding timestamp"):
        await authorize_asset_delivery(
            mock_session_deliver,
            storage_provider=mock_storage,
            version_id=ver_id,
            token=token,
            secret="test-secret",
            now=now,
        )


# ---------------------------------------------------------------------------
# PostgreSQL Integration Tests: Migration 0006, Provenance, Rollback & Timestamps
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.asyncio
async def test_migration_0006_upgrade_downgrade_and_legacy_preservation(
    tmp_path: Path,
) -> None:
    """Verify 0005 -> 0006 -> 0005 -> 0006 preserves all historical rows and assigns {} to legacy rows."""
    settings = get_settings()
    schema_name = "test_mig_0006_tmp"
    setup_mgr = DatabaseManager(settings.DATABASE_URL)

    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path, schema_name)
    test_mgr = DatabaseManager(settings.DATABASE_URL)

    try:
        # 1. Upgrade to 0005
        await asyncio.to_thread(
            command.upgrade, alembic_cfg, "0005_allow_conflict_snapshot_room_status"
        )

        # Insert a legacy snapshot + snapshot_room_context at revision 0005
        snap_id = uuid4()
        ctx_id = uuid4()
        now = datetime.now(timezone.utc)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.execute(
                text(
                    "INSERT INTO cgv_source_snapshots "
                    "(id, cinema_id, session_id, show_date, retrieved_at, source_payload_json, diagnostics_json, created_at) "
                    "VALUES (:id, '006', '5001', '2026-11-23', :ts, '{}'::jsonb, '{}'::jsonb, :ts)"
                ),
                {"id": snap_id, "ts": now},
            )
            await session.execute(
                text(
                    "INSERT INTO snapshot_room_contexts "
                    "(id, source_snapshot_id, cinema_id, session_id, show_date, cgv_room_label, resolution_status, created_at) "
                    "VALUES (:cid, :sid, '006', '5001', '2026-11-23', 'Cinema 1', 'UNRESOLVED', :ts)"
                ),
                {"cid": ctx_id, "sid": snap_id, "ts": now},
            )
            await session.commit()

        # 2. Upgrade from 0005 to 0006 (head)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            row = (
                await session.execute(
                    select(SnapshotRoomContextRecord).where(
                        SnapshotRoomContextRecord.id == ctx_id
                    )
                )
            ).scalar_one()
            # Legacy record gets {} and is NOT misrepresented as verified
            assert row.metadata_json == {}
            assert row.resolution_status == "UNRESOLVED"

            # New record persists JSONB provenance
            ctx_repo = SnapshotRoomContextRepository()
            snap_id_2 = uuid4()
            await session.execute(
                text(
                    "INSERT INTO cgv_source_snapshots "
                    "(id, cinema_id, session_id, show_date, retrieved_at, source_payload_json, diagnostics_json, created_at) "
                    "VALUES (:id, '006', '5002', '2026-11-23', :ts, '{}'::jsonb, '{}'::jsonb, :ts)"
                ),
                {"id": snap_id_2, "ts": now},
            )
            new_ctx = await ctx_repo.create_context(
                session,
                source_snapshot_id=snap_id_2,
                cinema_id="006",
                session_id="5002",
                show_date="2026-11-23",
                resolution_status=RoomResolutionStatus.UNRESOLVED,
                metadata={"schema_version": 1, "resolution": {"mapping_type": None}},
            )
            await session.commit()
            assert new_ctx.metadata["schema_version"] == 1

        # 3. Downgrade from 0006 to 0005 -> verify historical rows intact
        await asyncio.to_thread(
            command.downgrade, alembic_cfg, "0005_allow_conflict_snapshot_room_status"
        )
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            count = (
                await session.execute(
                    text("SELECT COUNT(*) FROM snapshot_room_contexts")
                )
            ).scalar_one()
            assert count == 2

        # 4. Re-upgrade from 0005 to 0006 -> clean re-application
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            rows = (
                await session.execute(select(SnapshotRoomContextRecord))
            ).scalars().all()
            assert len(rows) == 2
            assert all(r.metadata_json == {} for r in rows)

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_provenance_persistence_all_outcomes_rollback_and_clock_authority(
    tmp_path: Path,
) -> None:
    """Verify provenance persistence for MANUAL_VERIFIED, SYSTEM_MIGRATED, EXACT_AUTO, ALIAS,
    AMBIGUOUS, CONFLICT, UNRESOLVED, atomic rollback, zero-tolerance timestamps, and PG clock_timestamp().
    """
    settings = get_settings()
    schema_name = "test_prov_ts_tmp"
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
    mapping_repo = RoomMappingRepository()

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Verify PostgreSQL clock_timestamp() returns UTC timezone-aware timestamp
            db_ts = await get_db_clock_timestamp(session)
            assert db_ts.tzinfo == timezone.utc

            # Setup 5 rooms for testing each provenance type + ambiguity + conflict
            r_manual = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="r-manual",
                display_name="Manual Room",
                cgv_room_label="Manual Room",
                screen_type=ScreenType.STANDARD,
            )
            r_migrated = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="r-migrated",
                display_name="Migrated Room",
                cgv_room_label="Migrated Room",
                screen_type=ScreenType.STANDARD,
            )
            r_exact = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="r-exact",
                display_name="Exact Auto Room",
                cgv_room_label="Exact Auto Room",
                screen_type=ScreenType.STANDARD,
            )
            r_alias = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="r-alias",
                display_name="Alias Room",
                cgv_room_label="Alias Room",
                screen_type=ScreenType.IMAX,
            )
            r_conflict = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="r-conflict",
                display_name="Conflict Room",
                cgv_room_label="Conflict Room",
                screen_type=ScreenType.STANDARD,
            )

            # Model + publication on r_manual for timestamp boundary tests
            model = await room_svc.create_room_model(
                session, room_id=r_manual.id, name="Manual Twin"
            )
            v1 = await room_svc.create_model_version(
                session,
                room_model_id=model.id,
                asset_uri="rooms/006/r-manual/v1.glb",
                asset_file_size_bytes=1024,
                asset_sha256=VALID_SHA_V1,
                coordinate_system=COORD_SYS,
            )
            v1 = await room_svc.validate_model_version(session, v1.id)
            v2 = await room_svc.create_model_version(
                session,
                room_model_id=model.id,
                asset_uri="rooms/006/r-manual/v2.glb",
                asset_file_size_bytes=2048,
                asset_sha256=VALID_SHA_V2,
                coordinate_system=COORD_SYS,
            )
            v2 = await room_svc.validate_model_version(session, v2.id)
            pub_v1 = await pub_svc.publish_version(
                session,
                room_id=r_manual.id,
                model_version_id=v1.id,
                published_by="ops",
                publication_reason="v1",
            )

            # Create distinct mapping types
            now = await get_db_clock_timestamp(session)
            m_manual = await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=r_manual.id,
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1").normalized_key,
                mapping_type=RoomMappingType.MANUAL_VERIFIED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                verified_by="admin1",
                verified_at=now,
            )
            m_migrated = await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=r_migrated.id,
                raw_cgv_room_label="Cinema 2",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 2").normalized_key,
                mapping_type=RoomMappingType.SYSTEM_MIGRATED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=0.75,
            )
            m_exact = await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=r_exact.id,
                raw_cgv_room_label="Cinema 3",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 3").normalized_key,
                mapping_type=RoomMappingType.EXACT_AUTO,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=0.90,
            )
            m_alias = await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=r_alias.id,
                raw_cgv_room_label="IMAX Hall",
                normalized_cgv_room_label=normalize_cgv_room_label("IMAX Hall").normalized_key,
                mapping_type=RoomMappingType.ALIAS,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=0.95,
                verified_by="admin1",
                verified_at=now,
            )
            m_conflict = await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=r_conflict.id,
                raw_cgv_room_label="Cinema 5",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 5").normalized_key,
                mapping_type=RoomMappingType.EXACT_AUTO,
                status=RoomMappingStatus.CONFLICT,
                confidence_score=0.5,
            )

            await PricingConfigRepository().set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="test",
            )
            await session.commit()

        # Wire SnapshotService with schedule covering all labels
        cgv_adapter = MagicMock()
        cgv_adapter.get_cinema_schedules = AsyncMock(
            return_value=_sample_schedule(
                "006",
                [
                    (2001, "Cinema 1"),        # MANUAL_VERIFIED
                    (2002, "Cinema 2"),        # SYSTEM_MIGRATED
                    (2003, "Cinema 3"),        # EXACT_AUTO
                    (2004, "  imax   hall "),  # VERIFIED ALIAS (Level 2)
                    (2005, "Cinema 5"),        # CONFLICT
                    (2006, "Unknown Hall 99"), # UNRESOLVED
                ],
            )
        )
        bridge = CGVScheduleBridge(
            adapter=cgv_adapter,
            cache=CinemaScheduleCache(max_entries=10, ttl_seconds=60),
        )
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

        # Create snapshots and reload from DB to prove persistence (not just in-memory)
        created_ids: dict[str, UUID] = {}
        for sid in ("2001", "2002", "2003", "2004", "2005", "2006"):
            async with test_mgr.session_factory() as session:
                await session.execute(text(f'SET search_path TO "{schema_name}"'))
                bundle = await snap_svc.fetch_and_create_snapshot(
                    session, cinema_id="006", session_id=sid, show_date="2026-11-23"
                )
                await session.commit()
                created_ids[sid] = bundle.source_snapshot_id

        # Verify persisted provenance via GET (must NOT call CGV!)
        cgv_adapter.get_cinema_schedules.reset_mock()
        cgv_session_mgr.get_seatmap_with_session.reset_mock()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # 1. MANUAL_VERIFIED
            b_manual = await snap_svc.get_snapshot(session, source_snapshot_id=created_ids["2001"])
            assert b_manual.room_context is not None
            prov_manual = b_manual.room_context.metadata["resolution"]
            assert b_manual.room_context.metadata["schema_version"] == 1
            assert prov_manual["mapping_type"] == "MANUAL_VERIFIED"
            assert prov_manual["matched_mapping_id"] == str(m_manual.id)
            assert prov_manual["confidence_score"] == 1.0
            assert prov_manual["match_method"] == "EXACT_RAW"

            # 2. SYSTEM_MIGRATED remains clearly distinguishable from MANUAL_VERIFIED!
            b_mig = await snap_svc.get_snapshot(session, source_snapshot_id=created_ids["2002"])
            assert b_mig.room_context is not None
            prov_mig = b_mig.room_context.metadata["resolution"]
            assert prov_mig["mapping_type"] == "SYSTEM_MIGRATED"
            assert prov_mig["matched_mapping_id"] == str(m_migrated.id)
            assert prov_mig["confidence_score"] == 0.75
            assert any("SYSTEM_MIGRATED" in w for w in prov_mig["warnings"])

            # 3. EXACT_AUTO
            b_exact = await snap_svc.get_snapshot(session, source_snapshot_id=created_ids["2003"])
            assert b_exact.room_context is not None
            prov_exact = b_exact.room_context.metadata["resolution"]
            assert prov_exact["mapping_type"] == "EXACT_AUTO"
            assert prov_exact["matched_mapping_id"] == str(m_exact.id)
            assert prov_exact["confidence_score"] == 0.90

            # 4. ALIAS
            b_alias = await snap_svc.get_snapshot(session, source_snapshot_id=created_ids["2004"])
            assert b_alias.room_context is not None
            prov_alias = b_alias.room_context.metadata["resolution"]
            assert prov_alias["mapping_type"] == "ALIAS"
            assert prov_alias["matched_mapping_id"] == str(m_alias.id)
            assert prov_alias["match_method"] == "VERIFIED_ALIAS"

            # 5. CONFLICT persists candidate_room_ids and warnings
            b_conf = await snap_svc.get_snapshot(session, source_snapshot_id=created_ids["2005"])
            assert b_conf.room_context is not None
            assert b_conf.room_context.resolution_status == RoomResolutionStatus.CONFLICT
            prov_conf = b_conf.room_context.metadata["resolution"]
            assert prov_conf["candidate_room_ids"] == [str(r_conflict.id)]
            assert "CONFLICTING_MAPPING" in prov_conf["warnings"]

            # 6. UNRESOLVED persists provenance cleanly
            b_unres = await snap_svc.get_snapshot(session, source_snapshot_id=created_ids["2006"])
            assert b_unres.room_context is not None
            assert b_unres.room_context.resolution_status == RoomResolutionStatus.UNRESOLVED
            prov_unres = b_unres.room_context.metadata["resolution"]
            assert prov_unres["matched_mapping_id"] is None
            assert prov_unres["mapping_type"] is None
            assert prov_unres["confidence_score"] == 0.0

            # 7. Pricing refresh never calls CGV and preserves room context + provenance
            refreshed = await snap_svc.refresh_pricing(
                session, source_snapshot_id=created_ids["2002"]
            )
            await session.commit()
            assert refreshed.room_context is not None
            assert refreshed.room_context.metadata["resolution"]["mapping_type"] == "SYSTEM_MIGRATED"

        cgv_adapter.get_cinema_schedules.assert_not_called()
        cgv_session_mgr.get_seatmap_with_session.assert_not_called()

        # 8. AMBIGUOUS provenance persistence (direct persist_snapshot_room_context)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            ambig_snap_id = uuid4()
            now_db = await get_db_clock_timestamp(session)
            await session.execute(
                text(
                    "INSERT INTO cgv_source_snapshots "
                    "(id, cinema_id, session_id, show_date, retrieved_at, source_payload_json, diagnostics_json, created_at) "
                    "VALUES (:id, '006', '2007', '2026-11-23', :ts, '{}'::jsonb, '{}'::jsonb, :ts)"
                ),
                {"id": ambig_snap_id, "ts": now_db},
            )
            ambig_res = CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.AMBIGUOUS,
                cinema_id="006",
                raw_cgv_room_label="Ambig Label",
                normalized_key="ambig label",
                candidate_room_ids=(r_manual.id, r_migrated.id),
                warnings=("AMBIGUOUS_CANDIDATES",),
                reason="Multiple candidate rooms.",
            )
            persisted_ambig = await res_svc.persist_snapshot_room_context(
                session,
                source_snapshot_id=ambig_snap_id,
                cinema_id="006",
                session_id="2007",
                show_date="2026-11-23",
                resolution_result=ambig_res,
            )
            await session.commit()
            assert persisted_ambig.context.resolution_status == RoomResolutionStatus.AMBIGUOUS
            assert persisted_ambig.context.metadata["resolution"]["candidate_room_ids"] == [
                str(r_manual.id),
                str(r_migrated.id),
            ]

        # 9. Verify NO +-5s tolerance exists: 1 second past effective_to MUST be rejected!
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            pub_v2 = await pub_svc.publish_version(
                session,
                room_id=r_manual.id,
                model_version_id=v2.id,
                published_by="ops",
                publication_reason="v2 transition",
            )
            await session.commit()

            # Mutate a test context's created_at to 1 second AFTER pub_v1 expired (within old 5s window)
            # to prove that zero tolerance is enforced!
            test_expired_snap = uuid4()
            one_sec_after_expiry = pub_v2.effective_from + timedelta(seconds=1)
            await session.execute(
                text(
                    "INSERT INTO cgv_source_snapshots "
                    "(id, cinema_id, session_id, show_date, retrieved_at, source_payload_json, diagnostics_json, created_at) "
                    "VALUES (:id, '006', '2008', '2026-11-23', :ts, '{}'::jsonb, '{}'::jsonb, :ts)"
                ),
                {"id": test_expired_snap, "ts": one_sec_after_expiry},
            )
            await SnapshotRoomContextRepository().create_context(
                session,
                source_snapshot_id=test_expired_snap,
                cinema_id="006",
                session_id="2008",
                show_date="2026-11-23",
                resolution_status=RoomResolutionStatus.RESOLVED,
                cgv_room_label="Cinema 1",
                resolved_room_id=r_manual.id,
                resolved_model_version_id=v1.id,
                publication_id=pub_v1.id,
                created_at=one_sec_after_expiry,
            )
            await session.commit()

            with pytest.raises(AssetDeliveryForbiddenError, match="not effective"):
                await issue_historical_snapshot_asset_token(
                    session,
                    snapshot_id=test_expired_snap,
                    secret="test-secret",
                )

            # And 1 second BEFORE pub_v2.effective_from MUST also be rejected!
            test_premature_snap = uuid4()
            one_sec_before_v2 = pub_v2.effective_from - timedelta(seconds=1)
            await session.execute(
                text(
                    "INSERT INTO cgv_source_snapshots "
                    "(id, cinema_id, session_id, show_date, retrieved_at, source_payload_json, diagnostics_json, created_at) "
                    "VALUES (:id, '006', '2009', '2026-11-23', :ts, '{}'::jsonb, '{}'::jsonb, :ts)"
                ),
                {"id": test_premature_snap, "ts": one_sec_before_v2},
            )
            await SnapshotRoomContextRepository().create_context(
                session,
                source_snapshot_id=test_premature_snap,
                cinema_id="006",
                session_id="2009",
                show_date="2026-11-23",
                resolution_status=RoomResolutionStatus.RESOLVED,
                cgv_room_label="Cinema 1",
                resolved_room_id=r_manual.id,
                resolved_model_version_id=v2.id,
                publication_id=pub_v2.id,
                created_at=one_sec_before_v2,
            )
            await session.commit()

            with pytest.raises(AssetDeliveryForbiddenError, match="not effective"):
                await issue_historical_snapshot_asset_token(
                    session,
                    snapshot_id=test_premature_snap,
                    secret="test-secret",
                )

        # 10. Failure during provenance persistence rolls back complete snapshot transaction
        failing_ctx_repo = MagicMock()
        failing_ctx_repo.create_context = AsyncMock(
            side_effect=RoomPersistenceError("Simulated JSONB provenance persistence error")
        )
        failing_res_svc = RoomResolutionService(context_repo=failing_ctx_repo)
        snap_svc_rb = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=PricingConfigRepository(),
            snapshot_repo=SnapshotRepository(),
            room_resolution_service=failing_res_svc,
            schedule_bridge=bridge,
            cgv_room_resolution_service=cgv_res_svc,
        )
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            with pytest.raises(RoomPersistenceError):
                await snap_svc_rb.fetch_and_create_snapshot(
                    session, cinema_id="006", session_id="2001", show_date="2026-11-23"
                )
            # Only the 1 original snapshot for session 2001 exists; rolled-back tx left 0 rows
            rows_2001 = (
                await session.execute(
                    select(CGVSourceSnapshotRecord).where(
                        CGVSourceSnapshotRecord.session_id == "2001"
                    )
                )
            ).scalars().all()
            assert len(rows_2001) == 1

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
