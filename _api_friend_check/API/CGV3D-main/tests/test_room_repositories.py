"""Level B PostgreSQL Integration Tests for all six Room Registry repositories."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import insert, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.db.models.snapshot import CGVSourceSnapshotRecord
from app.db.session import DatabaseManager
from app.repositories import (
    PublicationRepository,
    RoomModelRepository,
    RoomRepository,
    SeatAnchorRepository,
    SeatMappingRepository,
    SnapshotRoomContextRepository,
)
from app.services.rooms.models import (
    AssetFormat,
    MappingConfidence,
    ModelVersionStatus,
    RoomResolutionStatus,
    ScreenType,
    SeatTypeHint,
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
async def test_all_six_repositories_crud_filters_and_transaction_boundaries(
    tmp_path: Path,
) -> None:
    """Verify CRUD, filters, missing records, Sweet Box mappings, and caller-owned transactions."""
    settings = get_settings()
    schema_name = "room_repo_test_tmp"
    setup_mgr = DatabaseManager(settings.DATABASE_URL)

    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path, schema_name)
    test_mgr = DatabaseManager(settings.DATABASE_URL)

    room_repo = RoomRepository()
    model_repo = RoomModelRepository()
    anchor_repo = SeatAnchorRepository()
    mapping_repo = SeatMappingRepository()
    pub_repo = PublicationRepository()
    ctx_repo = SnapshotRoomContextRepository()

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # 1. Verify caller-owned transaction boundary (repositories flush but NEVER commit)
        uncommitted_room_id = uuid4()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await room_repo.create_room(
                session,
                room_id=uncommitted_room_id,
                cinema_id="014",
                room_code="rollback-room",
                display_name="Rollback Room",
                cgv_room_label="Rollback Room",
            )
            # Visible inside same session before rollback
            assert await room_repo.exists(session, uncommitted_room_id) is True
            await session.rollback()

        # Must NOT be persisted after rollback
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            assert await room_repo.exists(session, uncommitted_room_id) is False
            assert await room_repo.get_by_id(session, uncommitted_room_id) is None
            assert (
                await room_repo.get_by_cinema_and_room_code(
                    session, cinema_id="014", room_code="missing"
                )
                is None
            )

        # 2. RoomRepository & RoomModelRepository CRUD
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            r1 = await room_repo.create_room(
                session,
                cinema_id="014",
                room_code="cinema-1",
                display_name="Cinema 1",
                cgv_room_label="Cinema 1",
                screen_type=ScreenType.STANDARD,
                total_physical_seats=80,
                is_active=True,
            )
            r2 = await room_repo.create_room(
                session,
                cinema_id="014",
                room_code="cinema-2-inactive",
                display_name="Cinema 2",
                cgv_room_label="Cinema 2",
                is_active=False,
            )

            all_rooms = await room_repo.list_by_cinema(session, cinema_id="014", active_only=False)
            active_rooms = await room_repo.list_by_cinema(session, cinema_id="014", active_only=True)
            assert len(all_rooms) == 2
            assert [r.id for r in active_rooms] == [r1.id]

            r1_upd = await room_repo.update_room(
                session, r1.id, display_name="Cinema 1 Updated", total_physical_seats=90
            )
            assert r1_upd is not None
            assert r1_upd.display_name == "Cinema 1 Updated"
            assert r1_upd.total_physical_seats == 90

            # RoomModelRepository
            assert await model_repo.get_model_by_id(session, uuid4()) is None
            assert await model_repo.get_model_by_room_id(session, r1.id) is None

            m1 = await model_repo.create_model(
                session, room_id=r1.id, name="Twin 1", description="Desc"
            )
            assert (await model_repo.get_model_by_room_id(session, r1.id)).id == m1.id  # type: ignore[union-attr]

            assert await model_repo.get_next_version_number(session, m1.id) == 1
            v1 = await model_repo.create_version(
                session,
                room_model_id=m1.id,
                room_id=r1.id,
                version_number=1,
                asset_uri="s3://b/v1.glb",
                asset_file_size_bytes=5000,
                asset_sha256="a" * 64,
                coordinate_system={"axes": "Y_UP_RIGHT_HANDED"},
                asset_format=AssetFormat.GLB,
                status=ModelVersionStatus.DRAFT,
            )
            assert await model_repo.get_next_version_number(session, m1.id) == 2
            v2 = await model_repo.create_version(
                session,
                room_model_id=m1.id,
                room_id=r1.id,
                version_number=2,
                asset_uri="s3://b/v2.glb",
                asset_file_size_bytes=6000,
                asset_sha256="b" * 64,
                coordinate_system={"axes": "Y_UP_RIGHT_HANDED"},
                status=ModelVersionStatus.VALIDATED,
                validated_at=datetime.now(timezone.utc),
            )
            latest_v = await model_repo.get_latest_version_by_model(session, m1.id)
            assert latest_v is not None and latest_v.id == v2.id
            assert len(await model_repo.list_versions_by_model(session, m1.id)) == 2

            # 3. SeatAnchorRepository & SeatMappingRepository (Sweet Box couple_code & areacode)
            assert await anchor_repo.get_by_id(session, uuid4()) is None
            a_sw_l = await anchor_repo.create_anchor(
                session,
                model_version_id=v1.id,
                anchor_key="SW-01L",
                row_label="J",
                seat_label="1",
                position_x=-0.5,
                position_y=1.2,
                position_z=14.0,
                seat_type_hint=SeatTypeHint.SWEET_BOX,
                is_active=True,
            )
            a_sw_r = await anchor_repo.create_anchor(
                session,
                model_version_id=v1.id,
                anchor_key="SW-01R",
                row_label="J",
                seat_label="2",
                position_x=0.5,
                position_y=1.2,
                position_z=14.0,
                seat_type_hint=SeatTypeHint.SWEET_BOX,
                is_active=False,
            )
            assert len(await anchor_repo.list_by_model_version(session, v1.id, active_only=False)) == 2
            assert len(await anchor_repo.list_by_model_version(session, v1.id, active_only=True)) == 1

            assert await mapping_repo.get_by_id(session, uuid4()) is None
            map_l = await mapping_repo.create_mapping(
                session,
                model_version_id=v1.id,
                anchor_id=a_sw_l.id,
                cgv_areacode="01200101",
                cgv_row_label="J",
                cgv_seat_number="1",
                couple_code="SW01",
                mapping_confidence=MappingConfidence.VERIFIED,
            )
            map_r = await mapping_repo.create_mapping(
                session,
                model_version_id=v1.id,
                anchor_id=a_sw_r.id,
                cgv_areacode="01200201",
                cgv_row_label="J",
                cgv_seat_number="2",
                couple_code="SW01",
                mapping_confidence=MappingConfidence.VERIFIED,
            )
            found_by_area = await mapping_repo.get_by_version_and_areacode(
                session, model_version_id=v1.id, cgv_areacode="01200101"
            )
            assert found_by_area is not None
            assert found_by_area.id == map_l.id
            assert found_by_area.couple_code == "SW01"
            assert len(await mapping_repo.list_by_model_version(session, v1.id)) == 2

            # 4. PublicationRepository
            assert await pub_repo.get_by_id(session, uuid4()) is None
            assert await pub_repo.get_current_for_room(session, r1.id) is None

            t_old = datetime.now(timezone.utc) - timedelta(days=1)
            t_now = datetime.now(timezone.utc)
            pub_old = await pub_repo.create_publication(
                session,
                room_id=r1.id,
                model_version_id=v2.id,
                published_by="op1",
                publication_reason="v2 initial",
                validation_summary={"valid": True},
                effective_from=t_old,
                is_current=True,
                effective_to=None,
            )
            assert (await pub_repo.get_current_for_room(session, r1.id)).id == pub_old.id  # type: ignore[union-attr]
            expired_count = await pub_repo.expire_current_for_room(
                session, r1.id, effective_to=t_now
            )
            assert expired_count == 1
            assert await pub_repo.get_current_for_room(session, r1.id) is None

            pub_new = await pub_repo.create_publication(
                session,
                room_id=r1.id,
                model_version_id=v2.id,
                published_by="op2",
                publication_reason="republish",
                validation_summary={"valid": True},
                effective_from=t_now,
                is_current=True,
                effective_to=None,
            )
            hist = await pub_repo.list_history_for_room(session, r1.id)
            assert [h.id for h in hist] == [pub_new.id, pub_old.id]

            # 5. SnapshotRoomContextRepository
            assert await ctx_repo.get_by_id(session, uuid4()) is None
            assert await ctx_repo.get_by_source_snapshot_id(session, uuid4()) is None

            snap_id = uuid4()
            await session.execute(
                insert(CGVSourceSnapshotRecord).values(
                    id=snap_id,
                    cinema_id="014",
                    session_id="5001",
                    show_date="2026-11-23",
                    retrieved_at=t_now,
                    source_payload_json={"data": []},
                    diagnostics_json={"real_seat_count": 0},
                )
            )
            ctx = await ctx_repo.create_context(
                session,
                source_snapshot_id=snap_id,
                cinema_id="014",
                session_id="5001",
                show_date="2026-11-23",
                cgv_room_label="Cinema 1",
                resolved_room_id=r1.id,
                resolved_model_version_id=v2.id,
                publication_id=pub_new.id,
                resolution_status=RoomResolutionStatus.RESOLVED,
            )
            assert (await ctx_repo.get_by_id(session, ctx.id)).id == ctx.id  # type: ignore[union-attr]
            assert (await ctx_repo.get_by_source_snapshot_id(session, snap_id)).id == ctx.id  # type: ignore[union-attr]
            assert [c.id for c in await ctx_repo.list_by_resolved_room(session, r1.id)] == [ctx.id]
            await session.commit()

        # Verify 1:1 duplicate source_snapshot_id is rejected by database constraint
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            with pytest.raises(IntegrityError):
                await ctx_repo.create_context(
                    session,
                    source_snapshot_id=snap_id,
                    cinema_id="014",
                    session_id="5001",
                    show_date="2026-11-23",
                    resolution_status=RoomResolutionStatus.UNRESOLVED,
                )
            await session.rollback()

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
