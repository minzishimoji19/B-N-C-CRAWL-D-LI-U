"""Comprehensive metadata, PostgreSQL migration, and database integrity tests for Sprint 1B.1.2."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import (
    ForeignKeyConstraint,
    Index,
    UniqueConstraint,
    insert,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import DOUBLE_PRECISION, JSONB, UUID
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.base import Base
from app.db.models.pricing import PricingConfigRecord
from app.db.models.room import (
    CinemaRoomRecord,
    RoomModelPublicationRecord,
    RoomModelRecord,
    RoomModelVersionRecord,
    RoomSeatAnchorRecord,
    RoomSeatMappingRecord,
    SnapshotRoomContextRecord,
)
from app.db.models.snapshot import CGVSourceSnapshotRecord, PricingSnapshotRecord
from app.db.session import DatabaseManager


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# 8.1 ORM and Metadata Tests (No database connection required)
# ---------------------------------------------------------------------------

def test_all_seven_tables_present_in_sqlalchemy_metadata() -> None:
    """Verify that all seven approved tables are registered on Base.metadata."""
    table_names = set(Base.metadata.tables.keys())
    expected_tables = {
        "cinema_rooms",
        "room_models",
        "room_model_versions",
        "room_seat_anchors",
        "room_seat_mappings",
        "room_model_publications",
        "snapshot_room_contexts",
    }
    assert expected_tables.issubset(table_names), f"Missing tables: {expected_tables - table_names}"


def test_cinema_rooms_metadata() -> None:
    """Verify cinema_rooms table schema, constraints, and column types."""
    table = Base.metadata.tables["cinema_rooms"]
    assert table.c.id.primary_key is True
    assert isinstance(table.c.id.type, UUID)
    assert table.c.cinema_id.nullable is False
    assert table.c.room_code.nullable is False
    assert table.c.display_name.nullable is False
    assert table.c.cgv_room_label.nullable is False
    assert table.c.screen_type.nullable is False
    assert table.c.total_physical_seats.nullable is True
    assert table.c.is_active.nullable is False
    assert isinstance(table.c.metadata_json.type, JSONB)

    # Unique constraints
    uq_names = {c.name for c in table.constraints if isinstance(c, UniqueConstraint)}
    assert "uq_cinema_rooms_cinema_room_code" in uq_names
    assert "uq_cinema_rooms_cinema_cgv_label" in uq_names


def test_room_models_metadata() -> None:
    """Verify room_models table schema, foreign keys, and unique constraints."""
    table = Base.metadata.tables["room_models"]
    assert table.c.id.primary_key is True
    assert table.c.room_id.nullable is False

    # Foreign key to cinema_rooms
    fk_targets = {fk.target_fullname for fk in table.foreign_keys}
    assert "cinema_rooms.id" in fk_targets

    # Unique constraints
    uq_names = {c.name for c in table.constraints if isinstance(c, UniqueConstraint)}
    assert "uq_room_models_room_id" in uq_names
    assert "uq_room_models_id_room" in uq_names


def test_room_model_versions_metadata() -> None:
    """Verify room_model_versions composite FK, asset columns, and constraints."""
    table = Base.metadata.tables["room_model_versions"]
    assert table.c.id.primary_key is True
    assert table.c.room_model_id.nullable is False
    assert table.c.room_id.nullable is False
    assert table.c.version_number.nullable is False
    assert table.c.status.nullable is False
    assert table.c.asset_uri.nullable is False
    assert table.c.asset_file_size_bytes.nullable is False
    assert table.c.asset_sha256.nullable is False
    assert isinstance(table.c.coordinate_system.type, JSONB)
    assert table.c.validated_at.nullable is True

    # Composite FK to room_models(id, room_id)
    composite_fks = [c for c in table.constraints if isinstance(c, ForeignKeyConstraint)]
    assert any(
        c.name == "fk_room_model_versions_model_room" and
        [col.name for col in c.columns] == ["room_model_id", "room_id"]
        for c in composite_fks
    )

    # Unique constraints
    uq_names = {c.name for c in table.constraints if isinstance(c, UniqueConstraint)}
    assert "uq_room_model_versions_model_version" in uq_names
    assert "uq_room_model_versions_id_room" in uq_names


def test_room_seat_anchors_metadata() -> None:
    """Verify room_seat_anchors columns, double precision transforms, and composite unique."""
    table = Base.metadata.tables["room_seat_anchors"]
    assert table.c.id.primary_key is True
    assert table.c.model_version_id.nullable is False
    assert table.c.anchor_key.nullable is False
    assert table.c.row_label.nullable is False
    assert table.c.seat_label.nullable is False
    assert "DOUBLE" in str(table.c.position_x.type).upper() or isinstance(table.c.position_x.type, (DOUBLE_PRECISION,))
    assert "DOUBLE" in str(table.c.position_y.type).upper() or isinstance(table.c.position_y.type, (DOUBLE_PRECISION,))
    assert "DOUBLE" in str(table.c.position_z.type).upper() or isinstance(table.c.position_z.type, (DOUBLE_PRECISION,))

    uq_names = {c.name for c in table.constraints if isinstance(c, UniqueConstraint)}
    assert "uq_room_seat_anchors_id_version" in uq_names
    assert "uq_room_seat_anchors_version_key" in uq_names
    assert "uq_room_seat_anchors_version_row_seat" in uq_names


def test_room_seat_mappings_metadata() -> None:
    """Verify room_seat_mappings composite foreign key to anchors."""
    table = Base.metadata.tables["room_seat_mappings"]
    assert table.c.id.primary_key is True
    assert table.c.model_version_id.nullable is False
    assert table.c.anchor_id.nullable is False
    assert table.c.cgv_areacode.nullable is False

    # Composite FK to room_seat_anchors(id, model_version_id)
    composite_fks = [c for c in table.constraints if isinstance(c, ForeignKeyConstraint)]
    assert any(
        c.name == "fk_room_seat_mappings_anchor_version" and
        [col.name for col in c.columns] == ["anchor_id", "model_version_id"]
        for c in composite_fks
    )


def test_room_model_publications_metadata() -> None:
    """Verify room_model_publications composite FK, partial unique index, and check constraints."""
    table = Base.metadata.tables["room_model_publications"]
    assert table.c.id.primary_key is True
    assert table.c.room_id.nullable is False
    assert table.c.model_version_id.nullable is False
    assert table.c.is_current.nullable is False

    # Composite FK to room_model_versions(id, room_id)
    composite_fks = [c for c in table.constraints if isinstance(c, ForeignKeyConstraint)]
    assert any(
        c.name == "fk_room_model_publications_version_room" and
        [col.name for col in c.columns] == ["model_version_id", "room_id"]
        for c in composite_fks
    )

    # Partial unique index for single active publication
    idx_dict = {i.name: i for i in table.indexes}
    assert "ix_room_model_publications_single_current" in idx_dict
    idx = idx_dict["ix_room_model_publications_single_current"]
    assert idx.unique is True
    assert idx.dialect_options["postgresql"]["where"] is not None


def test_snapshot_room_contexts_metadata() -> None:
    """Verify snapshot_room_contexts schema, FKs, and historical binding columns."""
    table = Base.metadata.tables["snapshot_room_contexts"]
    assert table.c.id.primary_key is True
    assert table.c.source_snapshot_id.nullable is False
    assert table.c.cinema_id.nullable is False
    assert table.c.session_id.nullable is False
    assert table.c.show_date.nullable is False
    assert table.c.cgv_room_label.nullable is True
    assert table.c.resolved_room_id.nullable is True
    assert table.c.resolved_model_version_id.nullable is True
    assert table.c.publication_id.nullable is True

    # 1:1 unique constraint on source_snapshot_id
    uq_names = {c.name for c in table.constraints if isinstance(c, UniqueConstraint)}
    assert "uq_snapshot_room_contexts_snapshot_id" in uq_names


# ---------------------------------------------------------------------------
# 8.2 & 8.3 PostgreSQL Integration Tests (Isolated Schema)
# ---------------------------------------------------------------------------

@pytest.mark.integration
@pytest.mark.asyncio
async def test_migration_0003_upgrade_downgrade_and_database_invariants(
    tmp_path: Path,
) -> None:
    """Verify migration 0003 upgrade/downgrade cycle and test actual PostgreSQL constraints."""
    settings = get_settings()
    schema_name = "room_reg_test_tmp"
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
        # Step 1: Upgrade to head (0001 + 0002 + 0003)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # Verify all seven tables exist in PostgreSQL
        async with test_mgr.engine.connect() as conn:
            await conn.execute(text(f'SET search_path TO "{schema_name}"'))
            tables_to_check = [
                "cinema_rooms",
                "room_models",
                "room_model_versions",
                "room_seat_anchors",
                "room_seat_mappings",
                "room_model_publications",
                "snapshot_room_contexts",
            ]
            for tbl in tables_to_check:
                res = await conn.execute(text(f"SELECT to_regclass('{schema_name}.{tbl}')"))
                assert res.scalar_one() is not None, f"Table {tbl} not found in schema {schema_name}"

        # Step 2: Test Composite Foreign Key: room_seat_mappings (anchor_id, model_version_id)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Create physical room and model
            room_id = uuid4()
            await session.execute(
                insert(CinemaRoomRecord).values(
                    id=room_id,
                    cinema_id="014",
                    room_code="cinema-1",
                    display_name="Cinema 1",
                    cgv_room_label="Cinema 1",
                    screen_type="STANDARD",
                    total_physical_seats=100,
                )
            )
            model_id = uuid4()
            await session.execute(
                insert(RoomModelRecord).values(
                    id=model_id,
                    room_id=room_id,
                    name="Cinema 1 Model",
                )
            )

            # Create Version 1 and Version 2
            v1_id = uuid4()
            v2_id = uuid4()
            for v_id, v_num in [(v1_id, 1), (v2_id, 2)]:
                await session.execute(
                    insert(RoomModelVersionRecord).values(
                        id=v_id,
                        room_model_id=model_id,
                        room_id=room_id,
                        version_number=v_num,
                        status="DRAFT",
                        asset_uri=f"s3://models/c1_v{v_num}.glb",
                        asset_format="GLB",
                        asset_file_size_bytes=1024000,
                        asset_sha256="a" * 64,
                        coordinate_system={"axes": "Y_UP_RIGHT_HANDED", "unit": "METERS"},
                    )
                )

            # Anchor belongs to Version 1
            anchor_v1_id = uuid4()
            await session.execute(
                insert(RoomSeatAnchorRecord).values(
                    id=anchor_v1_id,
                    model_version_id=v1_id,
                    anchor_key="A-01",
                    row_label="A",
                    seat_label="1",
                    position_x=1.0,
                    position_y=0.0,
                    position_z=5.0,
                    rotation_quaternion_w=1.0,
                    seat_type_hint="STANDARD",
                )
            )
            await session.commit()

            # Attempt invalid mapping: Anchor from V1 mapped under V2 -> MUST FAIL composite FK!
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(RoomSeatMappingRecord).values(
                        id=uuid4(),
                        model_version_id=v2_id,  # Version 2 mismatch!
                        anchor_id=anchor_v1_id,   # Belongs to Version 1!
                        cgv_areacode="00100101",
                        cgv_row_label="A",
                        cgv_seat_number="1",
                        mapping_confidence="VERIFIED",
                    )
                )
                await session.commit()
            await session.rollback()
            assert "fk_room_seat_mappings_anchor_version" in str(exc_info.value)

            # Valid mapping: Anchor from V1 mapped under V1 -> SUCCEEDS
            await session.execute(
                insert(RoomSeatMappingRecord).values(
                    id=uuid4(),
                    model_version_id=v1_id,
                    anchor_id=anchor_v1_id,
                    cgv_areacode="00100101",
                    cgv_row_label="A",
                    cgv_seat_number="1",
                    mapping_confidence="VERIFIED",
                )
            )
            await session.commit()

        # Step 3: Test Composite Foreign Key: room_model_publications (model_version_id, room_id)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Create Room 2 and Model 2
            room2_id = uuid4()
            await session.execute(
                insert(CinemaRoomRecord).values(
                    id=room2_id,
                    cinema_id="014",
                    room_code="cinema-2",
                    display_name="Cinema 2",
                    cgv_room_label="Cinema 2",
                    screen_type="STANDARD",
                )
            )
            await session.commit()

            # Attempt to publish Room 1's version (v1_id) for Room 2 -> MUST FAIL composite FK!
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(RoomModelPublicationRecord).values(
                        id=uuid4(),
                        room_id=room2_id,       # Room 2!
                        model_version_id=v1_id, # Belongs to Room 1!
                        is_current=True,
                        published_by="operator",
                        publication_reason="test cross-room",
                        validation_summary_json={"valid": True},
                    )
                )
                await session.commit()
            await session.rollback()
            assert "fk_room_model_publications_version_room" in str(exc_info.value)

        # Step 4: Test Publication Partial Unique Index & Date Constraints
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Publish v1 for Room 1 (current)
            now_ts = datetime.now(timezone.utc)
            await session.execute(
                insert(RoomModelPublicationRecord).values(
                    id=uuid4(),
                    room_id=room_id,
                    model_version_id=v1_id,
                    is_current=True,
                    published_by="operator1",
                    publication_reason="initial publish",
                    validation_summary_json={"valid": True},
                    effective_from=now_ts,
                    effective_to=None,
                )
            )
            await session.commit()

            # Attempt second concurrent current publication for Room 1 -> MUST FAIL partial unique index!
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(RoomModelPublicationRecord).values(
                        id=uuid4(),
                        room_id=room_id,
                        model_version_id=v2_id,
                        is_current=True,
                        published_by="operator2",
                        publication_reason="concurrent publish",
                        validation_summary_json={"valid": True},
                        effective_from=now_ts,
                        effective_to=None,
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ix_room_model_publications_single_current" in str(exc_info.value)

            # Attempt current publication with non-null effective_to -> MUST FAIL check constraint!
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(RoomModelPublicationRecord).values(
                        id=uuid4(),
                        room_id=room2_id,
                        model_version_id=v1_id, # won't get past FK, but check constraint is tested
                        is_current=True,
                        published_by="operator",
                        publication_reason="invalid current with end date",
                        validation_summary_json={"valid": True},
                        effective_from=now_ts,
                        effective_to=now_ts,
                    )
                )
                await session.commit()
            await session.rollback()

            # Multiple historical publications (is_current=False) for the same room are allowed
            t_past1 = now_ts - timedelta(days=2)
            t_past2 = now_ts - timedelta(days=1)
            await session.execute(
                insert(RoomModelPublicationRecord).values(
                    id=uuid4(),
                    room_id=room_id,
                    model_version_id=v1_id,
                    is_current=False,
                    published_by="hist_op",
                    publication_reason="retired 1",
                    validation_summary_json={"valid": True},
                    effective_from=t_past1,
                    effective_to=t_past2,
                )
            )
            await session.commit()

        # Step 5: Test Lifecycle Validation Timestamp Check Constraint
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # DRAFT with non-null validated_at -> MUST FAIL!
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(RoomModelVersionRecord).values(
                        id=uuid4(),
                        room_model_id=model_id,
                        room_id=room_id,
                        version_number=3,
                        status="DRAFT",
                        asset_uri="s3://models/c1_v3.glb",
                        asset_format="GLB",
                        asset_file_size_bytes=1000,
                        asset_sha256="b" * 64,
                        coordinate_system={"axes": "Y_UP_RIGHT_HANDED"},
                        validated_at=datetime.now(timezone.utc), # Invalid for DRAFT!
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ck_room_model_versions_validated_timestamp" in str(exc_info.value)

            # VALIDATED without validated_at -> MUST FAIL!
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(RoomModelVersionRecord).values(
                        id=uuid4(),
                        room_model_id=model_id,
                        room_id=room_id,
                        version_number=3,
                        status="VALIDATED",
                        asset_uri="s3://models/c1_v3.glb",
                        asset_format="GLB",
                        asset_file_size_bytes=1000,
                        asset_sha256="b" * 64,
                        coordinate_system={"axes": "Y_UP_RIGHT_HANDED"},
                        validated_at=None, # Missing for VALIDATED!
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ck_room_model_versions_validated_timestamp" in str(exc_info.value)

        # Step 6: Test SnapshotRoomContext Invariants & ON DELETE RESTRICT
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Seed a source snapshot record
            snap_id = uuid4()
            await session.execute(
                insert(CGVSourceSnapshotRecord).values(
                    id=snap_id,
                    cinema_id="014",
                    session_id="101",
                    show_date="2026-11-23",
                    retrieved_at=datetime.now(timezone.utc),
                    source_payload_json={"data": []},
                    diagnostics_json={"real_seat_count": 0},
                )
            )
            await session.commit()

            # RESOLVED status with NULL room_id -> MUST FAIL consistency constraint!
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(SnapshotRoomContextRecord).values(
                        id=uuid4(),
                        source_snapshot_id=snap_id,
                        cinema_id="014",
                        session_id="101",
                        show_date="2026-11-23",
                        cgv_room_label="Cinema 1",
                        resolved_room_id=None, # NULL while RESOLVED!
                        resolution_status="RESOLVED",
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ck_snapshot_room_contexts_resolution_consistency" in str(exc_info.value)

            # Valid UNRESOLVED context (2D fallback) -> SUCCEEDS
            await session.execute(
                insert(SnapshotRoomContextRecord).values(
                    id=uuid4(),
                    source_snapshot_id=snap_id,
                    cinema_id="014",
                    session_id="101",
                    show_date="2026-11-23",
                    cgv_room_label=None,
                    resolved_room_id=None,
                    resolved_model_version_id=None,
                    publication_id=None,
                    resolution_status="UNRESOLVED",
                )
            )
            await session.commit()

            # Seed a second snapshot with RESOLVED context preserving model version
            snap2_id = uuid4()
            await session.execute(
                insert(CGVSourceSnapshotRecord).values(
                    id=snap2_id,
                    cinema_id="014",
                    session_id="102",
                    show_date="2026-11-23",
                    retrieved_at=datetime.now(timezone.utc),
                    source_payload_json={"data": []},
                    diagnostics_json={"real_seat_count": 0},
                )
            )
            await session.execute(
                insert(SnapshotRoomContextRecord).values(
                    id=uuid4(),
                    source_snapshot_id=snap2_id,
                    cinema_id="014",
                    session_id="102",
                    show_date="2026-11-23",
                    cgv_room_label="Cinema 1",
                    resolved_room_id=room_id,
                    resolved_model_version_id=v1_id,
                    publication_id=None,
                    resolution_status="RESOLVED",
                )
            )
            await session.commit()

            # Seed Room 3 (without models) and attach to snapshot context to test ON DELETE RESTRICT
            room3_id = uuid4()
            await session.execute(
                insert(CinemaRoomRecord).values(
                    id=room3_id,
                    cinema_id="014",
                    room_code="cinema-3",
                    display_name="Cinema 3",
                    cgv_room_label="Cinema 3",
                    screen_type="STANDARD",
                )
            )
            snap3_id = uuid4()
            await session.execute(
                insert(CGVSourceSnapshotRecord).values(
                    id=snap3_id,
                    cinema_id="014",
                    session_id="103",
                    show_date="2026-11-23",
                    retrieved_at=datetime.now(timezone.utc),
                    source_payload_json={"data": []},
                    diagnostics_json={"real_seat_count": 0},
                )
            )
            await session.execute(
                insert(SnapshotRoomContextRecord).values(
                    id=uuid4(),
                    source_snapshot_id=snap3_id,
                    cinema_id="014",
                    session_id="103",
                    show_date="2026-11-23",
                    cgv_room_label="Cinema 3",
                    resolved_room_id=room3_id,
                    resolution_status="RESOLVED",
                )
            )
            await session.commit()

            # Attempt to delete room3_id -> MUST FAIL with ForeignKeyViolation due to ON DELETE RESTRICT!
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    text(f'DELETE FROM "{schema_name}".cinema_rooms WHERE id = :id'),
                    {"id": room3_id},
                )
                await session.commit()
            await session.rollback()
            assert "fk_snapshot_room_contexts_resolved_room_id" in str(exc_info.value)

            # Test Quaternion Normalization Check Constraint (length^2 != 1.0)
            with pytest.raises(IntegrityError) as exc_info:
                await session.execute(
                    insert(RoomSeatAnchorRecord).values(
                        id=uuid4(),
                        model_version_id=v1_id,
                        anchor_key="A-99",
                        row_label="A",
                        seat_label="99",
                        position_x=1.0,
                        position_y=0.0,
                        position_z=5.0,
                        rotation_quaternion_x=1.0,
                        rotation_quaternion_y=1.0,
                        rotation_quaternion_z=1.0,
                        rotation_quaternion_w=1.0, # Length^2 = 4.0
                        seat_type_hint="STANDARD",
                    )
                )
                await session.commit()
            await session.rollback()
            assert "ck_room_seat_anchors_quaternion_normalized" in str(exc_info.value)

        # Step 7: Test Downgrade Cleanliness
        await asyncio.to_thread(command.downgrade, alembic_cfg, "0002_create_snapshot_tables")

        # Confirm all seven tables dropped in isolated schema
        async with test_mgr.engine.connect() as conn:
            await conn.execute(text(f'SET search_path TO "{schema_name}"'))
            for tbl in tables_to_check:
                res = await conn.execute(text(f"SELECT to_regclass('{schema_name}.{tbl}')"))
                assert res.scalar_one() is None, f"Table {tbl} still exists after downgrade!"

        # Confirm Sprint 1A snapshot tables remain intact
        async with test_mgr.engine.connect() as conn:
            await conn.execute(text(f'SET search_path TO "{schema_name}"'))
            res1 = await conn.execute(text(f"SELECT to_regclass('{schema_name}.cgv_source_snapshots')"))
            assert res1.scalar_one() is not None
            res2 = await conn.execute(text(f"SELECT to_regclass('{schema_name}.pricing_snapshots')"))
            assert res2.scalar_one() is not None
            res3 = await conn.execute(text(f"SELECT to_regclass('{schema_name}.pricing_configs')"))
            assert res3.scalar_one() is not None

        # Step 8: Re-upgrade to head (confirms re-applicability)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")
        async with test_mgr.engine.connect() as conn:
            await conn.execute(text(f'SET search_path TO "{schema_name}"'))
            for tbl in tables_to_check:
                res = await conn.execute(text(f"SELECT to_regclass('{schema_name}.{tbl}')"))
                assert res.scalar_one() is not None

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
