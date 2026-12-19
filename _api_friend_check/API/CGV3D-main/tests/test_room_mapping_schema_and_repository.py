"""Comprehensive schema and repository integration tests for Sprint 1B.3.1 (cgv_room_mappings)."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import ForeignKeyConstraint, UniqueConstraint, insert, select, text
from sqlalchemy.dialects.postgresql import DOUBLE_PRECISION, JSONB, UUID
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.db.base import Base
from app.db.models.room import CGVRoomMappingRecord, CinemaRoomRecord
from app.db.session import DatabaseManager
from app.repositories.room_mapping_repository import RoomMappingRepository
from app.services.rooms.models import (
    CGVRoomMapping,
    RoomMappingStatus,
    RoomMappingType,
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


# ===========================================================================
# 1. ORM Metadata Unit Tests (No Database Connection Required)
# ===========================================================================

def test_cgv_room_mappings_metadata() -> None:
    """Verify cgv_room_mappings column definitions, types, constraints, and indices in Base.metadata."""
    table = Base.metadata.tables["cgv_room_mappings"]
    assert table.c.id.primary_key is True
    assert isinstance(table.c.id.type, UUID)
    assert table.c.cinema_id.nullable is False
    assert table.c.raw_cgv_room_label.nullable is False
    assert table.c.normalized_cgv_room_label.nullable is False
    assert table.c.room_id.nullable is False
    assert table.c.mapping_type.nullable is False
    assert table.c.status.nullable is False
    assert table.c.confidence_score.nullable is False
    assert table.c.verified_by.nullable is True
    assert table.c.verified_at.nullable is True
    assert table.c.notes.nullable is True
    assert isinstance(table.c.metadata_json.type, JSONB)
    assert table.c.created_at.nullable is False
    assert table.c.updated_at.nullable is False

    # Composite FK to cinema_rooms(id, cinema_id)
    composite_fks = [c for c in table.constraints if isinstance(c, ForeignKeyConstraint)]
    assert any(
        c.name == "fk_cgv_room_mappings_room_cinema"
        and [col.name for col in c.columns] == ["room_id", "cinema_id"]
        for c in composite_fks
    )

    # Check partial unique index for active status
    idx_dict = {i.name: i for i in table.indexes}
    assert "uq_cgv_room_mappings_active_label" in idx_dict
    idx = idx_dict["uq_cgv_room_mappings_active_label"]
    assert idx.unique is True
    assert idx.dialect_options["postgresql"]["where"] is not None

    # Additional indices
    assert "ix_cgv_room_mappings_room_id" in idx_dict
    assert "ix_cgv_room_mappings_cinema_status" in idx_dict


def test_cinema_rooms_composite_unique_constraint_metadata() -> None:
    """Verify cinema_rooms includes the composite unique constraint (id, cinema_id)."""
    table = Base.metadata.tables["cinema_rooms"]
    uq_names = {c.name for c in table.constraints if isinstance(c, UniqueConstraint)}
    assert "uq_cinema_rooms_id_cinema_id" in uq_names


# ===========================================================================
# 2. PostgreSQL Schema & Migration Integration Tests (Isolated Schema)
# ===========================================================================

@pytest.mark.integration
@pytest.mark.asyncio
async def test_migration_0004_and_database_constraints(tmp_path: Path) -> None:
    """Verify Alembic migration 0004 execution, constraints, composite FK, and downgrade cleanliness."""
    settings = get_settings()
    schema_name = "room_map_schema_test_tmp"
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
        # Step 1: Upgrade to head (0001, 0002, 0003, 0004)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        async with test_mgr.engine.connect() as conn:
            await conn.execute(text(f'SET search_path TO "{schema_name}"'))
            res = await conn.execute(text(f"SELECT to_regclass('{schema_name}.cgv_room_mappings')"))
            assert res.scalar_one() is not None, "Table cgv_room_mappings was not created!"

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Setup test rooms in cinema 001 and cinema 002
            room1_c1_id = uuid4()
            room2_c1_id = uuid4()
            room1_c2_id = uuid4()

            await session.execute(
                insert(CinemaRoomRecord).values([
                    {
                        "id": room1_c1_id,
                        "cinema_id": "001",
                        "room_code": "cin-1",
                        "display_name": "Phòng 1",
                        "cgv_room_label": "Cinema 1",
                        "screen_type": "STANDARD",
                        "total_physical_seats": 100,
                    },
                    {
                        "id": room2_c1_id,
                        "cinema_id": "001",
                        "room_code": "cin-2",
                        "display_name": "Phòng 2",
                        "cgv_room_label": "Cinema 2",
                        "screen_type": "STANDARD",
                        "total_physical_seats": 120,
                    },
                    {
                        "id": room1_c2_id,
                        "cinema_id": "002",
                        "room_code": "cin-1",
                        "display_name": "Phòng 1 (Cinema 002)",
                        "cgv_room_label": "Cinema 1",
                        "screen_type": "STANDARD",
                        "total_physical_seats": 150,
                    },
                ])
            )
            await session.commit()

            # Test 1: Valid mapping creation
            map1_id = uuid4()
            await session.execute(
                insert(CGVRoomMappingRecord).values(
                    id=map1_id,
                    cinema_id="001",
                    raw_cgv_room_label="Cinema 1",
                    normalized_cgv_room_label="cinema-1",
                    room_id=room1_c1_id,
                    mapping_type="EXACT_AUTO",
                    status="ACTIVE",
                    confidence_score=1.0,
                )
            )
            await session.commit()

            # Test 2: Check constraint rejection for invalid mapping_type
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(CGVRoomMappingRecord).values(
                        id=uuid4(),
                        cinema_id="001",
                        raw_cgv_room_label="Cinema 2",
                        normalized_cgv_room_label="cinema-2",
                        room_id=room2_c1_id,
                        mapping_type="INVALID_TYPE",
                        status="ACTIVE",
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ck_cgv_room_mappings_type" in str(exc_info.value)

            # Test 3: Check constraint rejection for invalid status
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(CGVRoomMappingRecord).values(
                        id=uuid4(),
                        cinema_id="001",
                        raw_cgv_room_label="Cinema 2",
                        normalized_cgv_room_label="cinema-2",
                        room_id=room2_c1_id,
                        mapping_type="EXACT_AUTO",
                        status="INVALID_STATUS",
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ck_cgv_room_mappings_status" in str(exc_info.value)

            # Test 4: Check constraint rejection for confidence_score out of bounds
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(CGVRoomMappingRecord).values(
                        id=uuid4(),
                        cinema_id="001",
                        raw_cgv_room_label="Cinema 2",
                        normalized_cgv_room_label="cinema-2",
                        room_id=room2_c1_id,
                        confidence_score=1.5,
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ck_cgv_room_mappings_confidence" in str(exc_info.value)

            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(CGVRoomMappingRecord).values(
                        id=uuid4(),
                        cinema_id="001",
                        raw_cgv_room_label="Cinema 2",
                        normalized_cgv_room_label="cinema-2",
                        room_id=room2_c1_id,
                        confidence_score=-0.1,
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ck_cgv_room_mappings_confidence" in str(exc_info.value)

            # Test 5: Composite Foreign Key rejects mapping pointing to a room in a different cinema!
            # room1_c1_id belongs to cinema "001", but mapping claims cinema "002"
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(CGVRoomMappingRecord).values(
                        id=uuid4(),
                        cinema_id="002",  # Mismatched cinema!
                        raw_cgv_room_label="Cross Cinema Mapping",
                        normalized_cgv_room_label="cross-cinema",
                        room_id=room1_c1_id,  # Belongs to "001"
                        mapping_type="MANUAL_VERIFIED",
                        status="ACTIVE",
                    )
                )
                await session.commit()
            await session.rollback()
            assert "fk_cgv_room_mappings_room_cinema" in str(exc_info.value)

            # Test 6: Deleting a referenced room is RESTRICTED
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    text(f'DELETE FROM "{schema_name}".cinema_rooms WHERE id = :rid').bindparams(rid=room1_c1_id)
                )
                await session.commit()
            await session.rollback()
            assert "fk_cgv_room_mappings_room_cinema" in str(exc_info.value) or "violates foreign key constraint" in str(exc_info.value).lower()

            # Test 7: Partial unique index rejects duplicate ACTIVE normalized labels in same cinema
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(CGVRoomMappingRecord).values(
                        id=uuid4(),
                        cinema_id="001",
                        raw_cgv_room_label="Cinema 01 (Duplicate)",
                        normalized_cgv_room_label="cinema-1",  # Duplicate normalized key for cinema 001!
                        room_id=room2_c1_id,
                        mapping_type="ALIAS",
                        status="ACTIVE",
                    )
                )
                await session.commit()
            await session.rollback()
            assert "uq_cgv_room_mappings_active_label" in str(exc_info.value)

            # Test 8: Same normalized label is PERMITTED in DIFFERENT cinemas
            map_c2_id = uuid4()
            await session.execute(
                insert(CGVRoomMappingRecord).values(
                    id=map_c2_id,
                    cinema_id="002",
                    raw_cgv_room_label="Cinema 1",
                    normalized_cgv_room_label="cinema-1",  # Same label, different cinema
                    room_id=room1_c2_id,
                    mapping_type="EXACT_AUTO",
                    status="ACTIVE",
                )
            )
            await session.commit()

            # Test 9: Multiple CONFLICT mappings with same normalized label ARE PERMITTED in same cinema
            await session.execute(
                insert(CGVRoomMappingRecord).values([
                    {
                        "id": uuid4(),
                        "cinema_id": "001",
                        "raw_cgv_room_label": "Cinema 1 Conflicting A",
                        "normalized_cgv_room_label": "cinema-1-conflict",
                        "room_id": room1_c1_id,
                        "mapping_type": "ALIAS",
                        "status": "CONFLICT",
                        "confidence_score": 0.5,
                    },
                    {
                        "id": uuid4(),
                        "cinema_id": "001",
                        "raw_cgv_room_label": "Cinema 1 Conflicting B",
                        "normalized_cgv_room_label": "cinema-1-conflict",
                        "room_id": room2_c1_id,
                        "mapping_type": "ALIAS",
                        "status": "CONFLICT",
                        "confidence_score": 0.5,
                    },
                ])
            )
            await session.commit()

        # Step 2: Test Downgrade to 0003
        await asyncio.to_thread(command.downgrade, alembic_cfg, "0003_create_room_registry_tables")

        async with test_mgr.engine.connect() as conn:
            await conn.execute(text(f'SET search_path TO "{schema_name}"'))
            # cgv_room_mappings must be dropped
            res_drop = await conn.execute(text(f"SELECT to_regclass('{schema_name}.cgv_room_mappings')"))
            assert res_drop.scalar_one() is None, "cgv_room_mappings was not dropped on downgrade!"

            # Existing cinema_rooms and other tables must remain intact
            res_rooms = await conn.execute(text(f"SELECT to_regclass('{schema_name}.cinema_rooms')"))
            assert res_rooms.scalar_one() is not None

        # Step 3: Re-upgrade to head (confirms re-applicability)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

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
async def test_migration_backfill_collision_detection(tmp_path: Path) -> None:
    """Verify that migration 0004 backfill preserves raw labels and marks colliding records as CONFLICT."""
    settings = get_settings()
    schema_name = "room_map_backfill_test_tmp"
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
        # Step 1: Upgrade only up to 0003 (pre-backfill state)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "0003_create_room_registry_tables")

        # Step 2: Seed cinema_rooms with non-colliding and colliding room labels
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # In cinema 001:
            # Room 1: "Cinema 1"
            # Room 2: " Cinema  1 " -> Collides with "Cinema 1" after whitespace/lower normalization!
            # Room 3: "Cinema 3" -> Unique, non-colliding
            # In cinema 002:
            # Room 4: "Cinema 1" -> Same label, but different cinema (no cross-cinema collision)
            r1_id = uuid4()
            r2_id = uuid4()
            r3_id = uuid4()
            r4_id = uuid4()

            await session.execute(
                insert(CinemaRoomRecord).values([
                    {
                        "id": r1_id,
                        "cinema_id": "001",
                        "room_code": "cin-1",
                        "display_name": "Phòng 1",
                        "cgv_room_label": "Cinema 1",
                        "screen_type": "STANDARD",
                        "total_physical_seats": 100,
                    },
                    {
                        "id": r2_id,
                        "cinema_id": "001",
                        "room_code": "cin-2",
                        "display_name": "Phòng 2",
                        "cgv_room_label": "  Cinema   1  ",  # Distinct raw label, but collides normalized!
                        "screen_type": "STANDARD",
                        "total_physical_seats": 110,
                    },
                    {
                        "id": r3_id,
                        "cinema_id": "001",
                        "room_code": "cin-3",
                        "display_name": "Phòng 3",
                        "cgv_room_label": "Cinema 3",
                        "screen_type": "STANDARD",
                        "total_physical_seats": 120,
                    },
                    {
                        "id": r4_id,
                        "cinema_id": "002",
                        "room_code": "cin-1",
                        "display_name": "Phòng 1 (Cinema 002)",
                        "cgv_room_label": "Cinema 1",
                        "screen_type": "STANDARD",
                        "total_physical_seats": 130,
                    },
                ])
            )
            await session.commit()

        # Step 3: Run migration 0004 (executes backfill query)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # Step 4: Verify backfill results
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            stmt = select(CGVRoomMappingRecord).order_by(CGVRoomMappingRecord.raw_cgv_room_label.asc())
            result = await session.execute(stmt)
            mappings = list(result.scalars().all())

            assert len(mappings) == 4, f"Expected 4 backfilled mappings, got {len(mappings)}"

            # Find mapping for r1 (Cinema 001, "Cinema 1")
            m1 = next(m for m in mappings if m.room_id == r1_id)
            assert m1.cinema_id == "001"
            assert m1.raw_cgv_room_label == "Cinema 1"
            assert m1.normalized_cgv_room_label == "cinema 1"
            assert m1.mapping_type == "SYSTEM_MIGRATED"
            assert m1.status == "CONFLICT", "Colliding record must be marked CONFLICT!"
            assert m1.confidence_score == 0.5

            # Find mapping for r2 (Cinema 001, "  Cinema   1  ")
            m2 = next(m for m in mappings if m.room_id == r2_id)
            assert m2.cinema_id == "001"
            assert m2.raw_cgv_room_label == "  Cinema   1  "  # Preserved verbatim!
            assert m2.normalized_cgv_room_label == "cinema 1"
            assert m2.mapping_type == "SYSTEM_MIGRATED"
            assert m2.status == "CONFLICT", "Colliding record must be marked CONFLICT!"
            assert m2.confidence_score == 0.5

            # Find mapping for r3 (Cinema 001, "Cinema 3")
            m3 = next(m for m in mappings if m.room_id == r3_id)
            assert m3.cinema_id == "001"
            assert m3.raw_cgv_room_label == "Cinema 3"
            assert m3.normalized_cgv_room_label == "cinema 3"
            assert m3.mapping_type == "SYSTEM_MIGRATED"
            assert m3.status == "ACTIVE", "Non-colliding record must be marked ACTIVE!"
            assert m3.confidence_score == 1.0

            # Find mapping for r4 (Cinema 002, "Cinema 1")
            m4 = next(m for m in mappings if m.room_id == r4_id)
            assert m4.cinema_id == "002"
            assert m4.raw_cgv_room_label == "Cinema 1"
            assert m4.normalized_cgv_room_label == "cinema 1"
            assert m4.mapping_type == "SYSTEM_MIGRATED"
            assert m4.status == "ACTIVE", "Non-colliding in cinema 002 must be marked ACTIVE!"
            assert m4.confidence_score == 1.0

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()


# ===========================================================================
# 3. RoomMappingRepository Integration Tests
# ===========================================================================

@pytest.mark.integration
@pytest.mark.asyncio
async def test_room_mapping_repository_operations(tmp_path: Path) -> None:
    """Verify RoomMappingRepository CRUD, filters, isolation, and transaction semantics."""
    settings = get_settings()
    schema_name = "room_map_repo_test_tmp"
    setup_mgr = DatabaseManager(settings.DATABASE_URL)

    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path, schema_name)
    test_mgr = DatabaseManager(settings.DATABASE_URL)
    repo = RoomMappingRepository()

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        room_c1_id = uuid4()
        room_c2_id = uuid4()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.execute(
                insert(CinemaRoomRecord).values([
                    {
                        "id": room_c1_id,
                        "cinema_id": "001",
                        "room_code": "cin-1",
                        "display_name": "Phòng 1",
                        "cgv_room_label": "Cinema 1",
                        "screen_type": "STANDARD",
                        "total_physical_seats": 100,
                    },
                    {
                        "id": room_c2_id,
                        "cinema_id": "002",
                        "room_code": "cin-1",
                        "display_name": "Phòng 1 (Cinema 002)",
                        "cgv_room_label": "Cinema 1",
                        "screen_type": "STANDARD",
                        "total_physical_seats": 150,
                    },
                ])
            )
            await session.commit()

        # Step 1: Create mapping and retrieve by ID
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            created = await repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label="cinema-1",
                room_id=room_c1_id,
                mapping_type=RoomMappingType.EXACT_AUTO,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                notes="Primary mapping",
                metadata={"test_key": "val"},
            )
            await session.commit()

            assert isinstance(created, CGVRoomMapping)
            assert created.cinema_id == "001"
            assert created.raw_cgv_room_label == "Cinema 1"
            assert created.normalized_cgv_room_label == "cinema-1"
            assert created.room_id == room_c1_id
            assert created.mapping_type == RoomMappingType.EXACT_AUTO
            assert created.status == RoomMappingStatus.ACTIVE
            assert created.confidence_score == 1.0
            assert created.notes == "Primary mapping"
            assert created.metadata["test_key"] == "val"
            assert created.created_at.tzinfo == timezone.utc

            # Retrieve by ID
            fetched = await repo.get_by_id(session, created.id)
            assert fetched is not None
            assert fetched.id == created.id
            assert fetched.raw_cgv_room_label == "Cinema 1"

            # Create alias mapping for the same room
            alias = await repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Phòng Chiếu 1",
                normalized_cgv_room_label="phong-chieu-1",
                room_id=room_c1_id,
                mapping_type=RoomMappingType.ALIAS,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=0.9,
            )
            await session.commit()

        # Step 2: List by cinema and filter by status
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # List all in cinema 001
            all_c1 = await repo.list_by_cinema(session, cinema_id="001")
            assert len(all_c1) == 2

            # Filter by status ACTIVE
            active_c1 = await repo.list_by_cinema(session, cinema_id="001", status=RoomMappingStatus.ACTIVE)
            assert len(active_c1) == 2

            # Filter by status DEPRECATED (currently 0)
            dep_c1 = await repo.list_by_cinema(session, cinema_id="001", status=RoomMappingStatus.DEPRECATED)
            assert len(dep_c1) == 0

            # List in cinema 002 (currently 0)
            c2_mappings = await repo.list_by_cinema(session, cinema_id="002")
            assert len(c2_mappings) == 0

        # Step 3: Lookup active mapping by normalized label within cinema
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            active_matches = await repo.find_active_by_normalized_label(
                session, cinema_id="001", normalized_label="cinema-1"
            )
            assert len(active_matches) == 1
            assert active_matches[0].room_id == room_c1_id

            single_active = await repo.get_active_by_normalized_label(
                session, cinema_id="001", normalized_label="cinema-1"
            )
            assert single_active is not None
            assert single_active.room_id == room_c1_id

            # Cross-cinema isolation: Lookup in cinema 002 should return nothing
            c2_matches = await repo.find_active_by_normalized_label(
                session, cinema_id="002", normalized_label="cinema-1"
            )
            assert len(c2_matches) == 0

            c2_single = await repo.get_active_by_normalized_label(
                session, cinema_id="002", normalized_label="cinema-1"
            )
            assert c2_single is None

        # Step 4: Find mappings by room ID
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            by_room = await repo.find_by_room_id(session, room_id=room_c1_id)
            assert len(by_room) == 2
            assert {m.mapping_type for m in by_room} == {RoomMappingType.EXACT_AUTO, RoomMappingType.ALIAS}

        # Step 5: Deprecate mapping and update status
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            deprecated = await repo.deprecate_mapping(
                session, mapping_id=alias.id, notes="Deprecated alias"
            )
            await session.commit()

            assert deprecated is not None
            assert deprecated.status == RoomMappingStatus.DEPRECATED
            assert deprecated.notes == "Deprecated alias"

            # After deprecation, find_active_by_normalized_label for this label returns empty
            active_after = await repo.find_active_by_normalized_label(
                session, cinema_id="001", normalized_label="phong-chieu-1"
            )
            assert len(active_after) == 0

        # Step 6: Verify repository methods do NOT commit independently
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            uncommitted = await repo.create_mapping(
                session,
                cinema_id="001",
                raw_cgv_room_label="Cinema Uncommitted",
                normalized_cgv_room_label="uncommitted",
                room_id=room_c1_id,
            )
            # Rollback without committing!
            await session.rollback()

        # In a new session, uncommitted mapping must NOT exist
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            checked = await repo.get_by_id(session, uncommitted.id)
            assert checked is None, "Repository committed independently!"

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
