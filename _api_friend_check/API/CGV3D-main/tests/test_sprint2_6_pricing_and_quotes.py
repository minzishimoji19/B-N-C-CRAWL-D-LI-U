"""Sprint 2.6 Comprehensive Test Suite: Pricing Decoupling, Booking Quotes & Database Integrity.

Covers:
1. Migration 0007 downgrade and upgrade safety guards.
2. Snapshot creation baseline decoupling (CGV_BASELINE without active pricing config).
3. Secure customer capability token (256-bit entropy, hash storage, constant-time verification).
4. Quote IDOR protection (403 on missing/invalid token).
5. Operator authentication and quote price updates (X-Admin-Api-Key, operator_id assignment).
6. PostgreSQL trigger breakdown validation (trg_validate_booking_quote_breakdown).
7. Sweet Box pair pricing arithmetic (pair-level, no per-seat division).
8. Quote lifecycle, optimistic concurrency (version_id), dynamic expiration, repricing, and terminal acceptance.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.api.dependencies import get_db
from app.core.config import Settings, get_settings
from app.db.base import Base
from app.db.models.quote import BookingQuoteRecord
from app.db.session import DatabaseManager
from app.integrations.cgv.models import SeatMapResponse
from app.integrations.cgv.normalizer import CGVNormalizer
from app.main import create_app
from app.schemas.quote import (
    OrdinarySeatBreakdown,
    QuoteBreakdownSchema,
    SweetBoxPairBreakdown,
)
from app.services.pricing.models import PricingModel
from app.services.pricing.service import PricingService
from app.services.quotes.service import QuoteService
from app.services.snapshots.models import SnapshotSourceType
from app.services.snapshots.repository import SnapshotRepository

TEST_ADMIN_API_KEY = "sprint-2-6-test-admin-key"
T0 = datetime(2026, 11, 24, 10, 0, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 11, 24, 10, 1, 0, tzinfo=timezone.utc)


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


def _sample_cgv_seatmap_response() -> SeatMapResponse:
    """Create sample CGV SeatMapResponse with Standard and Sweet Box seats."""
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
                        "price": 85000,
                        "real_price": 85000,
                        "price_u22": 70000,
                        "name": "Standard",
                        "combo": 1,
                        "couple_code": None,
                    },
                    {
                        "id": "2",
                        "areacode": "00100201",
                        "areanumber": "00100201",
                        "seat_type_name": "Standard",
                        "status": "Empty",
                        "price": 85000,
                        "real_price": 85000,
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
                        "id": "7",
                        "areacode": "01200701",
                        "areanumber": "01200701",
                        "seat_type_name": "Sweet Box",
                        "status": "Empty",
                        "price": 300000,
                        "real_price": 150000,
                        "price_u22": 190000,
                        "name": "Sweet Box",
                        "combo": 2,
                        "couple_code": "82",
                    },
                    {
                        "id": "8",
                        "areacode": "01200801",
                        "areanumber": "01200801",
                        "seat_type_name": "Sweet Box",
                        "status": "Empty",
                        "price": 300000,
                        "real_price": 150000,
                        "price_u22": 190000,
                        "name": "Sweet Box",
                        "combo": 2,
                        "couple_code": "82",
                    },
                ],
            },
        ]
    )


def make_test_settings(db_url: str) -> Settings:
    return Settings(
        _env_file=None,
        APP_NAME="Sprint 2.6 Test",
        APP_ENV="test",
        DEBUG=False,
        API_V1_PREFIX="/api/v1",
        DATABASE_URL=db_url,
        ADMIN_API_KEY=TEST_ADMIN_API_KEY,
        QUOTE_OFFER_TTL_MINUTES=15,
        LOG_LEVEL="INFO",
    )


# =============================================================================
# 1. Unit Tests: Baseline Pricing Decoupling & Sweet Box Calculation
# =============================================================================


def test_pricing_service_create_baseline_result() -> None:
    """Baseline result retains original prices, sets selling_price=None, preserves Sweet Box pair."""
    normalizer = CGVNormalizer()
    seatmap = normalizer.normalize_seatmap(
        _sample_cgv_seatmap_response(),
        cinema_id="006",
        session_id="9999",
        show_date="2026-11-24",
    )
    svc = PricingService()
    baseline = svc.create_baseline_result(seatmap, pricing_calculated_at=T0)

    assert baseline.pricing_version is None
    assert baseline.pricing_model == PricingModel.CGV_BASELINE
    assert baseline.currency == "VND"
    assert baseline.applied_deltas == {}

    # Standard seats
    seat_map = {s.seat_id: s for s in baseline.seats}
    assert seat_map["00100101"].original_price == 85000
    assert seat_map["00100101"].selling_price is None
    assert seat_map["00100101"].applicable_delta is None
    assert seat_map["00100101"].is_priced is False
    assert seat_map["00100101"].is_selectable is True

    # Sweet Box pair (treated as indivisible pair)
    assert len(baseline.sweet_box_pairs) == 1
    pair = baseline.sweet_box_pairs[0]
    assert pair.original_pair_price == 300000
    assert pair.selling_pair_price is None
    assert pair.pair_delta is None
    assert set(pair.seat_ids) == {"01200701", "01200801"}


def test_quote_breakdown_schema_validation() -> None:
    """Pydantic validation verifies breakdown arithmetic, Sweet Box pair integrity, and partial quoting rules."""
    seat_1 = OrdinarySeatBreakdown(
        seat_identity="00100101",
        original_price_vnd=85000,
        operator_selling_price_vnd=90000,
    )
    pair_1 = SweetBoxPairBreakdown(
        couple_code="82",
        seat_identities=("01200701", "01200801"),
        original_pair_price_vnd=300000,
        operator_selling_pair_price_vnd=320000,
    )

    # Valid breakdown
    breakdown = QuoteBreakdownSchema(
        ordinary_seats=(seat_1,),
        sweetbox_pairs=(pair_1,),
    )
    assert breakdown.calculated_original_total == 385000
    assert breakdown.calculated_selling_total == 410000

    # Partial quoting (one quoted, one unquoted) raises ValueError
    unquoted_pair = SweetBoxPairBreakdown(
        couple_code="82",
        seat_identities=("01200701", "01200801"),
        original_pair_price_vnd=300000,
        operator_selling_pair_price_vnd=None,
    )
    with pytest.raises(ValueError, match="Partial quoting is invalid"):
        QuoteBreakdownSchema(
            ordinary_seats=(seat_1,),
            sweetbox_pairs=(unquoted_pair,),
        )

    # Duplicate seat identity across components raises ValueError
    duplicate_ord_seat = OrdinarySeatBreakdown(
        seat_identity="01200701",  # Same as in pair_1
        original_price_vnd=150000,
        operator_selling_price_vnd=160000,
    )
    with pytest.raises(ValueError, match="Duplicate seat identity"):
        QuoteBreakdownSchema(
            ordinary_seats=(duplicate_ord_seat,),
            sweetbox_pairs=(pair_1,),
        )


def test_quote_token_entropy_and_hash_verification() -> None:
    """Capability token must have 256 bits entropy, single return, and match sha256 hash."""
    svc = QuoteService()
    token = svc.generate_capability_token()
    assert len(token) >= 43  # 32 bytes base64 url-safe is 43 chars
    token_hash = svc.hash_capability_token(token)
    assert len(token_hash) == 64
    assert token_hash == hashlib.sha256(token.encode("ascii")).hexdigest()

    # Constant-time comparison
    assert svc.verify_capability_token(token, token_hash) is True
    assert svc.verify_capability_token("wrong_token", token_hash) is False
    assert svc.verify_capability_token(token, "wrong_hash") is False


# =============================================================================
# 2. PostgreSQL Integration Tests: Migrations, Triggers, Concurrency & API
# =============================================================================


@pytest.mark.integration
@pytest.mark.asyncio
async def test_migration_0007_and_database_trigger_enforcement(tmp_path: Path) -> None:
    """Direct PostgreSQL test verifying Migration 0007 downgrade guard and fn_validate_booking_quote_breakdown()."""
    settings = get_settings()
    schema_name = "sprint26_trigger_test"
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
        # 1. Run migrations to 0007 (Sprint 2.6 target)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "0007_decouple_pricing_and_add_booking_quotes")

        source_id = uuid4()
        pricing_id = uuid4()

        # Seed source snapshot and baseline pricing snapshot
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.execute(
                text(
                    f"""
                    INSERT INTO {schema_name}.cgv_source_snapshots (
                        id, cinema_id, session_id, show_date, retrieved_at, created_at, source_payload_json, diagnostics_json
                    ) VALUES (
                        :id, '006', '9999', '2026-11-24', NOW(), NOW(), '{{}}'::jsonb, '{{}}'::jsonb
                    )
                    """
                ),
                {"id": source_id},
            )
            await session.execute(
                text(
                    f"""
                    INSERT INTO {schema_name}.pricing_snapshots (
                        id, source_snapshot_id, pricing_version, pricing_model, currency, source_type,
                        applied_deltas_json, pricing_result_json, diagnostics_json, pricing_calculated_at, created_at
                    ) VALUES (
                        :id, :source_id, NULL, 'CGV_BASELINE', 'VND', 'CGV_FETCH',
                        '{{}}'::jsonb, '{{}}'::jsonb, '{{}}'::jsonb, NOW(), NOW()
                    )
                    """
                ),
                {"id": pricing_id, "source_id": source_id},
            )
            await session.commit()

        # 2. Test Migration 0007 Downgrade Guard: Fails if pricing_version IS NULL exists
        with pytest.raises(Exception) as exc_info:
            await asyncio.to_thread(command.downgrade, alembic_cfg, "-1")
        assert "ABORTING DOWNGRADE" in str(exc_info.value)
        assert "pricing_snapshots" in str(exc_info.value)

        # 3. Test Database Trigger: trg_validate_booking_quote_breakdown
        quote_id_1 = uuid4()
        token_hash = hashlib.sha256(b"dummy_token").hexdigest()

        # A. Trigger rejects mismatched total original price
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            with pytest.raises((IntegrityError, DBAPIError)) as exc:
                await session.execute(
                    text(
                        f"""
                        INSERT INTO {schema_name}.booking_quotes (
                            id, source_snapshot_id, customer_token_hash, quote_status, comparison_status,
                            cgv_original_total_vnd, operator_selling_total_vnd, quote_breakdown_json,
                            version_id, created_at, updated_at
                        ) VALUES (
                            :id, :source_id, :token_hash, 'DRAFT', 'UNQUOTED',
                            90000, NULL, CAST(:breakdown AS jsonb),
                            1, NOW(), NOW()
                        )
                        """
                    ),
                    {
                        "id": quote_id_1,
                        "source_id": source_id,
                        "token_hash": token_hash,
                        "breakdown": '{"ordinary_seats":[{"seat_identity":"A1","original_price_vnd":85000,"operator_selling_price_vnd":null}],"sweetbox_pairs":[]}',
                    },
                )
            assert "does not match cgv_original_total_vnd" in str(exc.value)

        # B. Trigger rejects offered quote with mismatched selling price sum
        quote_id_2 = uuid4()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            with pytest.raises((IntegrityError, DBAPIError)) as exc:
                await session.execute(
                    text(
                        f"""
                        INSERT INTO {schema_name}.booking_quotes (
                            id, source_snapshot_id, customer_token_hash, quote_status, comparison_status,
                            cgv_original_total_vnd, operator_selling_total_vnd, quote_breakdown_json,
                            version_id, expires_at, created_at, updated_at
                        ) VALUES (
                            :id, :source_id, :token_hash, 'OFFERED', 'MORE_EXPENSIVE',
                            85000, 150000, CAST(:breakdown AS jsonb),
                            1, NOW() + INTERVAL '15 minutes', NOW(), NOW()
                        )
                        """
                    ),
                    {
                        "id": quote_id_2,
                        "source_id": source_id,
                        "token_hash": token_hash,
                        "breakdown": '{"ordinary_seats":[{"seat_identity":"A1","original_price_vnd":85000,"operator_selling_price_vnd":100000}],"sweetbox_pairs":[]}',
                    },
                )
            assert "does not match operator_selling_total_vnd" in str(exc.value)

        # C. Valid insert succeeds in PostgreSQL
        quote_id_valid = uuid4()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.execute(
                text(
                    f"""
                    INSERT INTO {schema_name}.booking_quotes (
                        id, source_snapshot_id, customer_token_hash, quote_status, comparison_status,
                        cgv_original_total_vnd, operator_selling_total_vnd, quote_breakdown_json,
                        version_id, created_at, updated_at
                    ) VALUES (
                        :id, :source_id, :token_hash, 'DRAFT', 'UNQUOTED',
                        85000, NULL, CAST(:breakdown AS jsonb),
                        1, NOW(), NOW()
                    )
                    """
                ),
                {
                    "id": quote_id_valid,
                    "source_id": source_id,
                    "token_hash": token_hash,
                    "breakdown": '{"ordinary_seats":[{"seat_identity":"A1","original_price_vnd":85000,"operator_selling_price_vnd":null}],"sweetbox_pairs":[]}',
                },
            )
            await session.commit()

        # D. Test Migration 0007 Downgrade Guard: Fails if booking_quotes table has records
        with pytest.raises(Exception) as exc_info:
            await asyncio.to_thread(command.downgrade, alembic_cfg, "-1")
        assert "ABORTING DOWNGRADE" in str(exc_info.value)
        assert "booking_quotes" in str(exc_info.value)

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
async def test_quote_full_lifecycle_and_api_contract(tmp_path: Path) -> None:
    """Full API contract test for Quote creation, operator repricing, IDOR checks, expiration, and acceptance."""
    settings = get_settings()
    schema_name = "sprint26_api_test"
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
        # Run migrations to head
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # Create baseline snapshot in DB
        normalizer = CGVNormalizer()
        raw = _sample_cgv_seatmap_response()
        seatmap = normalizer.normalize_seatmap(raw, cinema_id="006", session_id="9999", show_date="2026-11-24")

        pricing_svc = PricingService()
        baseline_res = pricing_svc.create_baseline_result(seatmap, pricing_calculated_at=T0)

        snapshot_repo = SnapshotRepository()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            source_snap = await snapshot_repo.create_source_snapshot(
                session,
                cinema_id="006",
                session_id="9999",
                show_date="2026-11-24",
                seatmap=seatmap,
                retrieved_at=T0,
            )
            pricing_snap = await snapshot_repo.create_pricing_snapshot(
                session,
                source_snapshot_id=source_snap.snapshot_id,
                pricing_result=baseline_res,
                source_type=SnapshotSourceType.CGV_FETCH,
            )
            await session.commit()

        # Build FastAPI test client pointing to test schema
        app_settings = make_test_settings(settings.DATABASE_URL)
        app = create_app(custom_settings=app_settings)

        async def override_get_db():
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                yield s
                if s.in_transaction():
                    await s.commit()

        app.dependency_overrides[get_db] = override_get_db

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://testserver"
        ) as client:
            # 1. Customer creates a Quote with 1 standard seat + 1 Sweet Box pair (both seat IDs specified)
            create_payload = {
                "source_snapshot_id": str(source_snap.snapshot_id),
                "seat_identities": ["00100101", "01200701", "01200801"],
            }
            res_create = await client.post("/api/v1/quotes", json=create_payload)
            assert res_create.status_code == 201
            create_data = res_create.json()["data"]

            quote_id = create_data["quote_id"]
            customer_token = create_data["customer_access_secret"]
            assert customer_token is not None
            assert len(customer_token) >= 43
            assert create_data["quote_status"] == "DRAFT"
            assert create_data["cgv_original_total_vnd"] == 385000  # 85k + 300k
            assert create_data["operator_selling_total_vnd"] is None
            assert create_data["price_difference_vnd"] is None
            assert create_data["version_id"] == 1

            # 2. IDOR Protection: GET quote without token returns 403
            res_get_no_auth = await client.get(f"/api/v1/quotes/{quote_id}")
            assert res_get_no_auth.status_code == 403

            # GET quote with invalid token returns 403
            res_get_bad_auth = await client.get(
                f"/api/v1/quotes/{quote_id}",
                headers={"X-Quote-Token": "invalid_token_1234567890123456789012"},
            )
            assert res_get_bad_auth.status_code == 403

            # GET quote with valid customer token returns 200 (customer_access_secret NOT in read response)
            res_get_auth = await client.get(
                f"/api/v1/quotes/{quote_id}",
                headers={"X-Quote-Token": customer_token},
            )
            assert res_get_auth.status_code == 200
            get_data = res_get_auth.json()["data"]
            assert get_data["customer_access_secret"] is None
            assert get_data["quote_status"] == "DRAFT"

            # Operator can view quote with X-Admin-Api-Key
            res_admin_get = await client.get(
                f"/api/v1/quotes/{quote_id}",
                headers={"X-Admin-Api-Key": TEST_ADMIN_API_KEY},
            )
            assert res_admin_get.status_code == 200

            # 3. Operator Price Update: Requires X-Admin-Api-Key
            price_update_payload = {
                "expected_version_id": 1,
                "operator_notes": "Special discount applied",
                "ordinary_seat_prices": {"00100101": 80000},
                "sweetbox_pair_prices": {"82": 280000},
            }
            # Missing admin key fails with 401
            res_unauth_put = await client.put(f"/api/v1/quotes/{quote_id}/price", json=price_update_payload)
            assert res_unauth_put.status_code == 401

            # Valid admin key succeeds
            res_put = await client.put(
                f"/api/v1/quotes/{quote_id}/price",
                json=price_update_payload,
                headers={"X-Admin-Api-Key": TEST_ADMIN_API_KEY},
            )
            assert res_put.status_code == 200
            put_data = res_put.json()["data"]
            assert put_data["quote_status"] == "OFFERED"
            assert put_data["operator_id"] == "ADMIN_API_CLIENT"
            assert put_data["operator_selling_total_vnd"] == 360000  # 80k + 280k
            assert put_data["cgv_original_total_vnd"] == 385000
            assert put_data["price_difference_vnd"] == -25000  # Cheaper by 25k VND
            assert put_data["comparison_status"] == "CHEAPER"
            assert put_data["version_id"] == 2
            assert put_data["expires_at"] is not None

            # 4. Optimistic Concurrency Check: Stale expected_version_id returns 409
            stale_payload = {
                "expected_version_id": 1,  # Stale! Current version is 2
                "operator_notes": "Stale update",
                "ordinary_seat_prices": {"00100101": 80000},
                "sweetbox_pair_prices": {"82": 280000},
            }
            res_stale = await client.put(
                f"/api/v1/quotes/{quote_id}/price",
                json=stale_payload,
                headers={"X-Admin-Api-Key": TEST_ADMIN_API_KEY},
            )
            assert res_stale.status_code == 409
            assert res_stale.json()["error"]["code"] == "QUOTE_REVISED_CONCURRENTLY"

            # 5. Dynamic Expiration & Repricing:
            # Artificially expire the quote by updating expires_at in the database
            async with test_mgr.session_factory() as session:
                await session.execute(text(f'SET search_path TO "{schema_name}"'))
                await session.execute(
                    text(
                        f"UPDATE {schema_name}.booking_quotes SET expires_at = NOW() - INTERVAL '1 minute' WHERE id = :id"
                    ),
                    {"id": UUID(quote_id)},
                )
                await session.commit()

            # Customer viewing quote sees EXPIRED
            res_view_expired = await client.get(
                f"/api/v1/quotes/{quote_id}",
                headers={"X-Quote-Token": customer_token},
            )
            assert res_view_expired.status_code == 200
            assert res_view_expired.json()["data"]["quote_status"] == "EXPIRED"

            # Customer attempting to accept expired quote returns 409 QUOTE_EXPIRED
            res_accept_expired = await client.post(
                f"/api/v1/quotes/{quote_id}/accept",
                json={"expected_version_id": 2},
                headers={"X-Quote-Token": customer_token},
            )
            assert res_accept_expired.status_code == 409
            assert res_accept_expired.json()["error"]["code"] == "QUOTE_EXPIRED"

            # Operator repricing an expired quote: succeeds and transitions back to OFFERED
            reprice_payload = {
                "expected_version_id": 2,
                "operator_notes": "Repriced after expiration",
                "ordinary_seat_prices": {"00100101": 82000},
                "sweetbox_pair_prices": {"82": 285000},
            }
            res_reprice = await client.put(
                f"/api/v1/quotes/{quote_id}/price",
                json=reprice_payload,
                headers={"X-Admin-Api-Key": TEST_ADMIN_API_KEY},
            )
            assert res_reprice.status_code == 200
            reprice_data = res_reprice.json()["data"]
            assert reprice_data["quote_status"] == "OFFERED"
            assert reprice_data["version_id"] == 3
            assert reprice_data["operator_selling_total_vnd"] == 367000

            # 6. Customer Acceptance:
            res_accept = await client.post(
                f"/api/v1/quotes/{quote_id}/accept",
                json={"expected_version_id": 3},
                headers={"X-Quote-Token": customer_token},
            )
            assert res_accept.status_code == 200
            accept_data = res_accept.json()["data"]
            assert accept_data["quote_status"] == "ACCEPTED"
            assert accept_data["version_id"] == 3

            # 7. Terminal State Protection:
            # Cannot reprice an accepted quote
            res_post_accept_reprice = await client.put(
                f"/api/v1/quotes/{quote_id}/price",
                json={
                    "ordinary_seat_prices": {"00100101": 85000},
                    "sweetbox_pair_prices": {"82": 290000},
                },
                headers={"X-Admin-Api-Key": TEST_ADMIN_API_KEY},
            )
            assert res_post_accept_reprice.status_code == 409
            assert res_post_accept_reprice.json()["error"]["code"] == "INVALID_QUOTE_STATE"

            # Cannot cancel an accepted quote
            res_post_accept_cancel = await client.post(
                f"/api/v1/quotes/{quote_id}/cancel",
                json={"reason": "Customer changed mind"},
                headers={"X-Quote-Token": customer_token},
            )
            assert res_post_accept_cancel.status_code == 409
            assert res_post_accept_cancel.json()["error"]["code"] == "INVALID_QUOTE_STATE"

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
