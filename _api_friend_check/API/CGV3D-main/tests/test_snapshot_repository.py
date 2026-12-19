"""PostgreSQL integration tests for SnapshotService, SnapshotRepository, and Alembic migration 0002."""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from alembic import command
from alembic.config import Config
from pydantic import ValidationError
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError, OperationalError

from app.core.config import get_settings
from app.db.models.snapshot import CGVSourceSnapshotRecord, PricingSnapshotRecord
from app.db.session import DatabaseManager
from app.integrations.cgv.models import SeatMapResponse
from app.integrations.cgv.normalizer import CGVNormalizer
from app.services.pricing import PricingConfigRepository, PricingModel, PricingService
from app.services.snapshots import (
    PricingConfigNotFoundError,
    SnapshotNotFoundError,
    SnapshotPersistenceError,
    SnapshotRepository,
    SnapshotService,
    SnapshotSourceType,
)

T0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 11, 23, 10, 1, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 11, 23, 10, 5, 0, tzinfo=timezone.utc)
T3 = datetime(2026, 11, 23, 10, 10, 0, tzinfo=timezone.utc)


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
                        "price_u22": 70000,
                        "name": "Standard",
                        "combo": 1,
                        "couple_code": None,
                    },
                    {
                        "id": "2",
                        "areacode": "00100201",
                        "areanumber": "00100201",
                        "seat_type_name": "VIP",
                        "seat_type_color": "#f0a000",
                        "status": "Sold",
                        "price": 95000,
                        "real_price": 95000,
                        "price_u22": 70000,
                        "name": "Standard",
                        "combo": 1,
                        "couple_code": None,
                    },
                ],
            },
            {
                "label": "L",
                "seats": [
                    {
                        "id": "8",
                        "areacode": "01200401",
                        "areanumber": "01200401",
                        "seat_type_name": "Sweet Box",
                        "seat_type_color": "#da1b68",
                        "status": "Empty",
                        "price": 302000,
                        "real_price": 151000,
                        "price_u22": 192000,
                        "name": "Standard",
                        "combo": 2,
                        "couple_code": "82",
                    },
                    {
                        "id": "7",
                        "areacode": "01200501",
                        "areanumber": "01200501",
                        "seat_type_name": "Sweet Box",
                        "seat_type_color": "#da1b68",
                        "status": "Empty",
                        "price": 302000,
                        "real_price": 151000,
                        "price_u22": 192000,
                        "name": "Standard",
                        "combo": 2,
                        "couple_code": "82",
                    },
                ],
            },
        ]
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
async def test_snapshot_lifecycle_refresh_rollback_concurrency_and_migrations(
    tmp_path: Path,
) -> None:
    """End-to-end PostgreSQL verification of SnapshotService, repository, FK integrity, and concurrency."""
    settings = get_settings()
    schema_name = "snapshot_test_tmp"
    setup_mgr = DatabaseManager(settings.DATABASE_URL)

    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path, schema_name)
    test_mgr = DatabaseManager(settings.DATABASE_URL)

    pricing_config_repo = PricingConfigRepository()
    snapshot_repo = SnapshotRepository()
    session_mgr = MagicMock()
    session_mgr.get_seatmap_with_session = AsyncMock(return_value=_sample_seatmap())

    service = SnapshotService(
        session_manager=session_mgr,
        normalizer=CGVNormalizer(),
        pricing_service=PricingService(),
        pricing_config_repo=pricing_config_repo,
        snapshot_repo=snapshot_repo,
    )

    try:
        # 1. Run real Alembic migrations (0001 + 0002)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # 2. Missing pricing config creates baseline snapshot (Sprint 2.6 decoupling)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            baseline_bundle = await service.fetch_and_create_snapshot(
                session,
                cinema_id="006",
                session_id="15383134-baseline",
                show_date="2026-11-23",
                retrieved_at=T0,
                pricing_calculated_at=T1,
            )
            await session.commit()
            assert baseline_bundle.pricing_snapshot.pricing_version is None
            assert baseline_bundle.pricing_snapshot.pricing_model == PricingModel.CGV_BASELINE

        # 3. Seed global pricing version 1
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            cfg_v1 = await pricing_config_repo.set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="v1",
            )
            await session.commit()
        assert cfg_v1.pricing_version == 1

        # 4. Initial snapshot creation (CGV_FETCH)
        session_mgr.get_seatmap_with_session.reset_mock()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bundle_v1 = await service.fetch_and_create_snapshot(
                session,
                cinema_id="006",
                session_id="15383134",
                show_date="2026-11-23",
                retrieved_at=T0,
                pricing_calculated_at=T1,
            )
            await session.commit()

        session_mgr.get_seatmap_with_session.assert_awaited_once()
        assert bundle_v1.retrieved_at == T0
        assert bundle_v1.pricing_calculated_at == T1
        assert bundle_v1.pricing_version == 1
        assert bundle_v1.source_type == SnapshotSourceType.CGV_FETCH
        v1_seats = {s.seat_id: s for s in bundle_v1.pricing_snapshot.pricing_result.seats}
        assert v1_seats["00100101"].selling_price == 89000
        assert v1_seats["01200401"].selling_price == 171000
        assert bundle_v1.pricing_snapshot.pricing_result.sweet_box_pairs[0].selling_pair_price == 342000

        # 5. Update global pricing configuration to version 2
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            cfg_v2 = await pricing_config_repo.set_active_config(
                session,
                standard_delta_vnd=25000,
                vip_delta_vnd=30000,
                sweet_box_delta_vnd=40000,
                description="v2",
            )
            await session.commit()
        assert cfg_v2.pricing_version == 2

        # 6. Refresh pricing on existing source snapshot (PRICING_REFRESH) — ZERO CGV calls
        session_mgr.get_seatmap_with_session.reset_mock()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bundle_v2 = await service.refresh_pricing(
                session,
                source_snapshot_id=bundle_v1.source_snapshot_id,
                pricing_calculated_at=T2,
            )
            await session.commit()

        session_mgr.get_seatmap_with_session.assert_not_awaited()
        assert bundle_v2.source_snapshot_id == bundle_v1.source_snapshot_id
        assert bundle_v2.pricing_snapshot_id != bundle_v1.pricing_snapshot_id
        assert bundle_v2.retrieved_at == T0  # Preserved original CGV retrieval time
        assert bundle_v2.pricing_calculated_at == T2  # New calculation time
        assert bundle_v2.pricing_version == 2
        assert bundle_v2.source_type == SnapshotSourceType.PRICING_REFRESH
        v2_seats = {s.seat_id: s for s in bundle_v2.pricing_snapshot.pricing_result.seats}
        assert v2_seats["00100101"].selling_price == 104000  # 79k + 25k
        assert v2_seats["01200401"].selling_price == 191000  # 151k + 40k
        assert bundle_v2.pricing_snapshot.pricing_result.sweet_box_pairs[0].selling_pair_price == 382000

        # 7. Verify historical reproducibility & retrieval operations
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            latest = await service.get_snapshot(
                session, source_snapshot_id=bundle_v1.source_snapshot_id
            )
            hist_v1_by_ver = await service.get_snapshot(
                session,
                source_snapshot_id=bundle_v1.source_snapshot_id,
                pricing_version=1,
            )
            hist_v1_by_id = await service.get_pricing_snapshot(
                session, pricing_snapshot_id=bundle_v1.pricing_snapshot_id
            )
            all_pricing = await service.list_pricing_snapshots(
                session, source_snapshot_id=bundle_v1.source_snapshot_id
            )
            latest_for_showtime = await service.get_latest_snapshot_for_showtime(
                session,
                cinema_id="006",
                session_id="15383134",
                show_date="2026-11-23",
            )

        # Persistence round-trip: reconstructed source snapshot remains deeply immutable
        assert isinstance(latest.source_snapshot.seatmap.rows, tuple)
        assert isinstance(latest.source_snapshot.seatmap.seats, tuple)
        assert isinstance(latest.source_snapshot.seatmap.rows[0].positions, tuple)
        with pytest.raises(AttributeError):
            latest.source_snapshot.seatmap.rows.clear()  # type: ignore[attr-defined]
        with pytest.raises(ValidationError):
            latest.source_snapshot.seatmap.seats[0].status = "Sold"  # type: ignore[misc]

        # Seat count, row ordering, statuses, prices preserved
        assert len(latest.source_snapshot.seatmap.rows) == len(bundle_v1.source_snapshot.seatmap.rows)
        assert len(latest.source_snapshot.seatmap.seats) == len(bundle_v1.source_snapshot.seatmap.seats)
        assert [r.row_label for r in latest.source_snapshot.seatmap.rows] == ["A", "L"]

        # PricingService can still calculate prices from reconstructed normalized seat map
        recalc_v2 = PricingService().calculate_seatmap(
            latest.source_snapshot.seatmap, cfg_v2, pricing_calculated_at=T2
        )
        assert recalc_v2.model_dump() == bundle_v2.pricing_snapshot.pricing_result.model_dump()

        # Latest is v2 (PRICING_REFRESH at T2)
        assert latest.pricing_snapshot_id == bundle_v2.pricing_snapshot_id
        assert latest.pricing_version == 2
        assert latest.retrieved_at == T0

        # Historical v1 is completely unaltered (immutable)
        assert hist_v1_by_ver.pricing_snapshot_id == bundle_v1.pricing_snapshot_id
        assert hist_v1_by_id.pricing_snapshot_id == bundle_v1.pricing_snapshot_id
        assert hist_v1_by_id.pricing_version == 1
        assert hist_v1_by_id.pricing_snapshot.applied_deltas == {
            "STANDARD": 10000,
            "VIP": 15000,
            "SWEET_BOX": 20000,
        }
        assert hist_v1_by_id.pricing_snapshot.pricing_result.seats[0].selling_price == 89000

        # list_pricing_snapshots ordered newest first (v2 then v1)
        assert [p.pricing_version for p in all_pricing] == [2, 1]
        assert latest_for_showtime is not None
        assert latest_for_showtime.pricing_snapshot_id == bundle_v2.pricing_snapshot_id

        # 8. Foreign-key integrity: invalid source_snapshot_id or pricing_version rejected by PostgreSQL
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bad_fk_record = PricingSnapshotRecord(
                id=uuid4(),
                source_snapshot_id=uuid4(),  # Nonexistent FK
                pricing_version=1,
                pricing_model="DELTA",
                currency="VND",
                source_type="CGV_FETCH",
                applied_deltas_json={"STANDARD": 0, "VIP": 0, "SWEET_BOX": 0},
                pricing_result_json={},
                diagnostics_json={},
                pricing_calculated_at=T1,
                created_at=T1,
            )
            session.add(bad_fk_record)
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            bad_ver_fk = PricingSnapshotRecord(
                id=uuid4(),
                source_snapshot_id=bundle_v1.source_snapshot_id,
                pricing_version=999,  # Nonexistent pricing_configs.pricing_version FK
                pricing_model="DELTA",
                currency="VND",
                source_type="PRICING_REFRESH",
                applied_deltas_json={"STANDARD": 0, "VIP": 0, "SWEET_BOX": 0},
                pricing_result_json={},
                diagnostics_json={},
                pricing_calculated_at=T1,
                created_at=T1,
            )
            session.add(bad_ver_fk)
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()

        # 9. Atomic rollback test: if pricing snapshot insert fails, source snapshot is rolled back too
        failing_pricing_repo = SnapshotRepository()
        failing_pricing_repo.create_pricing_snapshot = AsyncMock(  # type: ignore[method-assign]
            side_effect=OperationalError("INSERT pricing_snapshots", {}, Exception("Disk full"))
        )
        svc_atomic_fail = SnapshotService(
            session_manager=session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=pricing_config_repo,
            snapshot_repo=failing_pricing_repo,
        )

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            before_src_count = len(
                (await session.execute(select(CGVSourceSnapshotRecord))).scalars().all()
            )
            with pytest.raises(SnapshotPersistenceError):
                await svc_atomic_fail.fetch_and_create_snapshot(
                    session,
                    cinema_id="006",
                    session_id="15383134",
                    show_date="2026-11-23",
                    retrieved_at=T3,
                    pricing_calculated_at=T3,
                )
            await session.commit()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            after_src_count = len(
                (await session.execute(select(CGVSourceSnapshotRecord))).scalars().all()
            )
        assert after_src_count == before_src_count  # Zero orphaned source snapshot!

        # 10. Concurrent snapshot creation + concurrent pricing config update
        async def create_concurrent_snapshot(offset_sec: int):
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                b = await service.fetch_and_create_snapshot(
                    s,
                    cinema_id="006",
                    session_id="15383134",
                    show_date="2026-11-23",
                    retrieved_at=T3 + timedelta(seconds=offset_sec),
                    pricing_calculated_at=T3 + timedelta(seconds=offset_sec),
                )
                await s.commit()
                return b

        async def update_config_to_v3():
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                c = await pricing_config_repo.set_active_config(
                    s,
                    standard_delta_vnd=35000,
                    vip_delta_vnd=40000,
                    sweet_box_delta_vnd=50000,
                    description="v3 concurrent",
                )
                await s.commit()
                return c

        c_b1, c_v3, c_b2 = await asyncio.gather(
            create_concurrent_snapshot(1),
            update_config_to_v3(),
            create_concurrent_snapshot(2),
        )
        assert c_v3.pricing_version == 3
        # Every concurrently created snapshot must have a SINGLE consistent version across all seats & pairs
        for b in (c_b1, c_b2):
            v = b.pricing_version
            assert v in (2, 3)
            assert all(seat.pricing_version == v for seat in b.pricing_snapshot.pricing_result.seats)
            assert all(pair.pricing_version == v for pair in b.pricing_snapshot.pricing_result.sweet_box_pairs)

        # 11. Downgrade safety guard aborts when NULL pricing_version exists
        with pytest.raises(Exception) as exc_info:
            await asyncio.to_thread(
                command.downgrade,
                alembic_cfg,
                "0006_add_resolution_provenance_to_snapshot_room_contexts",
            )
        assert "ABORTING DOWNGRADE" in str(exc_info.value)

        # Clean up baseline snapshots to permit safe downgrade
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.execute(
                text(f"DELETE FROM {schema_name}.pricing_snapshots WHERE pricing_version IS NULL")
            )
            await session.commit()

        # Downgrade migrations cleanly back to base
        await asyncio.to_thread(command.downgrade, alembic_cfg, "base")

        async with test_mgr.engine.connect() as conn:
            for tbl in ("pricing_snapshots", "cgv_source_snapshots", "pricing_configs"):
                res = await conn.execute(text(f"SELECT to_regclass('{schema_name}.{tbl}')"))
                assert res.scalar_one() is None

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
