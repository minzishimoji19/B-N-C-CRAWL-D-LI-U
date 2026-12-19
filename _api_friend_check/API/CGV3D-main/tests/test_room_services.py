"""Comprehensive unit and PostgreSQL integration tests for Sprint 1B.1.3 Repository & Service Layer."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import insert, select, text

from app.core.config import get_settings
from app.db.base import Base
from app.db.models.room import CinemaRoomRecord
from app.db.session import DatabaseManager
from app.exceptions.room_exceptions import (
    InvalidLifecycleTransitionError,
    InvalidRoomModelRelationshipError,
    MappingValidationError,
    PublicationNotEligibleError,
    RoomAlreadyExistsError,
    RoomNotFoundError,
    VersionImmutableError,
)
from app.integrations.cgv.models import SeatMapResponse
from app.integrations.cgv.normalizer import CGVNormalizer
from app.repositories import (
    PublicationRepository,
    RoomModelRepository,
    RoomRepository,
    SeatAnchorRepository,
    SeatMappingRepository,
    SnapshotRoomContextRepository,
)
from app.services.pricing import PricingConfigRepository, PricingService
from app.services.publication_service import PublicationService
from app.services.room_resolution_service import (
    RoomResolutionService,
    normalize_room_label,
)
from app.services.room_service import RoomService
from app.services.rooms.models import (
    MappingConfidence,
    ModelVersionStatus,
    RoomResolutionStatus,
    ScreenType,
    SeatTypeHint,
)
from app.services.snapshots import SnapshotRepository, SnapshotService

VALID_SHA256 = "a" * 64
VALID_SHA256_V2 = "b" * 64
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
                        "seat_type_color": "#ab9c90",
                        "status": "Empty",
                        "price": 79000,
                        "real_price": 79000,
                        "name": "Standard",
                        "combo": 1,
                        "couple_code": None,
                    }
                ],
            }
        ]
    )


# ---------------------------------------------------------------------------
# Unit Tests: Label Normalization
# ---------------------------------------------------------------------------

def test_normalize_room_label_rules() -> None:
    """Verify whitespace trimming, collapsing, and Unicode case-folding."""
    assert normalize_room_label("  Cinema 1  ") == "cinema 1"
    assert normalize_room_label("CINEMA\t\u00a0  1") == "cinema 1"
    assert normalize_room_label("Rạp   2 -   IMAX") == "rạp 2 - imax"
    assert normalize_room_label("   ") == ""
    assert normalize_room_label(None) == ""


# ---------------------------------------------------------------------------
# PostgreSQL Integration Tests: Repositories, Immutability, Concurrency,
# Publication, and SnapshotRoomContext
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.asyncio
async def test_room_services_immutability_publication_concurrency_and_snapshots(
    tmp_path: Path,
) -> None:
    """Full PostgreSQL integration suite covering repositories, services, locking, and snapshot integration."""
    settings = get_settings()
    schema_name = "room_svc_test_tmp"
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

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # ------------------------------------------------------------------
        # 1. Room, Model, Version, Anchor, Mapping CRUD while DRAFT
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            room1 = await room_svc.create_room(
                session,
                cinema_id="014",
                room_code="cinema-1",
                display_name="Cinema 1",
                cgv_room_label="Cinema 1",
                screen_type=ScreenType.STANDARD,
                total_physical_seats=120,
            )
            room2 = await room_svc.create_room(
                session,
                cinema_id="014",
                room_code="cinema-2",
                display_name="Cinema 2",
                cgv_room_label="Cinema 2",
                screen_type=ScreenType.IMAX,
            )

            # Duplicate room_code rejected
            with pytest.raises(RoomAlreadyExistsError):
                await room_svc.create_room(
                    session,
                    cinema_id="014",
                    room_code="cinema-1",
                    display_name="Dup",
                    cgv_room_label="Cinema 99",
                )

            # Create RoomModel for room1
            model1 = await room_svc.create_room_model(
                session, room_id=room1.id, name="Cinema 1 Twin"
            )

            # Create DRAFT v1
            v1 = await room_svc.create_model_version(
                session,
                room_model_id=model1.id,
                asset_uri="s3://models/014/cinema-1/v1.glb",
                asset_file_size_bytes=2048000,
                asset_sha256=VALID_SHA256,
                coordinate_system=COORD_SYS,
            )
            assert v1.version_number == 1
            assert v1.status == ModelVersionStatus.DRAFT
            assert v1.validated_at is None

            # Update DRAFT metadata succeeds
            v1 = await room_svc.update_draft_version(
                session, v1.id, asset_file_size_bytes=2050000
            )
            assert v1.asset_file_size_bytes == 2050000

            # Anchor CRUD on DRAFT succeeds
            a1 = await room_svc.add_seat_anchor(
                session,
                model_version_id=v1.id,
                anchor_key="A-01",
                row_label="A",
                seat_label="1",
                position_x=1.5,
                position_y=0.2,
                position_z=5.0,
                seat_type_hint=SeatTypeHint.STANDARD,
            )
            a1 = await room_svc.update_seat_anchor(session, a1.id, position_x=1.6)
            assert a1.position_x == 1.6

            a_temp = await room_svc.add_seat_anchor(
                session,
                model_version_id=v1.id,
                anchor_key="A-TEMP",
                row_label="A",
                seat_label="99",
                position_x=9.0,
                position_y=0.2,
                position_z=5.0,
            )
            await room_svc.delete_seat_anchor(session, a_temp.id)

            # Mapping CRUD on DRAFT succeeds
            m1 = await room_svc.add_seat_mapping(
                session,
                model_version_id=v1.id,
                anchor_id=a1.id,
                cgv_areacode="00100101",
                cgv_row_label="A",
                cgv_seat_number="1",
            )
            m1 = await room_svc.update_seat_mapping(
                session, m1.id, mapping_confidence=MappingConfidence.MANUAL
            )
            assert m1.mapping_confidence == MappingConfidence.MANUAL

            # Cannot deprecate a DRAFT version
            with pytest.raises(InvalidLifecycleTransitionError):
                await room_svc.deprecate_model_version(session, v1.id)

            # Cannot publish a DRAFT version
            with pytest.raises(PublicationNotEligibleError):
                await pub_svc.publish_version(
                    session,
                    room_id=room1.id,
                    model_version_id=v1.id,
                    published_by="op1",
                    publication_reason="should fail",
                )

            # Validate v1 -> freezes v1
            v1_val = await room_svc.validate_model_version(session, v1.id)
            assert v1_val.status == ModelVersionStatus.VALIDATED
            assert v1_val.validated_at is not None
            await session.commit()

        # ------------------------------------------------------------------
        # 2. Immutability Enforcement after VALIDATED
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            with pytest.raises(VersionImmutableError):
                await room_svc.update_draft_version(
                    session, v1.id, asset_uri="s3://hacked.glb"
                )
            with pytest.raises(VersionImmutableError):
                await room_svc.add_seat_anchor(
                    session,
                    model_version_id=v1.id,
                    anchor_key="A-02",
                    row_label="A",
                    seat_label="2",
                    position_x=2.0,
                    position_y=0.2,
                    position_z=5.0,
                )
            with pytest.raises(VersionImmutableError):
                await room_svc.update_seat_anchor(session, a1.id, position_x=99.0)
            with pytest.raises(VersionImmutableError):
                await room_svc.delete_seat_anchor(session, a1.id)
            with pytest.raises(VersionImmutableError):
                await room_svc.add_seat_mapping(
                    session,
                    model_version_id=v1.id,
                    anchor_id=a1.id,
                    cgv_areacode="999",
                    cgv_row_label="A",
                    cgv_seat_number="99",
                )
            with pytest.raises(VersionImmutableError):
                await room_svc.update_seat_mapping(
                    session, m1.id, cgv_areacode="999"
                )
            with pytest.raises(VersionImmutableError):
                await room_svc.delete_seat_mapping(session, m1.id)

        # ------------------------------------------------------------------
        # 3. REJECTED and DEPRECATED Lifecycle & Immutability
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            v_rej = await room_svc.create_model_version(
                session,
                room_model_id=model1.id,
                asset_uri="s3://models/014/cinema-1/v_rej.glb",
                asset_file_size_bytes=1024,
                asset_sha256=VALID_SHA256,
                coordinate_system=COORD_SYS,
            )
            v_rej = await room_svc.reject_model_version(session, v_rej.id)
            assert v_rej.status == ModelVersionStatus.REJECTED
            assert v_rej.validated_at is None

            with pytest.raises(VersionImmutableError):
                await room_svc.update_draft_version(session, v_rej.id, asset_file_size_bytes=999)
            with pytest.raises(InvalidLifecycleTransitionError):
                await room_svc.validate_model_version(session, v_rej.id)
            with pytest.raises(PublicationNotEligibleError):
                await pub_svc.publish_version(
                    session,
                    room_id=room1.id,
                    model_version_id=v_rej.id,
                    published_by="op1",
                    publication_reason="rejected",
                )

            # Create v2 (VALIDATED) and v3 (VALIDATED then DEPRECATED)
            v2 = await room_svc.create_model_version(
                session,
                room_model_id=model1.id,
                asset_uri="s3://models/014/cinema-1/v2.glb",
                asset_file_size_bytes=2048000,
                asset_sha256=VALID_SHA256_V2,
                coordinate_system=COORD_SYS,
            )
            a2 = await room_svc.add_seat_anchor(
                session,
                model_version_id=v2.id,
                anchor_key="A-01",
                row_label="A",
                seat_label="1",
                position_x=1.5,
                position_y=0.2,
                position_z=5.0,
            )
            await room_svc.add_seat_mapping(
                session,
                model_version_id=v2.id,
                anchor_id=a2.id,
                cgv_areacode="00100101",
                cgv_row_label="A",
                cgv_seat_number="1",
            )
            v2 = await room_svc.validate_model_version(session, v2.id)

            # Cross-version mapping check (a1 belongs to v1, not v2)
            v_draft_cross = await room_svc.create_model_version(
                session,
                room_model_id=model1.id,
                asset_uri="s3://models/014/cinema-1/v3.glb",
                asset_file_size_bytes=2048000,
                asset_sha256=VALID_SHA256_V2,
                coordinate_system=COORD_SYS,
            )
            with pytest.raises(MappingValidationError):
                await room_svc.add_seat_mapping(
                    session,
                    model_version_id=v_draft_cross.id,
                    anchor_id=a1.id, # belongs to v1!
                    cgv_areacode="00100101",
                    cgv_row_label="A",
                    cgv_seat_number="1",
                )
            v_dep = await room_svc.validate_model_version(session, v_draft_cross.id)
            v_dep = await room_svc.deprecate_model_version(session, v_dep.id)
            assert v_dep.status == ModelVersionStatus.DEPRECATED
            assert v_dep.validated_at is not None

            with pytest.raises(PublicationNotEligibleError):
                await pub_svc.publish_version(
                    session,
                    room_id=room1.id,
                    model_version_id=v_dep.id,
                    published_by="op1",
                    publication_reason="deprecated",
                )
            await session.commit()

        # ------------------------------------------------------------------
        # 4. Concurrent TOCTOU Test: validate_model_version vs add_seat_anchor
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            v_toctou = await room_svc.create_model_version(
                session,
                room_model_id=model1.id,
                asset_uri="s3://models/014/cinema-1/v_toctou.glb",
                asset_file_size_bytes=1024,
                asset_sha256=VALID_SHA256,
                coordinate_system=COORD_SYS,
            )
            await session.commit()

        async def _worker_validate() -> str:
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                await room_svc.validate_model_version(s, v_toctou.id)
                await s.commit()
                return "validated"

        async def _worker_add_anchor() -> str:
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                try:
                    await room_svc.add_seat_anchor(
                        s,
                        model_version_id=v_toctou.id,
                        anchor_key="T-01",
                        row_label="T",
                        seat_label="1",
                        position_x=0.0,
                        position_y=0.0,
                        position_z=5.0,
                    )
                    await s.commit()
                    return "anchor_added"
                except VersionImmutableError:
                    await s.rollback()
                    return "rejected_immutable"

        res_val, res_anc = await asyncio.gather(_worker_validate(), _worker_add_anchor())
        assert res_val == "validated"
        assert res_anc in ("anchor_added", "rejected_immutable")

        # ------------------------------------------------------------------
        # 5. Publication Service, History & Concurrent Publication
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Cross-room publication rejected
            with pytest.raises(InvalidRoomModelRelationshipError):
                await pub_svc.publish_version(
                    session,
                    room_id=room2.id,
                    model_version_id=v1.id, # belongs to room1!
                    published_by="op1",
                    publication_reason="cross room",
                )

            # Publish v1 for room1
            pub1 = await pub_svc.publish_version(
                session,
                room_id=room1.id,
                model_version_id=v1.id,
                published_by="op1",
                publication_reason="Initial release",
            )
            assert pub1.is_current is True
            assert pub1.effective_to is None
            await session.commit()

        # Failed publication does NOT corrupt existing current publication (pub1)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            with pytest.raises(PublicationNotEligibleError):
                await pub_svc.publish_version(
                    session,
                    room_id=room1.id,
                    model_version_id=v_dep.id,
                    published_by="op1",
                    publication_reason="should fail",
                )
            curr = await pub_svc.get_current_publication(session, room1.id)
            assert curr is not None
            assert curr.id == pub1.id

        # Concurrent publications on room1 (both trying to publish v2)
        async def _worker_publish(op_name: str) -> UUID:
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                p = await pub_svc.publish_version(
                    s,
                    room_id=room1.id,
                    model_version_id=v2.id,
                    published_by=op_name,
                    publication_reason=f"Concurrent {op_name}",
                )
                await s.commit()
                return p.id

        p_id_a, p_id_b = await asyncio.gather(
            _worker_publish("opA"), _worker_publish("opB")
        )
        assert p_id_a != p_id_b

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            curr_after = await pub_svc.get_current_publication(session, room1.id)
            assert curr_after is not None
            assert curr_after.id in (p_id_a, p_id_b)
            assert curr_after.model_version_id == v2.id

            history = await pub_svc.list_publication_history(session, room1.id)
            assert len(history) == 3  # pub1 + opA + opB
            assert sum(1 for h in history if h.is_current) == 1

            # Rollback/republish v1 as current for snapshot tests below
            pub_v1_active = await pub_svc.publish_version(
                session,
                room_id=room1.id,
                model_version_id=v1.id,
                published_by="op_snap",
                publication_reason="Restore v1 for snapshot test",
            )
            await session.commit()

        # ------------------------------------------------------------------
        # 6. SnapshotService Integration, Historical Consistency & CGV Isolation
        # ------------------------------------------------------------------
        pricing_repo = PricingConfigRepository()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await pricing_repo.set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="test config",
            )
            await session.commit()

        cgv_session_mgr = MagicMock()
        cgv_session_mgr.get_seatmap_with_session = AsyncMock(return_value=_sample_seatmap())

        snap_svc = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=pricing_repo,
            snapshot_repo=SnapshotRepository(),
            room_resolution_service=res_svc,
        )

        # 6a. Create snapshot with normalized room label matching room1 ("  CINEMA   1 ")
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bundle_with_room = await snap_svc.fetch_and_create_snapshot(
                session,
                cinema_id="014",
                session_id="9001",
                show_date="2026-11-23",
                cgv_room_label="  CINEMA\t  1 ",
            )
            await session.commit()

        assert bundle_with_room.room_context is not None
        assert bundle_with_room.room_context.resolution_status == RoomResolutionStatus.RESOLVED
        assert bundle_with_room.room_context.resolved_room_id == room1.id
        assert bundle_with_room.room_context.resolved_model_version_id == v1.id
        assert bundle_with_room.room_context.publication_id == pub_v1_active.id

        # 6b. Publish a NEWER version (v2) for room1
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await pub_svc.publish_version(
                session,
                room_id=room1.id,
                model_version_id=v2.id,
                published_by="op_new",
                publication_reason="Upgrade to v2",
            )
            await session.commit()

        # 6c. Retrieve old snapshot via GET -> MUST still point to v1 & NEVER call CGV!
        cgv_session_mgr.get_seatmap_with_session.reset_mock()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            fetched_old = await snap_svc.get_snapshot(
                session, source_snapshot_id=bundle_with_room.source_snapshot_id
            )
            resolution_old = await res_svc.get_resolution_for_snapshot(
                session, source_snapshot_id=bundle_with_room.source_snapshot_id
            )

        cgv_session_mgr.get_seatmap_with_session.assert_not_called()
        assert fetched_old.room_context is not None
        assert fetched_old.room_context.resolved_model_version_id == v1.id
        assert fetched_old.room_context.publication_id == pub_v1_active.id
        assert resolution_old is not None
        assert resolution_old.has_3d_model is True
        assert resolution_old.model_version is not None
        assert resolution_old.model_version.id == v1.id
        assert len(resolution_old.anchors) == 1
        assert len(resolution_old.mappings) == 1

        # 6d. Create snapshot WITHOUT room label -> UNRESOLVED, never fabricates room
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bundle_unresolved = await snap_svc.fetch_and_create_snapshot(
                session,
                cinema_id="014",
                session_id="9002",
                show_date="2026-11-23",
                cgv_room_label=None,
            )
            await session.commit()

        assert bundle_unresolved.room_context is not None
        assert bundle_unresolved.room_context.resolution_status == RoomResolutionStatus.UNRESOLVED
        assert bundle_unresolved.room_context.resolved_room_id is None
        assert bundle_unresolved.room_context.resolved_model_version_id is None
        assert bundle_unresolved.room_context.publication_id is None

        # 6e. Create snapshot for registered room WITHOUT any publication (room2) -> RESOLVED, 2D fallback
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bundle_no_pub = await snap_svc.fetch_and_create_snapshot(
                session,
                cinema_id="014",
                session_id="9003",
                show_date="2026-11-23",
                cgv_room_label="Cinema 2",
            )
            await session.commit()

        assert bundle_no_pub.room_context is not None
        assert bundle_no_pub.room_context.resolution_status == RoomResolutionStatus.RESOLVED
        assert bundle_no_pub.room_context.resolved_room_id == room2.id
        assert bundle_no_pub.room_context.resolved_model_version_id is None
        assert bundle_no_pub.room_context.publication_id is None

        # 6f. Ambiguous room resolution (two rooms in same cinema with different raw strings normalizing identically)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await room_svc.create_room(
                session,
                cinema_id="014",
                room_code="cinema-ambig-a",
                display_name="Ambig A",
                cgv_room_label="Gold Class",
            )
            await room_svc.create_room(
                session,
                cinema_id="014",
                room_code="cinema-ambig-b",
                display_name="Ambig B",
                cgv_room_label="gold  class",
            )
            res_room, res_status = await res_svc.resolve_room_by_label(
                session, cinema_id="014", room_label="GOLD CLASS"
            )
            assert res_room is None
            assert res_status == RoomResolutionStatus.AMBIGUOUS

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
