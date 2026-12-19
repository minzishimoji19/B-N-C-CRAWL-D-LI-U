"""Comprehensive PostgreSQL integration and safety tests for CGVRoomResolutionService (Sprint 1B.3.2)."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock
from uuid import uuid4

from alembic import command
from alembic.config import Config
import httpx
import pytest
from sqlalchemy import insert, select, text
from sqlalchemy.exc import OperationalError

from app.core.config import get_settings
from app.db.models.room import CGVRoomMappingRecord, CinemaRoomRecord
from app.db.session import DatabaseManager
from app.repositories.room_mapping_repository import RoomMappingRepository
from app.repositories.room_repository import RoomRepository
from app.services.rooms.models import RoomMappingStatus, RoomMappingType
from app.services.rooms.normalization import normalize_cgv_room_label
from app.services.rooms.resolution import (
    CONFIDENCE_SYSTEM_MIGRATED_RAW,
    CGVRoomResolutionResult,
    CGVRoomResolutionService,
    RoomLabelResolutionOutcome,
    RoomResolutionMatchMethod,
)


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


@pytest.mark.integration
@pytest.mark.asyncio
async def test_room_resolution_precedence_scoping_and_safety(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify all 17 Sprint 1B.3.2 resolution requirements against real PostgreSQL constraints."""
    # Guarantee ZERO network calls occur during resolution
    def _forbid_network(*args, **kwargs):  # type: ignore[no-untyped-def]
        raise AssertionError("CGV or external HTTP network call is strictly forbidden during room resolution!")

    monkeypatch.setattr(httpx.AsyncClient, "request", _forbid_network)
    monkeypatch.setattr(httpx.Client, "request", _forbid_network)

    settings = get_settings()
    schema_name = "room_res_1b32_test_tmp"
    setup_mgr = DatabaseManager(settings.DATABASE_URL)

    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path, schema_name)
    test_mgr = DatabaseManager(settings.DATABASE_URL)
    mapping_repo = RoomMappingRepository()
    room_repo = RoomRepository()
    service = CGVRoomResolutionService(mapping_repo=mapping_repo, room_repo=room_repo)

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        now = datetime.now(timezone.utc)
        c1_room_std = uuid4()
        c1_room_imax = uuid4()
        c1_room_gc = uuid4()
        c1_room_mig = uuid4()
        c1_room_alias_target = uuid4()
        c1_room_conflict_a = uuid4()
        c1_room_conflict_b = uuid4()
        c1_room_suspended = uuid4()
        c1_room_deprecated = uuid4()
        c1_room_inactive = uuid4()
        c1_room_ambig_a = uuid4()
        c1_room_ambig_b = uuid4()
        c2_room_std = uuid4()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.execute(
                insert(CinemaRoomRecord).values([
                    {
                        "id": c1_room_std,
                        "cinema_id": "001",
                        "room_code": "cin-1",
                        "display_name": "Cinema 1",
                        "cgv_room_label": "Cinema 1",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_imax,
                        "cinema_id": "001",
                        "room_code": "cin-1-imax",
                        "display_name": "Cinema 1 IMAX",
                        "cgv_room_label": "Cinema 1 IMAX",
                        "screen_type": "IMAX",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_gc,
                        "cinema_id": "001",
                        "room_code": "cin-2-gc",
                        "display_name": "Room 2 Gold Class",
                        "cgv_room_label": "Room 2 Gold Class",
                        "screen_type": "GOLD_CLASS",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_mig,
                        "cinema_id": "001",
                        "room_code": "cin-3",
                        "display_name": "Cinema 3",
                        "cgv_room_label": "Cinema 3",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_alias_target,
                        "cinema_id": "001",
                        "room_code": "cin-4",
                        "display_name": "Cinema 4",
                        "cgv_room_label": "Cinema 4",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_conflict_a,
                        "cinema_id": "001",
                        "room_code": "cin-5a",
                        "display_name": "Cinema 5A",
                        "cgv_room_label": "Cinema 5",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_conflict_b,
                        "cinema_id": "001",
                        "room_code": "cin-5b",
                        "display_name": "Cinema 5B",
                        "cgv_room_label": "Cinema 05",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_suspended,
                        "cinema_id": "001",
                        "room_code": "cin-6",
                        "display_name": "Cinema 6",
                        "cgv_room_label": "Cinema 6",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_deprecated,
                        "cinema_id": "001",
                        "room_code": "cin-7",
                        "display_name": "Cinema 7",
                        "cgv_room_label": "Cinema 7",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_inactive,
                        "cinema_id": "001",
                        "room_code": "cin-8",
                        "display_name": "Cinema 8",
                        "cgv_room_label": "Cinema 8",
                        "screen_type": "STANDARD",
                        "is_active": False,
                    },
                    {
                        "id": c1_room_ambig_a,
                        "cinema_id": "001",
                        "room_code": "cin-9a",
                        "display_name": "Cinema 9A",
                        "cgv_room_label": "Cinema 9",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c1_room_ambig_b,
                        "cinema_id": "001",
                        "room_code": "cin-9b",
                        "display_name": "Cinema 9B",
                        "cgv_room_label": "Phòng 09",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                    {
                        "id": c2_room_std,
                        "cinema_id": "002",
                        "room_code": "cin-1",
                        "display_name": "Cinema 1 (C2)",
                        "cgv_room_label": "Cinema 1",
                        "screen_type": "STANDARD",
                        "is_active": True,
                    },
                ])
            )

            # Seed mappings
            # 1. Exact raw ACTIVE EXACT_AUTO for Cinema 1 in cinema 001
            m_exact_auto = await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1").normalized_key,
                room_id=c1_room_std,
                mapping_type=RoomMappingType.EXACT_AUTO,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
            )

            # 2. MANUAL_VERIFIED mapping for Cinema 1 IMAX
            m_manual_imax = await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 1 IMAX",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1 IMAX").normalized_key,
                room_id=c1_room_imax,
                mapping_type=RoomMappingType.MANUAL_VERIFIED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                verified_by="admin@cgv3d",
                verified_at=now,
            )

            # 3. SYSTEM_MIGRATED mapping for Cinema 3 (with legacy migration-0004 normalized key "cinema 3")
            m_sys_migrated = await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 3",
                normalized_cgv_room_label="cinema 3",
                room_id=c1_room_mig,
                mapping_type=RoomMappingType.SYSTEM_MIGRATED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                verified_by="system_migration_0004",
                verified_at=now,
            )

            # 4. Verified ALIAS mapping for Cinema 4 (stored under normalized key room-num-4)
            m_verified_alias = await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Phòng 04",
                normalized_cgv_room_label=normalize_cgv_room_label("Phòng 04").normalized_key,
                room_id=c1_room_alias_target,
                mapping_type=RoomMappingType.ALIAS,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=0.95,
                verified_by="admin@cgv3d",
                verified_at=now,
            )

            # 5. Unverified ALIAS mapping for Room 2 Gold Class (verified_by=None -> must NOT resolve at Level 2)
            await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Room 2 Gold Class",
                normalized_cgv_room_label=normalize_cgv_room_label("Room 2 Gold Class").normalized_key,
                room_id=c1_room_gc,
                mapping_type=RoomMappingType.ALIAS,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=0.8,
                verified_by=None,
                verified_at=None,
            )

            # 6. CONFLICT mappings for Cinema 5
            await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 5",
                normalized_cgv_room_label="room-num-5",
                room_id=c1_room_conflict_a,
                mapping_type=RoomMappingType.SYSTEM_MIGRATED,
                status=RoomMappingStatus.CONFLICT,
                confidence_score=0.5,
            )
            await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 05",
                normalized_cgv_room_label="room-num-5",
                room_id=c1_room_conflict_b,
                mapping_type=RoomMappingType.SYSTEM_MIGRATED,
                status=RoomMappingStatus.CONFLICT,
                confidence_score=0.5,
            )

            # 7. SUSPENDED mapping for Cinema 6
            await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 6",
                normalized_cgv_room_label="room-num-6",
                room_id=c1_room_suspended,
                mapping_type=RoomMappingType.MANUAL_VERIFIED,
                status=RoomMappingStatus.SUSPENDED,
                confidence_score=1.0,
            )

            # 8. DEPRECATED mapping for Cinema 7
            await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 7",
                normalized_cgv_room_label="room-num-7",
                room_id=c1_room_deprecated,
                mapping_type=RoomMappingType.MANUAL_VERIFIED,
                status=RoomMappingStatus.DEPRECATED,
                confidence_score=1.0,
            )

            # 9. ACTIVE mapping pointing to inactive room (Cinema 8)
            await mapping_repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 8",
                normalized_cgv_room_label="room-num-8",
                room_id=c1_room_inactive,
                mapping_type=RoomMappingType.MANUAL_VERIFIED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                verified_by="admin@cgv3d",
                verified_at=now,
            )

            await session.commit()

            # Snapshot mapping rows before resolution to prove zero mutations
            before_rows = list(
                (
                    await session.execute(
                        select(CGVRoomMappingRecord).order_by(CGVRoomMappingRecord.id.asc())
                    )
                )
                .scalars()
                .all()
            )
            before_state = [
                (r.id, r.status, r.mapping_type, r.raw_cgv_room_label, r.room_id, r.updated_at)
                for r in before_rows
            ]

            # ------------------------------------------------------------------
            # Test 1: Exact raw match in the correct cinema
            # ------------------------------------------------------------------
            r1 = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 1"
            )
            assert isinstance(r1, CGVRoomResolutionResult)
            assert r1.outcome == RoomLabelResolutionOutcome.RESOLVED
            assert r1.resolved_room_id == c1_room_std
            assert r1.matched_mapping_id == m_exact_auto.id
            assert r1.mapping_type == RoomMappingType.EXACT_AUTO
            assert r1.match_method == RoomResolutionMatchMethod.EXACT_RAW
            assert r1.confidence_score == 0.90

            # ------------------------------------------------------------------
            # Test 2: Exact raw match in the wrong cinema must NOT resolve
            # (Cinema 002 has no mapping for "Cinema 1 IMAX", only Cinema 001 does)
            # ------------------------------------------------------------------
            r2 = await service.resolve_room_label(
                session, cinema_id="002", raw_cgv_room_label="Cinema 1 IMAX"
            )
            assert r2.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r2.resolved_room_id is None
            assert r2.candidate_room_ids == ()

            # ------------------------------------------------------------------
            # Test 3: Verified manual mapping (Level 1 exact raw & Level 2 normalized)
            # ------------------------------------------------------------------
            r3_exact = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 1 IMAX"
            )
            assert r3_exact.outcome == RoomLabelResolutionOutcome.RESOLVED
            assert r3_exact.resolved_room_id == c1_room_imax
            assert r3_exact.matched_mapping_id == m_manual_imax.id
            assert r3_exact.mapping_type == RoomMappingType.MANUAL_VERIFIED
            assert r3_exact.match_method == RoomResolutionMatchMethod.EXACT_RAW
            assert r3_exact.confidence_score == 1.0

            r3_norm = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Phòng 01 IMAX"
            )
            assert r3_norm.outcome == RoomLabelResolutionOutcome.RESOLVED
            assert r3_norm.resolved_room_id == c1_room_imax
            assert r3_norm.mapping_type == RoomMappingType.MANUAL_VERIFIED
            assert r3_norm.match_method == RoomResolutionMatchMethod.VERIFIED_ALIAS
            assert r3_norm.confidence_score == 0.95

            # ------------------------------------------------------------------
            # Test 4: Verified alias resolves at Level 2; unverified alias does NOT
            # ------------------------------------------------------------------
            r4_verified = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 04"
            )
            assert r4_verified.outcome == RoomLabelResolutionOutcome.RESOLVED
            assert r4_verified.resolved_room_id == c1_room_alias_target
            assert r4_verified.matched_mapping_id == m_verified_alias.id
            assert r4_verified.mapping_type == RoomMappingType.ALIAS
            assert r4_verified.match_method == RoomResolutionMatchMethod.VERIFIED_ALIAS
            assert r4_verified.confidence_score == 0.90

            # Unverified alias for Room 2 Gold Class queried with variant "Phòng 02 Gold Class"
            r4_unverified = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Phòng 02 Gold Class"
            )
            assert r4_unverified.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r4_unverified.resolved_room_id is None
            assert r4_unverified.match_method == RoomResolutionMatchMethod.NORMALIZED_CANDIDATE
            assert r4_unverified.candidate_room_ids == (c1_room_gc,)
            assert r4_unverified.confidence_score == 0.0

            # ------------------------------------------------------------------
            # Test 5: SYSTEM_MIGRATED provenance is preserved (never silently upgraded)
            # ------------------------------------------------------------------
            r5_exact = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 3"
            )
            assert r5_exact.outcome == RoomLabelResolutionOutcome.RESOLVED
            assert r5_exact.resolved_room_id == c1_room_mig
            assert r5_exact.matched_mapping_id == m_sys_migrated.id
            assert r5_exact.mapping_type == RoomMappingType.SYSTEM_MIGRATED
            assert r5_exact.confidence_score == CONFIDENCE_SYSTEM_MIGRATED_RAW
            assert "SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE" in r5_exact.warnings

            # Normalized variant of SYSTEM_MIGRATED must NOT auto-resolve
            r5_norm = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Phòng 03"
            )
            assert r5_norm.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r5_norm.resolved_room_id is None
            assert r5_norm.mapping_type == RoomMappingType.SYSTEM_MIGRATED
            assert r5_norm.candidate_room_ids == (c1_room_mig,)
            assert "SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE" in r5_norm.warnings

            # ------------------------------------------------------------------
            # Test 6: Normalized candidate without verification does NOT auto-resolve
            # ("Phòng 01" normalizes to "room-num-1", matching EXACT_AUTO "Cinema 1")
            # ------------------------------------------------------------------
            r6 = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Phòng 01"
            )
            assert r6.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r6.resolved_room_id is None
            assert r6.match_method == RoomResolutionMatchMethod.NORMALIZED_CANDIDATE
            assert r6.candidate_room_ids == (c1_room_std,)
            assert r6.confidence_score == 0.0
            assert "UNVERIFIED_NORMALIZED_CANDIDATE" in r6.warnings

            # ------------------------------------------------------------------
            # Test 7: Multiple candidates produce AMBIGUOUS
            # (Rooms cin-9a "Cinema 9" and cin-9b "Phòng 09" both normalize to room-num-9)
            # ------------------------------------------------------------------
            r7 = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Room 09"
            )
            assert r7.outcome == RoomLabelResolutionOutcome.AMBIGUOUS
            assert r7.resolved_room_id is None
            assert set(r7.candidate_room_ids) == {c1_room_ambig_a, c1_room_ambig_b}
            assert r7.confidence_score == 0.0
            assert "MULTIPLE_NORMALIZED_CANDIDATES" in r7.warnings

            # ------------------------------------------------------------------
            # Test 8: CONFLICT mapping produces CONFLICT
            # ------------------------------------------------------------------
            r8_raw = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 5"
            )
            assert r8_raw.outcome == RoomLabelResolutionOutcome.CONFLICT
            assert r8_raw.resolved_room_id is None
            assert set(r8_raw.candidate_room_ids) == {c1_room_conflict_a, c1_room_conflict_b}
            assert "CONFLICTING_MAPPING" in r8_raw.warnings

            r8_norm = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Phòng 05"
            )
            assert r8_norm.outcome == RoomLabelResolutionOutcome.CONFLICT
            assert r8_norm.resolved_room_id is None

            # ------------------------------------------------------------------
            # Test 9: SUSPENDED mapping does not resolve
            # ------------------------------------------------------------------
            r9 = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 6"
            )
            assert r9.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r9.resolved_room_id is None
            assert "SUSPENDED_MAPPING_IGNORED" in r9.warnings

            # ------------------------------------------------------------------
            # Test 10: DEPRECATED mapping does not resolve
            # ------------------------------------------------------------------
            r10 = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 7"
            )
            assert r10.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r10.resolved_room_id is None
            assert "DEPRECATED_MAPPING_IGNORED" in r10.warnings

            # ------------------------------------------------------------------
            # Test 11: No candidate produces UNRESOLVED
            # ------------------------------------------------------------------
            r11 = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 99"
            )
            assert r11.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r11.resolved_room_id is None
            assert r11.match_method == RoomResolutionMatchMethod.NONE
            assert r11.candidate_room_ids == ()

            # ------------------------------------------------------------------
            # Test 12: Empty / None label & empty cinema_id produce controlled results
            # ------------------------------------------------------------------
            r12_empty = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="   "
            )
            assert r12_empty.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert "EMPTY_LABEL" in r12_empty.warnings

            r12_none = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label=None
            )
            assert r12_none.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert "NULL_LABEL" in r12_none.warnings

            r12_cinema = await service.resolve_room_label(
                session, cinema_id="", raw_cgv_room_label="Cinema 1"
            )
            assert r12_cinema.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert "EMPTY_CINEMA_ID" in r12_cinema.warnings

            # ------------------------------------------------------------------
            # Test 13: Unknown technical suffix does NOT get stripped
            # ("Cinema 1 Platinum" must NOT match "Cinema 1")
            # ------------------------------------------------------------------
            r13 = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 1 Platinum"
            )
            assert r13.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r13.normalized_key == "room-num-1-platinum"
            assert r13.resolved_room_id is None
            assert r13.candidate_room_ids == ()

            # ------------------------------------------------------------------
            # Test 14: Premium room must NOT collapse into standard room
            # ("Cinema 1 Atmos" must NOT match standard "Cinema 1")
            # ------------------------------------------------------------------
            r14 = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 1 Atmos"
            )
            assert r14.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r14.normalized_key == "room-num-1-atmos"
            assert r14.resolved_room_id is None
            assert r14.candidate_room_ids == ()

            # Inactive target room must NOT resolve
            r_inactive = await service.resolve_room_label(
                session, cinema_id="001", raw_cgv_room_label="Cinema 8"
            )
            assert r_inactive.outcome == RoomLabelResolutionOutcome.UNRESOLVED
            assert r_inactive.resolved_room_id is None
            assert "TARGET_ROOM_INACTIVE" in r_inactive.warnings

            # ------------------------------------------------------------------
            # Test 15: Resolution did NOT mutate any mappings in the database
            # ------------------------------------------------------------------
            after_rows = list(
                (
                    await session.execute(
                        select(CGVRoomMappingRecord).order_by(CGVRoomMappingRecord.id.asc())
                    )
                )
                .scalars()
                .all()
            )
            after_state = [
                (r.id, r.status, r.mapping_type, r.raw_cgv_room_label, r.room_id, r.updated_at)
                for r in after_rows
            ]
            assert after_state == before_state

        # ------------------------------------------------------------------
        # Test 16: New repository query methods do NOT commit independently
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            uncommitted = await mapping_repo.create_mapping(
                session,
                cinema_id="002",
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label="room-num-1",
                room_id=c2_room_std,
            )
            found_in_tx = await mapping_repo.find_by_raw_label(
                session, cinema_id="002", raw_label="Cinema 1"
            )
            assert len(found_in_tx) == 1
            assert found_in_tx[0].id == uncommitted.id
            await session.rollback()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            after_rb = await mapping_repo.find_by_raw_label(
                session, cinema_id="002", raw_label="Cinema 1"
            )
            assert len(after_rb) == 0

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()


@pytest.mark.asyncio
async def test_unexpected_database_error_propagates() -> None:
    """Unexpected database/infrastructure errors must propagate instead of becoming UNRESOLVED."""
    failing_repo = RoomMappingRepository()
    failing_repo.find_by_raw_label = AsyncMock(  # type: ignore[method-assign]
        side_effect=OperationalError("SELECT 1", {}, Exception("db connection lost"))
    )
    service = CGVRoomResolutionService(mapping_repo=failing_repo)
    dummy_session = AsyncMock()

    with pytest.raises(OperationalError):
        await service.resolve_room_label(
            dummy_session, cinema_id="001", raw_cgv_room_label="Cinema 1"
        )
