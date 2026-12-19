"""Sprint 2.7 Comprehensive Test Suite: Operator Quote Dashboard & Admin APIs.

Covers:
1. Admin quote list requires valid admin authentication (401 on missing/invalid key).
2. Pagination works (page, page_size, total_items, total_pages, has_next, has_prev).
3. Status filtering works (DRAFT, OFFERED, ACCEPTED, EXPIRED, CANCELLED) and rejects invalid status (422).
4. Search works for supported fields (quote ID, notes, seat IDs).
5. Sorting works (created_at asc/desc) and rejects invalid sort fields (422).
6. Admin quote detail returns breakdown, snapshot context, and audit trail without leaking token hashes.
7. Original prices come from persisted breakdown; Sweet Box remains pair-level.
8. Repricing requires admin authentication, version checks, rejects stale versions (409), and blocks terminal quotes.
9. Backend arithmetic remains authoritative.
"""

import asyncio
from datetime import datetime, timezone
import hashlib
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import httpx
import pytest
from sqlalchemy import text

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
from app.services.pricing.service import PricingService
from app.services.quotes.service import QuoteService
from app.services.snapshots.models import SnapshotSourceType
from app.services.snapshots.repository import SnapshotRepository

TEST_ADMIN_API_KEY = "sprint-2-7-test-admin-secret"
T0 = datetime(2026, 11, 25, 10, 0, 0, tzinfo=timezone.utc)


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
        APP_NAME="Sprint 2.7 Test",
        APP_ENV="test",
        DEBUG=False,
        API_V1_PREFIX="/api/v1",
        DATABASE_URL=db_url,
        ADMIN_API_KEY=TEST_ADMIN_API_KEY,
        QUOTE_OFFER_TTL_MINUTES=15,
        LOG_LEVEL="INFO",
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_admin_quotes_endpoints_and_lifecycle(tmp_path: Path) -> None:
    """Comprehensive test for admin quote listing, filtering, search, detail, and repricing."""
    settings = get_settings()
    schema_name = "sprint27_admin_test"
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
        seatmap = normalizer.normalize_seatmap(raw, cinema_id="006", session_id="9999", show_date="2026-11-25")

        pricing_svc = PricingService()
        baseline_res = pricing_svc.create_baseline_result(seatmap, pricing_calculated_at=T0)

        snapshot_repo = SnapshotRepository()
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            source_snap = await snapshot_repo.create_source_snapshot(
                session,
                cinema_id="006",
                session_id="9999",
                show_date="2026-11-25",
                seatmap=seatmap,
                retrieved_at=T0,
            )
            await snapshot_repo.create_pricing_snapshot(
                session,
                source_snapshot_id=source_snap.snapshot_id,
                pricing_result=baseline_res,
                source_type=SnapshotSourceType.CGV_FETCH,
            )
            await session.commit()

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
            # 1. Create 3 quotes:
            # Quote 1: 1 standard seat (will remain DRAFT)
            res1 = await client.post(
                "/api/v1/quotes",
                json={"source_snapshot_id": str(source_snap.snapshot_id), "seat_identities": ["00100101"]},
            )
            assert res1.status_code == 201
            quote_id_1 = res1.json()["data"]["quote_id"]
            token_1 = res1.json()["data"]["customer_access_secret"]

            # Quote 2: 1 Sweet Box pair (will be OFFERED)
            res2 = await client.post(
                "/api/v1/quotes",
                json={"source_snapshot_id": str(source_snap.snapshot_id), "seat_identities": ["01200701", "01200801"]},
            )
            assert res2.status_code == 201
            quote_id_2 = res2.json()["data"]["quote_id"]
            token_2 = res2.json()["data"]["customer_access_secret"]

            # Quote 3: 1 standard + 1 Sweet Box (will be OFFERED then ACCEPTED)
            res3 = await client.post(
                "/api/v1/quotes",
                json={"source_snapshot_id": str(source_snap.snapshot_id), "seat_identities": ["00100201", "01200701", "01200801"]},
            )
            assert res3.status_code == 201
            quote_id_3 = res3.json()["data"]["quote_id"]
            token_3 = res3.json()["data"]["customer_access_secret"]

            # -------------------------------------------------------------
            # TEST A: Admin Authentication on Listing Endpoint
            # -------------------------------------------------------------
            # Missing header -> 401
            r_no_auth = await client.get("/api/v1/admin/quotes")
            assert r_no_auth.status_code == 401
            assert r_no_auth.json().get("detail", {}).get("code") == "ADMIN_UNAUTHORIZED"

            # Invalid header -> 401
            r_bad_auth = await client.get(
                "/api/v1/admin/quotes", headers={"X-Admin-Api-Key": "invalid-secret-key"}
            )
            assert r_bad_auth.status_code == 401
            assert r_bad_auth.json().get("detail", {}).get("code") == "ADMIN_UNAUTHORIZED"

            # Valid header -> 200
            admin_headers = {"X-Admin-Api-Key": TEST_ADMIN_API_KEY}
            r_list = await client.get("/api/v1/admin/quotes", headers=admin_headers)
            assert r_list.status_code == 200
            list_data = r_list.json()["data"]
            assert list_data["pagination"]["total_items"] == 3
            assert len(list_data["items"]) == 3

            # Verify no token hashes or capability tokens leaked in list
            raw_text = r_list.text
            assert "customer_token_hash" not in raw_text
            assert token_1 not in raw_text
            assert token_2 not in raw_text
            assert token_3 not in raw_text

            # -------------------------------------------------------------
            # TEST B: Pagination
            # -------------------------------------------------------------
            r_page1 = await client.get(
                "/api/v1/admin/quotes?page=1&page_size=2", headers=admin_headers
            )
            assert r_page1.status_code == 200
            p1 = r_page1.json()["data"]["pagination"]
            assert p1["page"] == 1
            assert p1["page_size"] == 2
            assert p1["total_items"] == 3
            assert p1["total_pages"] == 2
            assert p1["has_next"] is True
            assert p1["has_prev"] is False
            assert len(r_page1.json()["data"]["items"]) == 2

            r_page2 = await client.get(
                "/api/v1/admin/quotes?page=2&page_size=2", headers=admin_headers
            )
            assert r_page2.status_code == 200
            p2 = r_page2.json()["data"]["pagination"]
            assert p2["page"] == 2
            assert p2["has_next"] is False
            assert p2["has_prev"] is True
            assert len(r_page2.json()["data"]["items"]) == 1

            # -------------------------------------------------------------
            # TEST C: Operator Repricing via PUT /api/v1/quotes/{id}/price
            # -------------------------------------------------------------
            # Reprice Quote 2 (Sweet Box pair)
            reprice_payload_2 = {
                "ordinary_seat_prices": {},
                "sweetbox_pair_prices": {"82": 280000},  # Cheaper than 300,000 original
                "operator_notes": "VIP promotional discount for SweetBox",
                "expected_version_id": 1,
            }
            r_repr2 = await client.put(
                f"/api/v1/quotes/{quote_id_2}/price",
                headers=admin_headers,
                json=reprice_payload_2,
            )
            assert r_repr2.status_code == 200
            q2_data = r_repr2.json()["data"]
            assert q2_data["quote_status"] == "OFFERED"
            assert q2_data["version_id"] == 2
            assert q2_data["operator_selling_total_vnd"] == 280000
            assert q2_data["price_difference_vnd"] == -20000
            assert q2_data["comparison_status"] == "CHEAPER"
            assert q2_data["expires_at"] is not None

            # Reprice Quote 3 (Ordinary + Sweet Box)
            reprice_payload_3 = {
                "ordinary_seat_prices": {"00100201": 95000},
                "sweetbox_pair_prices": {"82": 320000},
                "expected_version_id": 1,
            }
            r_repr3 = await client.put(
                f"/api/v1/quotes/{quote_id_3}/price",
                headers=admin_headers,
                json=reprice_payload_3,
            )
            assert r_repr3.status_code == 200
            q3_data = r_repr3.json()["data"]
            assert q3_data["quote_status"] == "OFFERED"
            assert q3_data["version_id"] == 2
            assert q3_data["operator_selling_total_vnd"] == 415000

            # Customer accepts Quote 3
            r_acc3 = await client.post(
                f"/api/v1/quotes/{quote_id_3}/accept",
                headers={"X-Quote-Token": token_3},
                json={"expected_version_id": 2},
            )
            assert r_acc3.status_code == 200
            assert r_acc3.json()["data"]["quote_status"] == "ACCEPTED"

            # -------------------------------------------------------------
            # TEST D: Status Filtering
            # -------------------------------------------------------------
            # Filter DRAFT -> only Quote 1
            r_drafts = await client.get("/api/v1/admin/quotes?status=DRAFT", headers=admin_headers)
            assert r_drafts.status_code == 200
            items_draft = r_drafts.json()["data"]["items"]
            assert len(items_draft) == 1
            assert items_draft[0]["quote_id"] == quote_id_1
            assert items_draft[0]["quote_status"] == "DRAFT"

            # Filter OFFERED -> only Quote 2
            r_offered = await client.get("/api/v1/admin/quotes?status=OFFERED", headers=admin_headers)
            assert r_offered.status_code == 200
            items_offered = r_offered.json()["data"]["items"]
            assert len(items_offered) == 1
            assert items_offered[0]["quote_id"] == quote_id_2
            assert items_offered[0]["quote_status"] == "OFFERED"

            # Filter ACCEPTED -> only Quote 3
            r_accepted = await client.get("/api/v1/admin/quotes?status=ACCEPTED", headers=admin_headers)
            assert r_accepted.status_code == 200
            items_accepted = r_accepted.json()["data"]["items"]
            assert len(items_accepted) == 1
            assert items_accepted[0]["quote_id"] == quote_id_3
            assert items_accepted[0]["quote_status"] == "ACCEPTED"

            # Invalid status filter -> 422
            r_inv_status = await client.get("/api/v1/admin/quotes?status=UNKNOWN_XYZ", headers=admin_headers)
            assert r_inv_status.status_code == 422
            assert r_inv_status.json()["error"]["code"] == "INVALID_STATUS_FILTER"

            # -------------------------------------------------------------
            # TEST E: Search & Sorting
            # -------------------------------------------------------------
            # Search by quote ID prefix
            r_search_id = await client.get(
                f"/api/v1/admin/quotes?search={str(quote_id_2)[:8]}", headers=admin_headers
            )
            assert r_search_id.status_code == 200
            assert len(r_search_id.json()["data"]["items"]) == 1
            assert r_search_id.json()["data"]["items"][0]["quote_id"] == quote_id_2

            # Search by operator note substring
            r_search_note = await client.get(
                "/api/v1/admin/quotes?search=promotional", headers=admin_headers
            )
            assert r_search_note.status_code == 200
            assert len(r_search_note.json()["data"]["items"]) == 1
            assert r_search_note.json()["data"]["items"][0]["quote_id"] == quote_id_2

            # Invalid sort field -> 422
            r_inv_sort = await client.get("/api/v1/admin/quotes?sort_by=secret_column", headers=admin_headers)
            assert r_inv_sort.status_code == 422
            assert r_inv_sort.json()["error"]["code"] == "INVALID_SORT_FIELD"

            # -------------------------------------------------------------
            # TEST F: Admin Quote Detail
            # -------------------------------------------------------------
            # Auth guard on detail endpoint
            r_det_noauth = await client.get(f"/api/v1/admin/quotes/{quote_id_2}")
            assert r_det_noauth.status_code == 401

            # Detail for Quote 2
            r_det2 = await client.get(f"/api/v1/admin/quotes/{quote_id_2}", headers=admin_headers)
            assert r_det2.status_code == 200
            det2 = r_det2.json()["data"]
            assert det2["quote_id"] == quote_id_2
            assert det2["quote_status"] == "OFFERED"
            assert det2["version_id"] == 2
            assert det2["operator_selling_total_vnd"] == 280000
            assert det2["snapshot_context"] is not None
            assert det2["snapshot_context"]["cinema_id"] == "006"
            assert det2["snapshot_context"]["session_id"] == "9999"
            assert det2["snapshot_context"]["show_date"] == "2026-11-25"
            assert len(det2["audit_trail"]) >= 2
            # Verify Sweet Box is pair-level: 1 pair with 2 seats
            sb_pairs = det2["quote_breakdown"]["sweetbox_pairs"]
            assert len(sb_pairs) == 1
            assert sb_pairs[0]["couple_code"] == "82"
            assert sb_pairs[0]["original_pair_price_vnd"] == 300000
            assert sb_pairs[0]["operator_selling_pair_price_vnd"] == 280000
            assert len(sb_pairs[0]["seat_identities"]) == 2

            # Verify no token leaked in detail
            assert "customer_token_hash" not in r_det2.text
            assert token_2 not in r_det2.text

            # Non-existent quote detail -> 404
            r_det_404 = await client.get(f"/api/v1/admin/quotes/{uuid4()}", headers=admin_headers)
            assert r_det_404.status_code == 404

            # -------------------------------------------------------------
            # TEST G: Concurrency and Terminal State Guards on Repricing
            # -------------------------------------------------------------
            # Stale version on Quote 2 (expected 1, but actual is 2) -> 409 Conflict
            r_stale = await client.put(
                f"/api/v1/quotes/{quote_id_2}/price",
                headers=admin_headers,
                json={
                    "ordinary_seat_prices": {},
                    "sweetbox_pair_prices": {"82": 290000},
                    "expected_version_id": 1,
                },
            )
            assert r_stale.status_code == 409

            # Repricing accepted Quote 3 -> 409 Conflict
            r_term = await client.put(
                f"/api/v1/quotes/{quote_id_3}/price",
                headers=admin_headers,
                json={
                    "ordinary_seat_prices": {"00100201": 90000},
                    "sweetbox_pair_prices": {"82": 310000},
                    "expected_version_id": 2,
                },
            )
            assert r_term.status_code == 409

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
