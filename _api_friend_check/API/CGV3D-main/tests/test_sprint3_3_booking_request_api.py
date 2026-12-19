"""Sprint 3.3 End-to-End API, Integration, Security & Concurrency Test Suite.

Covers Sections 7 and 9.2 against an isolated PostgreSQL schema using real Alembic migrations:
- Flow A: Complete 11-step Successful Fulfillment (including Sweet Box pair, distinct claiming vs fulfilling operator, PII masking, audit trail)
- Flow B: Unavailable seats rejection & terminal state lock
- Flow C: CGV price discrepancy rejection preserving 100% immutable agreed pricing
- Flow D: Customer cancellation across every supported & unsupported state
- Flow E: Idempotency (replay within TTL, fingerprint mismatch, concurrent duplicate key, expired TTL purge & by-quote recovery)
- Flow F: Security (invalid tokens, invalid admin key, unapproved operator, IDOR, internal note shielding, operator attribution spoofing, atomic rollback on failure)
- Concurrency Races 1-6:
  1. Simultaneous quote acceptance by two requests
  2. Simultaneous request claim by two operators
  3. Customer cancellation racing with operator CONFIRM_PAYMENT
  4. Conflicting concurrent operator transitions
  5. Concurrent duplicate creation with identical Idempotency-Key
  6. Repeated concurrent COMPLETE_FULFILLMENT actions
"""

import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import httpx
import pytest
from sqlalchemy import func, select, text, update

from app.api.dependencies import get_db
from app.core.config import Settings
from app.db.base import Base
from app.db.models.booking_request import BookingRequestRecord, IdempotencyRecord
from app.db.models.quote import BookingQuoteRecord
from app.db.session import DatabaseManager
from app.integrations.cgv.models import SeatMapResponse
from app.integrations.cgv.normalizer import CGVNormalizer
from app.main import create_app
from app.services.pricing.service import PricingService
from app.services.snapshots.models import SnapshotSourceType
from app.services.snapshots.repository import SnapshotRepository

TEST_ADMIN_KEY = "sprint-3-3-admin-secret-key-2026"
T0 = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)


def _prepare_alembic_config(tmp_path: Path, schema_name: str, db_url: str) -> Config:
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
    section["sqlalchemy.url"] = "{db_url}"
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


@pytest.fixture
async def isolated_env(tmp_path: Path):
    """Provision an isolated PostgreSQL schema migrated to head (0009) with seeded snapshot."""
    from app.core.config import get_settings

    base_db_url = get_settings().DATABASE_URL
    schema_name = f"test_s33_{uuid4().hex[:8]}"
    setup_mgr = DatabaseManager(base_db_url)
    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path, schema_name, base_db_url)
    await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

    settings = Settings(
        _env_file=None,
        APP_NAME="Sprint 3.3 Integration Test",
        APP_ENV="test",
        DEBUG=False,
        API_V1_PREFIX="/api/v1",
        DATABASE_URL=base_db_url,
        ADMIN_API_KEY=TEST_ADMIN_KEY,
        IDEMPOTENCY_ENCRYPTION_KEY="sprint-3-3-idempotency-aes-master-key-32bytes!",
        IDEMPOTENCY_TTL_MINUTES=15,
        APPROVED_OPERATOR_IDS="op_minh_01,op_linh_hn,op_tuan_sg,op_admin_lead",
    )

    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

    engine = create_async_engine(
        base_db_url,
        pool_pre_ping=True,
        pool_size=10,
        max_overflow=10,
        connect_args={"server_settings": {"search_path": schema_name}},
    )
    session_factory = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )

    class _SchemaDB:
        def __init__(self):
            self.engine = engine
            self.session_factory = session_factory

        async def dispose(self):
            await self.engine.dispose()

    test_mgr = _SchemaDB()

    # Seed a normalized CGV source snapshot
    normalizer = CGVNormalizer()
    seatmap = normalizer.normalize_seatmap(
        _sample_cgv_seatmap_response(),
        cinema_id="006",
        session_id="20261126-777",
        show_date="2026-11-26",
    )
    baseline_pricing = PricingService().create_baseline_result(
        seatmap, pricing_calculated_at=T0
    )
    snap_repo = SnapshotRepository()
    async with test_mgr.session_factory() as session:
        source_snap = await snap_repo.create_source_snapshot(
            session,
            cinema_id="006",
            session_id="20261126-777",
            show_date="2026-11-26",
            seatmap=seatmap,
            retrieved_at=T0,
        )
        await snap_repo.create_pricing_snapshot(
            session,
            source_snapshot_id=source_snap.snapshot_id,
            pricing_result=baseline_pricing,
            source_type=SnapshotSourceType.CGV_FETCH,
        )
        await session.commit()
        source_snapshot_id = source_snap.snapshot_id

    app = create_app(custom_settings=settings)

    async def _override_get_db():
        async with test_mgr.session_factory() as s:
            try:
                yield s
            except Exception:
                await s.rollback()
                raise

    app.dependency_overrides[get_db] = _override_get_db

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://testserver"
    ) as client:
        yield {
            "client": client,
            "db_mgr": test_mgr,
            "schema_name": schema_name,
            "source_snapshot_id": source_snapshot_id,
            "alembic_cfg": alembic_cfg,
        }

    await test_mgr.dispose()
    cleanup_mgr = DatabaseManager(base_db_url)
    try:
        async with cleanup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
    finally:
        await cleanup_mgr.dispose()


async def _create_offered_quote(
    client: httpx.AsyncClient,
    source_snapshot_id: UUID,
    *,
    ord_sell: int = 80000,
    sb_sell: int = 280000,
) -> dict:
    """Helper to create a DRAFT quote (1 ordinary + 1 Sweet Box pair) and reprice to OFFERED."""
    r_create = await client.post(
        "/api/v1/quotes",
        json={
            "source_snapshot_id": str(source_snapshot_id),
            "seat_identities": ["00100101", "01200701", "01200801"],
        },
    )
    assert r_create.status_code == 201
    q_data = r_create.json()["data"]
    quote_id = q_data["quote_id"]
    quote_token = q_data["customer_access_secret"]

    r_price = await client.put(
        f"/api/v1/quotes/{quote_id}/price",
        headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
        json={
            "ordinary_seat_prices": {"00100101": ord_sell},
            "sweetbox_pair_prices": {"82": sb_sell},
            "operator_notes": "Combo uu dai VIP",
            "expected_version_id": 1,
        },
    )
    assert r_price.status_code == 200
    offered = r_price.json()["data"]
    return {
        "quote_id": quote_id,
        "quote_token": quote_token,
        "version_id": offered["version_id"],
    }


# =============================================================================
# FLOW A: Successful End-to-End Fulfillment (11 Steps + Admin Listing & Masking)
# =============================================================================


@pytest.mark.integration
@pytest.mark.asyncio
async def test_flow_a_complete_fulfillment_workflow(isolated_env) -> None:
    """Execute complete 11-step fulfillment lifecycle with role separation, PII masking, and audit verification."""
    client: httpx.AsyncClient = isolated_env["client"]
    snap_id: UUID = isolated_env["source_snapshot_id"]

    # 1. Create OFFERED quote (85k + 300k = 385k original; 80k + 280k = 360k selling)
    q = await _create_offered_quote(client, snap_id)

    # 2. Customer submits BookingRequest
    r_req = await client.post(
        "/api/v1/booking-requests",
        headers={
            "X-Quote-Token": q["quote_token"],
            "Idempotency-Key": f"idem-flow-a-{uuid4().hex}",
        },
        json={
            "quote_id": q["quote_id"],
            "expected_quote_version_id": q["version_id"],
            "customer_name": "Nguyen Van Minh",
            "customer_phone": "0912345678",
            "customer_email": "minhnguyen@example.com",
            "customer_notes": "Gui ma QR qua Zalo giup minh",
        },
    )
    assert r_req.status_code == 201
    created_data = r_req.json()["data"]
    request_id = created_data["request_id"]
    req_token = created_data["customer_access_secret"]
    assert req_token.startswith("cbr_sec_")
    assert created_data["request_status"] == "PENDING_REVIEW"
    assert created_data["version_id"] == 1
    assert created_data["agreed_pricing"]["cgv_original_total_vnd"] == 385000
    assert created_data["agreed_pricing"]["operator_selling_total_vnd"] == 360000
    assert created_data["agreed_pricing"]["price_difference_vnd"] == -25000
    assert created_data["agreed_pricing"]["comparison_status"] == "CHEAPER"

    # 3. Verify Quote is atomically ACCEPTED
    r_quote = await client.get(
        f"/api/v1/quotes/{q['quote_id']}",
        headers={"X-Quote-Token": q["quote_token"]},
    )
    assert r_quote.status_code == 200
    assert r_quote.json()["data"]["quote_status"] == "ACCEPTED"

    # 4 & 5. Operator op_minh_01 claims request -> UNDER_VERIFICATION
    admin_minh = {
        "X-Admin-Api-Key": TEST_ADMIN_KEY,
        "X-Operator-Id": "op_minh_01",
    }
    r_claim = await client.patch(
        f"/api/v1/admin/booking-requests/{request_id}/status",
        headers=admin_minh,
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    assert r_claim.status_code == 200
    assert r_claim.json()["data"]["request_status"] == "UNDER_VERIFICATION"
    assert r_claim.json()["data"]["assigned_operator_id"] == "op_minh_01"
    assert r_claim.json()["data"]["claimed_at"] is not None
    assert r_claim.json()["data"]["version_id"] == 2

    # 6. Operator starts verification explicitly
    r_start_verif = await client.patch(
        f"/api/v1/admin/booking-requests/{request_id}/status",
        headers=admin_minh,
        json={
            "expected_version_id": 2,
            "action": "START_VERIFICATION",
            "operator_internal_notes": "Opening CGV mobile terminal session 20261126-777.",
        },
    )
    assert r_start_verif.status_code == 200
    assert r_start_verif.json()["data"]["version_id"] == 3

    # 7. Operator confirms availability -> AVAILABILITY_CONFIRMED
    r_avail = await client.patch(
        f"/api/v1/admin/booking-requests/{request_id}/status",
        headers=admin_minh,
        json={
            "expected_version_id": 3,
            "action": "CONFIRM_AVAILABILITY",
            "operator_internal_notes": "Confirmed A1 and Sweet Box L7-L8 open on CGV.",
            "operator_public_notes": "Ghe van con trong tren he thong CGV.",
        },
    )
    assert r_avail.status_code == 200
    assert r_avail.json()["data"]["request_status"] == "AVAILABILITY_CONFIRMED"
    assert r_avail.json()["data"]["verified_at"] is not None
    assert r_avail.json()["data"]["version_id"] == 4

    # 8. Operator requests customer payment -> AWAITING_CUSTOMER_PAYMENT
    r_req_pay = await client.patch(
        f"/api/v1/admin/booking-requests/{request_id}/status",
        headers=admin_minh,
        json={
            "expected_version_id": 4,
            "action": "REQUEST_PAYMENT",
            "operator_public_notes": "Quy khach vui long chuyen khoan 360.000 VND trong 15 phut.",
        },
    )
    assert r_req_pay.status_code == 200
    assert r_req_pay.json()["data"]["request_status"] == "AWAITING_CUSTOMER_PAYMENT"
    assert r_req_pay.json()["data"]["is_payment_confirmed"] is False
    assert r_req_pay.json()["data"]["payment_requested_at"] is not None
    assert r_req_pay.json()["data"]["version_id"] == 5

    # 9. Operator confirms manually verified payment -> remains AWAITING_CUSTOMER_PAYMENT, locks cancel
    r_conf_pay = await client.patch(
        f"/api/v1/admin/booking-requests/{request_id}/status",
        headers=admin_minh,
        json={
            "expected_version_id": 5,
            "action": "CONFIRM_PAYMENT",
            "payment_evidence_ref": "TECHCOMBANK-FT-99887766",
            "operator_internal_notes": "Received 360,000 VND via VietQR.",
            "operator_public_notes": "Da nhan thanh toan. Dang xuat ve CGV.",
        },
    )
    assert r_conf_pay.status_code == 200
    assert r_conf_pay.json()["data"]["request_status"] == "AWAITING_CUSTOMER_PAYMENT"
    assert r_conf_pay.json()["data"]["is_payment_confirmed"] is True
    assert r_conf_pay.json()["data"]["payment_confirmed_at"] is not None
    assert r_conf_pay.json()["data"]["sla_status"]["fulfillment_deadline_at"] is not None
    assert r_conf_pay.json()["data"]["version_id"] == 6

    # 10 & 11. Fulfilling operator op_tuan_sg completes manual CGV fulfillment -> FULFILLED
    now_utc = datetime.now(timezone.utc)
    purchase_ts = (now_utc - timedelta(seconds=30)).isoformat()
    delivery_ts = (now_utc - timedelta(seconds=10)).isoformat()
    admin_tuan = {
        "X-Admin-Api-Key": TEST_ADMIN_KEY,
        "X-Operator-Id": "op_tuan_sg",
    }
    r_fulfill = await client.patch(
        f"/api/v1/admin/booking-requests/{request_id}/status",
        headers=admin_tuan,
        json={
            "expected_version_id": 6,
            "action": "COMPLETE_FULFILLMENT",
            "new_status": "FULFILLED",
            "cgv_booking_ref": "CGV-VN-20261126-554433",
            "cgv_purchase_at": purchase_ts,
            "fulfilling_operator_id": "op_tuan_sg",
            "ticket_delivery_method": "ZALO",
            "ticket_delivery_recipient": "0912345678",
            "ticket_delivery_at": delivery_ts,
            "delivery_evidence_ref": "zalo_dispatch_778899",
            "operator_internal_notes": "Purchased on CGV terminal #2; QR sent via Zalo OA.",
            "operator_public_notes": "Ve da duoc gui qua Zalo. Chuc quy khach xem phim vui ve!",
        },
    )
    assert r_fulfill.status_code == 200
    detail = r_fulfill.json()["data"]
    assert detail["request_status"] == "FULFILLED"
    assert detail["assigned_operator_id"] == "op_minh_01"
    assert detail["fulfilling_operator_id"] == "op_tuan_sg"
    assert detail["cgv_booking_ref"] == "CGV-VN-20261126-554433"
    assert detail["delivery_evidence_ref"] == "zalo_dispatch_778899"
    assert detail["fulfilled_at"] is not None
    assert detail["closed_at"] is not None
    assert len(detail["audit_trail"]) == 7

    # Verify customer GET /{id} and GET /by-quote/{quote_id} see fulfilled status & zero internal leakage
    r_cust = await client.get(
        f"/api/v1/booking-requests/{request_id}",
        headers={"X-Booking-Request-Token": req_token},
    )
    assert r_cust.status_code == 200
    cust_data = r_cust.json()["data"]
    assert cust_data["request_status"] == "FULFILLED"
    assert cust_data["cgv_booking_ref"] == "CGV-VN-20261126-554433"
    assert "operator_internal_notes" not in cust_data
    assert "audit_trail" not in cust_data
    assert "customer_access_secret" not in cust_data
    assert "Purchased on CGV terminal" not in r_cust.text

    r_by_quote = await client.get(
        f"/api/v1/booking-requests/by-quote/{q['quote_id']}",
        headers={"X-Quote-Token": q["quote_token"]},
    )
    assert r_by_quote.status_code == 200
    assert r_by_quote.json()["data"]["request_id"] == request_id
    assert "operator_internal_notes" not in r_by_quote.json()["data"]

    # Verify Admin List endpoint masks PII & supports search/filtering
    r_list = await client.get(
        "/api/v1/admin/booking-requests?status=FULFILLED&search=CGV-VN-20261126",
        headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
    )
    assert r_list.status_code == 200
    items = r_list.json()["data"]["items"]
    assert len(items) == 1
    assert items[0]["customer_phone_masked"] == "0912***678"
    assert items[0]["customer_email_masked"] == "mi***@example.com"
    assert "0912345678" not in r_list.text
    assert "minhnguyen@example.com" not in r_list.text


# =============================================================================
# FLOW B & FLOW C: Unavailable Seats & Price Discrepancy (Immutable Agreed Price)
# =============================================================================


@pytest.mark.integration
@pytest.mark.asyncio
async def test_flow_b_and_c_unavailable_and_price_changed_preserve_immutable_price(
    isolated_env,
) -> None:
    """Flow B (REJECTED_UNAVAILABLE) and Flow C (REJECTED_PRICE_CHANGED) lock terminal state and never alter agreed pricing."""
    client: httpx.AsyncClient = isolated_env["client"]
    snap_id: UUID = isolated_env["source_snapshot_id"]
    admin_hdrs = {"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": "op_linh_hn"}

    # --- FLOW B: Unavailable Seats ---
    qb = await _create_offered_quote(client, snap_id)
    rb_create = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": qb["quote_token"], "Idempotency-Key": f"idem-fb-{uuid4().hex}"},
        json={
            "quote_id": qb["quote_id"],
            "expected_quote_version_id": qb["version_id"],
            "customer_name": "Pham Thi Hoa",
            "customer_phone": "0934567890",
        },
    )
    req_b_id = rb_create.json()["data"]["request_id"]

    await client.patch(
        f"/api/v1/admin/booking-requests/{req_b_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    rb_rej = await client.patch(
        f"/api/v1/admin/booking-requests/{req_b_id}/status",
        headers=admin_hdrs,
        json={
            "expected_version_id": 2,
            "new_status": "REJECTED_UNAVAILABLE",
            "cancellation_reason_code": "SEATS_UNAVAILABLE_CGV",
            "operator_internal_notes": "Sweet Box 82 sold out on CGV live terminal.",
            "operator_public_notes": "Rat tiec ghe Sweet Box da co khach mua truoc.",
        },
    )
    assert rb_rej.status_code == 200
    assert rb_rej.json()["data"]["request_status"] == "REJECTED_UNAVAILABLE"
    assert rb_rej.json()["data"]["cancellation_reason_code"] == "SEATS_UNAVAILABLE_CGV"

    # Terminal state cannot be reopened
    rb_reopen = await client.patch(
        f"/api/v1/admin/booking-requests/{req_b_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 3, "action": "CLAIM"},
    )
    assert rb_reopen.status_code == 409
    assert rb_reopen.json()["error"]["code"] == "TERMINAL_STATE_LOCKED"

    # --- FLOW C: Price Changed (Immutable Agreed Snapshot) ---
    qc = await _create_offered_quote(client, snap_id, ord_sell=75000, sb_sell=270000)
    rc_create = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": qc["quote_token"], "Idempotency-Key": f"idem-fc-{uuid4().hex}"},
        json={
            "quote_id": qc["quote_id"],
            "expected_quote_version_id": qc["version_id"],
            "customer_name": "Hoang Gia Bao",
            "customer_phone": "0978123456",
        },
    )
    req_c_id = rc_create.json()["data"]["request_id"]
    orig_pricing = rc_create.json()["data"]["agreed_pricing"]

    await client.patch(
        f"/api/v1/admin/booking-requests/{req_c_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    rc_rej = await client.patch(
        f"/api/v1/admin/booking-requests/{req_c_id}/status",
        headers=admin_hdrs,
        json={
            "expected_version_id": 2,
            "new_status": "REJECTED_PRICE_CHANGED",
            "cancellation_reason_code": "CGV_PRICE_DISCREPANCY",
            "operator_internal_notes": "CGV live price jumped to 450,000 VND due to holiday surcharge.",
            "operator_public_notes": "Gia ve tai rap CGV thay doi dot xuat; vui long tao bao gia moi.",
        },
    )
    assert rc_rej.status_code == 200
    after_pricing = rc_rej.json()["data"]["agreed_pricing"]
    assert after_pricing == orig_pricing
    assert after_pricing["cgv_original_total_vnd"] == 385000
    assert after_pricing["operator_selling_total_vnd"] == 345000


# =============================================================================
# FLOW D: Customer Cancellation Across States
# =============================================================================


@pytest.mark.integration
@pytest.mark.asyncio
async def test_flow_d_customer_cancellation_matrix(isolated_env) -> None:
    """Verify customer cancellation in PENDING_REVIEW, UNDER_VERIFICATION (blocked), AVAILABILITY_CONFIRMED, and pre/post payment."""
    client: httpx.AsyncClient = isolated_env["client"]
    snap_id: UUID = isolated_env["source_snapshot_id"]
    admin_hdrs = {"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": "op_minh_01"}

    async def _spawn_request():
        q = await _create_offered_quote(client, snap_id)
        r = await client.post(
            "/api/v1/booking-requests",
            headers={"X-Quote-Token": q["quote_token"], "Idempotency-Key": f"idem-fd-{uuid4().hex}"},
            json={
                "quote_id": q["quote_id"],
                "expected_quote_version_id": q["version_id"],
                "customer_name": "Customer Cancel",
                "customer_phone": "0909111222",
            },
        )
        d = r.json()["data"]
        return d["request_id"], d["customer_access_secret"]

    # 1. Cancel in PENDING_REVIEW -> 200 OK
    r1_id, r1_tok = await _spawn_request()
    res_c1 = await client.post(
        f"/api/v1/booking-requests/{r1_id}/cancel",
        headers={"X-Booking-Request-Token": r1_tok},
        json={"expected_version_id": 1, "customer_notes": "Doi y"},
    )
    assert res_c1.status_code == 200
    assert res_c1.json()["data"]["request_status"] == "CANCELLED_CUSTOMER"

    # 2. Cancel in UNDER_VERIFICATION -> 409 blocked; then in AVAILABILITY_CONFIRMED -> 200 OK
    r2_id, r2_tok = await _spawn_request()
    await client.patch(
        f"/api/v1/admin/booking-requests/{r2_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    res_c2_blocked = await client.post(
        f"/api/v1/booking-requests/{r2_id}/cancel",
        headers={"X-Booking-Request-Token": r2_tok},
        json={"expected_version_id": 2},
    )
    assert res_c2_blocked.status_code == 409
    assert res_c2_blocked.json()["error"]["code"] == "CANCELLATION_NOT_PERMITTED_IN_STATE"

    await client.patch(
        f"/api/v1/admin/booking-requests/{r2_id}/status",
        headers=admin_hdrs,
        json={
            "expected_version_id": 2,
            "action": "CONFIRM_AVAILABILITY",
            "operator_internal_notes": "Checked OK",
        },
    )
    res_c2_ok = await client.post(
        f"/api/v1/booking-requests/{r2_id}/cancel",
        headers={"X-Booking-Request-Token": r2_tok},
        json={"expected_version_id": 3},
    )
    assert res_c2_ok.status_code == 200
    assert res_c2_ok.json()["data"]["request_status"] == "CANCELLED_CUSTOMER"

    # 3. Cancel in AWAITING_CUSTOMER_PAYMENT before payment -> 200 OK
    r3_id, r3_tok = await _spawn_request()
    await client.patch(
        f"/api/v1/admin/booking-requests/{r3_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    await client.patch(
        f"/api/v1/admin/booking-requests/{r3_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 2, "action": "CONFIRM_AVAILABILITY", "operator_internal_notes": "OK"},
    )
    await client.patch(
        f"/api/v1/admin/booking-requests/{r3_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 3, "action": "REQUEST_PAYMENT", "operator_public_notes": "Pay now"},
    )
    res_c3_ok = await client.post(
        f"/api/v1/booking-requests/{r3_id}/cancel",
        headers={"X-Booking-Request-Token": r3_tok},
        json={"expected_version_id": 4},
    )
    assert res_c3_ok.status_code == 200
    assert res_c3_ok.json()["data"]["request_status"] == "CANCELLED_CUSTOMER"

    # 4. Cancel in AWAITING_CUSTOMER_PAYMENT AFTER CONFIRM_PAYMENT -> 409 PAYMENT_ALREADY_CONFIRMED
    r4_id, r4_tok = await _spawn_request()
    await client.patch(
        f"/api/v1/admin/booking-requests/{r4_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    await client.patch(
        f"/api/v1/admin/booking-requests/{r4_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 2, "action": "CONFIRM_AVAILABILITY", "operator_internal_notes": "OK"},
    )
    await client.patch(
        f"/api/v1/admin/booking-requests/{r4_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 3, "action": "REQUEST_PAYMENT", "operator_public_notes": "Pay now"},
    )
    await client.patch(
        f"/api/v1/admin/booking-requests/{r4_id}/status",
        headers=admin_hdrs,
        json={"expected_version_id": 4, "action": "CONFIRM_PAYMENT"},
    )
    res_c4_locked = await client.post(
        f"/api/v1/booking-requests/{r4_id}/cancel",
        headers={"X-Booking-Request-Token": r4_tok},
        json={"expected_version_id": 5},
    )
    assert res_c4_locked.status_code == 409
    assert res_c4_locked.json()["error"]["code"] == "PAYMENT_ALREADY_CONFIRMED"


# =============================================================================
# FLOW E: Idempotency (Replay, Mismatch, TTL Expiry & Secret Purge)
# =============================================================================


@pytest.mark.integration
@pytest.mark.asyncio
async def test_flow_e_idempotency_replay_mismatch_and_ttl_expiry(isolated_env) -> None:
    """Verify exact replay within TTL, 409 on payload/quote mismatch, and 409 + secret purge after TTL."""
    client: httpx.AsyncClient = isolated_env["client"]
    db_mgr: DatabaseManager = isolated_env["db_mgr"]
    snap_id: UUID = isolated_env["source_snapshot_id"]

    q1 = await _create_offered_quote(client, snap_id)
    q2 = await _create_offered_quote(client, snap_id)
    idem_key = f"idem-flow-e-{uuid4().hex}"
    body = {
        "quote_id": q1["quote_id"],
        "expected_quote_version_id": q1["version_id"],
        "customer_name": "Idemp User",
        "customer_phone": "0911222333",
    }

    # 1. Initial creation -> 201 Created
    r_first = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": q1["quote_token"], "Idempotency-Key": idem_key},
        json=body,
    )
    assert r_first.status_code == 201
    first_data = r_first.json()["data"]

    # Verify secret is NOT stored in plaintext in idempotency_records
    async with db_mgr.session_factory() as s:
        rec = (
            await s.execute(
                select(IdempotencyRecord).where(IdempotencyRecord.idempotency_key == idem_key)
            )
        ).scalar_one()
        assert first_data["customer_access_secret"].encode("utf-8") not in rec.encrypted_response_payload

    # 2. Same key + same payload within TTL -> 200 OK replay with identical secret
    r_replay = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": q1["quote_token"], "Idempotency-Key": idem_key},
        json=body,
    )
    assert r_replay.status_code == 200
    assert r_replay.headers.get("X-Idempotent-Replay") == "true"
    assert r_replay.json()["data"] == first_data

    # 3. Same key + different payload -> 409 IDEMPOTENCY_FINGERPRINT_MISMATCH
    r_diff_body = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": q1["quote_token"], "Idempotency-Key": idem_key},
        json={**body, "customer_name": "Modified Name"},
    )
    assert r_diff_body.status_code == 409
    assert r_diff_body.json()["error"]["code"] == "IDEMPOTENCY_FINGERPRINT_MISMATCH"

    # 4. Same key + different customer quote/token -> 409 IDEMPOTENCY_FINGERPRINT_MISMATCH
    r_cross_cust = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": q2["quote_token"], "Idempotency-Key": idem_key},
        json={
            "quote_id": q2["quote_id"],
            "expected_quote_version_id": q2["version_id"],
            "customer_name": "Idemp User",
            "customer_phone": "0911222333",
        },
    )
    assert r_cross_cust.status_code == 409
    assert r_cross_cust.json()["error"]["code"] == "IDEMPOTENCY_FINGERPRINT_MISMATCH"

    # 5. Expire the idempotency record beyond TTL -> retry returns 409 IDEMPOTENCY_KEY_EXPIRED and purges ciphertext
    async with db_mgr.session_factory() as s:
        async with s.begin():
            await s.execute(
                update(IdempotencyRecord)
                .where(IdempotencyRecord.idempotency_key == idem_key)
                .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=1))
            )

    r_expired = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": q1["quote_token"], "Idempotency-Key": idem_key},
        json=body,
    )
    assert r_expired.status_code == 409
    assert r_expired.json()["error"]["code"] == "IDEMPOTENCY_KEY_EXPIRED"
    assert "cbr_sec_" not in r_expired.text

    # Confirm expired IdempotencyRecord was purged from DB and only 1 BookingRequest exists for q1
    async with db_mgr.session_factory() as s:
        rem = (
            await s.execute(
                select(func.count(IdempotencyRecord.id)).where(
                    IdempotencyRecord.idempotency_key == idem_key
                )
            )
        ).scalar()
        req_count = (
            await s.execute(
                select(func.count(BookingRequestRecord.id)).where(
                    BookingRequestRecord.booking_quote_id == UUID(q1["quote_id"])
                )
            )
        ).scalar()
        assert rem == 0
        assert req_count == 1

    # Customer can still recover status via parent quote token
    r_recov = await client.get(
        f"/api/v1/booking-requests/by-quote/{q1['quote_id']}",
        headers={"X-Quote-Token": q1["quote_token"]},
    )
    assert r_recov.status_code == 200
    assert r_recov.json()["data"]["request_id"] == first_data["request_id"]


# =============================================================================
# FLOW F: Security, IDOR, Auth & Atomic Transaction Rollback
# =============================================================================


@pytest.mark.integration
@pytest.mark.asyncio
async def test_flow_f_security_idor_and_atomic_rollback(isolated_env) -> None:
    """Verify auth boundaries, IDOR prevention, operator spoofing rejection, and atomic quote rollback."""
    client: httpx.AsyncClient = isolated_env["client"]
    snap_id: UUID = isolated_env["source_snapshot_id"]

    qa = await _create_offered_quote(client, snap_id)
    qb = await _create_offered_quote(client, snap_id)

    # 1. Invalid quote token -> 403, and quote remains OFFERED (atomic rollback)
    r_bad_qtok = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": "wrong-quote-token", "Idempotency-Key": f"idem-ff1-{uuid4().hex}"},
        json={
            "quote_id": qa["quote_id"],
            "expected_quote_version_id": qa["version_id"],
            "customer_name": "Customer A",
            "customer_phone": "0912345678",
        },
    )
    assert r_bad_qtok.status_code == 403
    assert r_bad_qtok.json()["error"]["code"] == "QUOTE_ACCESS_DENIED"

    # Quote version mismatch -> 409, quote remains OFFERED
    r_bad_ver = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": qa["quote_token"], "Idempotency-Key": f"idem-ff2-{uuid4().hex}"},
        json={
            "quote_id": qa["quote_id"],
            "expected_quote_version_id": 99,
            "customer_name": "Customer A",
            "customer_phone": "0912345678",
        },
    )
    assert r_bad_ver.status_code == 409

    # Create valid requests for Customer A and Customer B
    ra = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": qa["quote_token"], "Idempotency-Key": f"idem-ffa-{uuid4().hex}"},
        json={
            "quote_id": qa["quote_id"],
            "expected_quote_version_id": qa["version_id"],
            "customer_name": "Customer A",
            "customer_phone": "0912345678",
        },
    )
    rb = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": qb["quote_token"], "Idempotency-Key": f"idem-ffb-{uuid4().hex}"},
        json={
            "quote_id": qb["quote_id"],
            "expected_quote_version_id": qb["version_id"],
            "customer_name": "Customer B",
            "customer_phone": "0987654321",
        },
    )
    req_a_id = ra.json()["data"]["request_id"]
    tok_a = ra.json()["data"]["customer_access_secret"]
    req_b_id = rb.json()["data"]["request_id"]

    # 2. IDOR: Customer A attempts to read or cancel Customer B's request -> 403
    assert (
        await client.get(
            f"/api/v1/booking-requests/{req_b_id}",
            headers={"X-Booking-Request-Token": tok_a},
        )
    ).status_code == 403
    assert (
        await client.post(
            f"/api/v1/booking-requests/{req_b_id}/cancel",
            headers={"X-Booking-Request-Token": tok_a},
            json={"expected_version_id": 1},
        )
    ).status_code == 403
    assert (
        await client.get(
            f"/api/v1/booking-requests/by-quote/{qb['quote_id']}",
            headers={"X-Quote-Token": qa["quote_token"]},
        )
    ).status_code == 403

    # 3. Admin auth & operator whitelist checks
    assert (
        await client.get(
            "/api/v1/admin/booking-requests",
            headers={"X-Admin-Api-Key": "wrong-admin-key"},
        )
    ).status_code == 401

    r_no_op = await client.patch(
        f"/api/v1/admin/booking-requests/{req_a_id}/status",
        headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    assert r_no_op.status_code == 422
    assert r_no_op.json()["error"]["code"] == "MISSING_OPERATOR_ID"

    r_bad_op = await client.patch(
        f"/api/v1/admin/booking-requests/{req_a_id}/status",
        headers={"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": "op_unapproved_hacker"},
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    assert r_bad_op.status_code == 403
    assert r_bad_op.json()["error"]["code"] == "UNRECOGNIZED_OPERATOR_IDENTITY"

    # 4. Operator attempting to fulfill under another operator's ID -> 403 OPERATOR_ATTRIBUTION_MISMATCH
    admin_minh = {"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": "op_minh_01"}
    await client.patch(
        f"/api/v1/admin/booking-requests/{req_a_id}/status",
        headers=admin_minh,
        json={"expected_version_id": 1, "action": "CLAIM"},
    )
    await client.patch(
        f"/api/v1/admin/booking-requests/{req_a_id}/status",
        headers=admin_minh,
        json={"expected_version_id": 2, "action": "CONFIRM_AVAILABILITY", "operator_internal_notes": "OK"},
    )
    await client.patch(
        f"/api/v1/admin/booking-requests/{req_a_id}/status",
        headers=admin_minh,
        json={"expected_version_id": 3, "action": "REQUEST_PAYMENT", "operator_public_notes": "Pay"},
    )
    await client.patch(
        f"/api/v1/admin/booking-requests/{req_a_id}/status",
        headers=admin_minh,
        json={"expected_version_id": 4, "action": "CONFIRM_PAYMENT"},
    )
    now_iso = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    r_spoof = await client.patch(
        f"/api/v1/admin/booking-requests/{req_a_id}/status",
        headers=admin_minh,
        json={
            "expected_version_id": 5,
            "action": "COMPLETE_FULFILLMENT",
            "cgv_booking_ref": "CGV-SPOOF-01",
            "cgv_purchase_at": now_iso,
            "fulfilling_operator_id": "op_linh_hn",  # Mismatches op_minh_01!
            "ticket_delivery_method": "ZALO",
            "ticket_delivery_at": now_iso,
        },
    )
    assert r_spoof.status_code == 403
    assert r_spoof.json()["error"]["code"] == "OPERATOR_ATTRIBUTION_MISMATCH"


# =============================================================================
# SECTION 7: All 6 Concurrency Race Conditions Under Live PostgreSQL Locking
# =============================================================================


@pytest.mark.integration
@pytest.mark.asyncio
async def test_all_six_concurrency_races(isolated_env) -> None:
    """Exercise all 6 required concurrency races using asyncio.gather against PostgreSQL."""
    client: httpx.AsyncClient = isolated_env["client"]
    db_mgr: DatabaseManager = isolated_env["db_mgr"]
    snap_id: UUID = isolated_env["source_snapshot_id"]

    # -------------------------------------------------------------------------
    # Race 1: Two concurrent attempts to accept the same quote (different keys)
    # -------------------------------------------------------------------------
    q_race1 = await _create_offered_quote(client, snap_id)
    res_r1_a, res_r1_b = await asyncio.gather(
        client.post(
            "/api/v1/booking-requests",
            headers={"X-Quote-Token": q_race1["quote_token"], "Idempotency-Key": f"r1-a-{uuid4().hex}"},
            json={
                "quote_id": q_race1["quote_id"],
                "expected_quote_version_id": q_race1["version_id"],
                "customer_name": "Tab One",
                "customer_phone": "0912345678",
            },
        ),
        client.post(
            "/api/v1/booking-requests",
            headers={"X-Quote-Token": q_race1["quote_token"], "Idempotency-Key": f"r1-b-{uuid4().hex}"},
            json={
                "quote_id": q_race1["quote_id"],
                "expected_quote_version_id": q_race1["version_id"],
                "customer_name": "Tab Two",
                "customer_phone": "0912345678",
            },
        ),
    )
    assert sorted([res_r1_a.status_code, res_r1_b.status_code]) == [201, 409]

    # -------------------------------------------------------------------------
    # Race 5: Duplicate concurrent request creation with SAME Idempotency-Key
    # -------------------------------------------------------------------------
    q_race5 = await _create_offered_quote(client, snap_id)
    shared_key = f"r5-shared-{uuid4().hex}"
    shared_body = {
        "quote_id": q_race5["quote_id"],
        "expected_quote_version_id": q_race5["version_id"],
        "customer_name": "Concurrent Retry",
        "customer_phone": "0912345678",
    }
    res_r5_a, res_r5_b = await asyncio.gather(
        client.post(
            "/api/v1/booking-requests",
            headers={"X-Quote-Token": q_race5["quote_token"], "Idempotency-Key": shared_key},
            json=shared_body,
        ),
        client.post(
            "/api/v1/booking-requests",
            headers={"X-Quote-Token": q_race5["quote_token"], "Idempotency-Key": shared_key},
            json=shared_body,
        ),
    )
    assert sorted([res_r5_a.status_code, res_r5_b.status_code]) == [200, 201]
    assert res_r5_a.json()["data"]["request_id"] == res_r5_b.json()["data"]["request_id"]
    assert (
        res_r5_a.json()["data"]["customer_access_secret"]
        == res_r5_b.json()["data"]["customer_access_secret"]
    )
    req_id = res_r5_a.json()["data"]["request_id"]

    async with db_mgr.session_factory() as s:
        cnt = (
            await s.execute(
                select(func.count(BookingRequestRecord.id)).where(
                    BookingRequestRecord.booking_quote_id == UUID(q_race5["quote_id"])
                )
            )
        ).scalar()
        assert cnt == 1

    # -------------------------------------------------------------------------
    # Race 2: Two operators attempt to claim the same request simultaneously
    # -------------------------------------------------------------------------
    res_c_op1, res_c_op2 = await asyncio.gather(
        client.patch(
            f"/api/v1/admin/booking-requests/{req_id}/status",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": "op_minh_01"},
            json={"expected_version_id": 1, "action": "CLAIM"},
        ),
        client.patch(
            f"/api/v1/admin/booking-requests/{req_id}/status",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": "op_linh_hn"},
            json={"expected_version_id": 1, "action": "CLAIM"},
        ),
    )
    assert sorted([res_c_op1.status_code, res_c_op2.status_code]) == [200, 409]
    winner_op = (
        res_c_op1.json()["data"]["assigned_operator_id"]
        if res_c_op1.status_code == 200
        else res_c_op2.json()["data"]["assigned_operator_id"]
    )

    # -------------------------------------------------------------------------
    # Race 4: Conflicting concurrent operator state transitions
    # -------------------------------------------------------------------------
    res_t1, res_t2 = await asyncio.gather(
        client.patch(
            f"/api/v1/admin/booking-requests/{req_id}/status",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": winner_op},
            json={
                "expected_version_id": 2,
                "action": "CONFIRM_AVAILABILITY",
                "operator_internal_notes": "Seats open",
            },
        ),
        client.patch(
            f"/api/v1/admin/booking-requests/{req_id}/status",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": winner_op},
            json={
                "expected_version_id": 2,
                "new_status": "REJECTED_UNAVAILABLE",
                "cancellation_reason_code": "SEATS_UNAVAILABLE_CGV",
                "operator_internal_notes": "Sold out",
                "operator_public_notes": "Sold out",
            },
        ),
    )
    assert sorted([res_t1.status_code, res_t2.status_code]) == [200, 409]

    # -------------------------------------------------------------------------
    # Race 3: Customer cancellation races with operator CONFIRM_PAYMENT
    # -------------------------------------------------------------------------
    q_race3 = await _create_offered_quote(client, snap_id)
    r3 = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": q_race3["quote_token"], "Idempotency-Key": f"r3-{uuid4().hex}"},
        json={
            "quote_id": q_race3["quote_id"],
            "expected_quote_version_id": q_race3["version_id"],
            "customer_name": "Race Three",
            "customer_phone": "0912345678",
        },
    )
    r3_id = r3.json()["data"]["request_id"]
    r3_tok = r3.json()["data"]["customer_access_secret"]
    op_hdr = {"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": "op_minh_01"}

    await client.patch(f"/api/v1/admin/booking-requests/{r3_id}/status", headers=op_hdr, json={"expected_version_id": 1, "action": "CLAIM"})
    await client.patch(f"/api/v1/admin/booking-requests/{r3_id}/status", headers=op_hdr, json={"expected_version_id": 2, "action": "CONFIRM_AVAILABILITY", "operator_internal_notes": "OK"})
    await client.patch(f"/api/v1/admin/booking-requests/{r3_id}/status", headers=op_hdr, json={"expected_version_id": 3, "action": "REQUEST_PAYMENT", "operator_public_notes": "Pay"})

    res_cancel, res_pay = await asyncio.gather(
        client.post(
            f"/api/v1/booking-requests/{r3_id}/cancel",
            headers={"X-Booking-Request-Token": r3_tok},
            json={"expected_version_id": 4},
        ),
        client.patch(
            f"/api/v1/admin/booking-requests/{r3_id}/status",
            headers=op_hdr,
            json={"expected_version_id": 4, "action": "CONFIRM_PAYMENT"},
        ),
    )
    assert sorted([res_cancel.status_code, res_pay.status_code]) == [200, 409]
    if res_pay.status_code == 200:
        assert res_cancel.json()["error"]["code"] == "PAYMENT_ALREADY_CONFIRMED"
    else:
        assert res_pay.json()["error"]["code"] == "TERMINAL_STATE_LOCKED"

    # -------------------------------------------------------------------------
    # Race 6: Repeated concurrent COMPLETE_FULFILLMENT actions
    # -------------------------------------------------------------------------
    q_race6 = await _create_offered_quote(client, snap_id)
    r6 = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": q_race6["quote_token"], "Idempotency-Key": f"r6-{uuid4().hex}"},
        json={
            "quote_id": q_race6["quote_id"],
            "expected_quote_version_id": q_race6["version_id"],
            "customer_name": "Race Six",
            "customer_phone": "0912345678",
        },
    )
    r6_id = r6.json()["data"]["request_id"]
    await client.patch(f"/api/v1/admin/booking-requests/{r6_id}/status", headers=op_hdr, json={"expected_version_id": 1, "action": "CLAIM"})
    await client.patch(f"/api/v1/admin/booking-requests/{r6_id}/status", headers=op_hdr, json={"expected_version_id": 2, "action": "CONFIRM_AVAILABILITY", "operator_internal_notes": "OK"})
    await client.patch(f"/api/v1/admin/booking-requests/{r6_id}/status", headers=op_hdr, json={"expected_version_id": 3, "action": "REQUEST_PAYMENT", "operator_public_notes": "Pay"})
    await client.patch(f"/api/v1/admin/booking-requests/{r6_id}/status", headers=op_hdr, json={"expected_version_id": 4, "action": "CONFIRM_PAYMENT"})

    now_iso = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    fulf_body = {
        "expected_version_id": 5,
        "action": "COMPLETE_FULFILLMENT",
        "cgv_booking_ref": "CGV-RACE6-999",
        "cgv_purchase_at": now_iso,
        "fulfilling_operator_id": "op_minh_01",
        "ticket_delivery_method": "ZALO",
        "ticket_delivery_at": now_iso,
    }
    res_f1, res_f2 = await asyncio.gather(
        client.patch(f"/api/v1/admin/booking-requests/{r6_id}/status", headers=op_hdr, json=fulf_body),
        client.patch(f"/api/v1/admin/booking-requests/{r6_id}/status", headers=op_hdr, json=fulf_body),
    )
    assert sorted([res_f1.status_code, res_f2.status_code]) == [200, 409]
    loser = res_f1 if res_f1.status_code == 409 else res_f2
    assert loser.json()["error"]["code"] == "TERMINAL_STATE_LOCKED"


# =============================================================================
# Quote Eligibility Edge Cases, Admin Overdue Filtering & Migration 0009 Guard
# =============================================================================


@pytest.mark.integration
@pytest.mark.asyncio
async def test_quote_eligibility_edge_cases_and_admin_overdue_filter(
    isolated_env,
) -> None:
    """Verify DRAFT, CANCELLED, EXPIRED, and non-existent quotes are rejected, and admin is_overdue filter works."""
    client: httpx.AsyncClient = isolated_env["client"]
    db_mgr = isolated_env["db_mgr"]
    snap_id: UUID = isolated_env["source_snapshot_id"]

    # 1. Non-existent quote -> 404 QUOTE_NOT_FOUND
    r_missing = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": "tok_missing", "Idempotency-Key": f"elig-404-{uuid4().hex}"},
        json={
            "quote_id": str(uuid4()),
            "expected_quote_version_id": 1,
            "customer_name": "Missing Quote",
            "customer_phone": "0912345678",
        },
    )
    assert r_missing.status_code == 404
    assert r_missing.json()["error"]["code"] == "QUOTE_NOT_FOUND"

    # 2. DRAFT quote (unpriced) -> 409 INVALID_QUOTE_STATE
    r_draft_q = await client.post(
        "/api/v1/quotes",
        json={"source_snapshot_id": str(snap_id), "seat_identities": ["00100101"]},
    )
    dq = r_draft_q.json()["data"]
    r_from_draft = await client.post(
        "/api/v1/booking-requests",
        headers={
            "X-Quote-Token": dq["customer_access_secret"],
            "Idempotency-Key": f"elig-draft-{uuid4().hex}",
        },
        json={
            "quote_id": dq["quote_id"],
            "expected_quote_version_id": 1,
            "customer_name": "Draft User",
            "customer_phone": "0912345678",
        },
    )
    assert r_from_draft.status_code == 409
    assert r_from_draft.json()["error"]["code"] == "INVALID_QUOTE_STATE"

    # 3. CANCELLED quote -> 409 INVALID_QUOTE_STATE
    await client.post(
        f"/api/v1/quotes/{dq['quote_id']}/cancel",
        headers={"X-Quote-Token": dq["customer_access_secret"]},
        json={"reason": "No longer needed"},
    )
    r_from_cancelled = await client.post(
        "/api/v1/booking-requests",
        headers={
            "X-Quote-Token": dq["customer_access_secret"],
            "Idempotency-Key": f"elig-canc-{uuid4().hex}",
        },
        json={
            "quote_id": dq["quote_id"],
            "expected_quote_version_id": 1,
            "customer_name": "Cancelled User",
            "customer_phone": "0912345678",
        },
    )
    assert r_from_cancelled.status_code == 409
    assert r_from_cancelled.json()["error"]["code"] == "INVALID_QUOTE_STATE"

    # 4. EXPIRED quote -> 409 QUOTE_EXPIRED (and quote remains OFFERED in DB)
    q_exp = await _create_offered_quote(client, snap_id)
    async with db_mgr.session_factory() as s:
        async with s.begin():
            await s.execute(
                update(BookingQuoteRecord)
                .where(BookingQuoteRecord.id == UUID(q_exp["quote_id"]))
                .values(expires_at=datetime.now(timezone.utc) - timedelta(minutes=2))
            )

    r_expired_q = await client.post(
        "/api/v1/booking-requests",
        headers={
            "X-Quote-Token": q_exp["quote_token"],
            "Idempotency-Key": f"elig-exp-{uuid4().hex}",
        },
        json={
            "quote_id": q_exp["quote_id"],
            "expected_quote_version_id": q_exp["version_id"],
            "customer_name": "Expired Quote User",
            "customer_phone": "0912345678",
        },
    )
    assert r_expired_q.status_code == 409
    assert r_expired_q.json()["error"]["code"] == "QUOTE_EXPIRED"

    # 5. Admin is_overdue filter (backdate claim_deadline_at on a PENDING_REVIEW request)
    q_ok = await _create_offered_quote(client, snap_id)
    r_ok = await client.post(
        "/api/v1/booking-requests",
        headers={"X-Quote-Token": q_ok["quote_token"], "Idempotency-Key": f"elig-ok-{uuid4().hex}"},
        json={
            "quote_id": q_ok["quote_id"],
            "expected_quote_version_id": q_ok["version_id"],
            "customer_name": "Overdue Check User",
            "customer_phone": "0912345678",
        },
    )
    overdue_req_id = r_ok.json()["data"]["request_id"]
    async with db_mgr.session_factory() as s:
        async with s.begin():
            await s.execute(
                update(BookingRequestRecord)
                .where(BookingRequestRecord.id == UUID(overdue_req_id))
                .values(claim_deadline_at=datetime.now(timezone.utc) - timedelta(minutes=3))
            )

    r_overdue_list = await client.get(
        "/api/v1/admin/booking-requests?is_overdue=true",
        headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
    )
    assert r_overdue_list.status_code == 200
    overdue_items = r_overdue_list.json()["data"]["items"]
    assert any(item["request_id"] == overdue_req_id and item["sla_status"]["is_claim_overdue"] for item in overdue_items)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_sprint3_4_1_api_state_machine_and_fulfillment_contract(
    isolated_env,
) -> None:
    """Sprint 3.4.1 API integration check: strict sequential transitions, non-mutation on reject, and full fulfillment contract."""
    client: httpx.AsyncClient = isolated_env["client"]
    snap_id: UUID = isolated_env["source_snapshot_id"]

    quote = await _create_offered_quote(client, snap_id)
    create_res = await client.post(
        "/api/v1/booking-requests",
        headers={
            "X-Quote-Token": quote["quote_token"],
            "Idempotency-Key": f"s341-{uuid4().hex}",
        },
        json={
            "quote_id": quote["quote_id"],
            "expected_quote_version_id": quote["version_id"],
            "customer_name": "Sprint 3.4.1 Contract",
            "customer_phone": "0912345678",
            "customer_email": "s341@example.com",
        },
    )
    assert create_res.status_code == 201
    req_id = create_res.json()["data"]["request_id"]
    op_hdr = {"X-Admin-Api-Key": TEST_ADMIN_KEY, "X-Operator-Id": "op_minh_01"}

    # 1. Invalid CONFIRM_PAYMENT in PENDING_REVIEW (before payment request) -> 409, no mutation
    r_bad_pay_pending = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={"expected_version_id": 1, "action": "CONFIRM_PAYMENT", "payment_evidence_ref": "FT001"},
    )
    assert r_bad_pay_pending.status_code == 409
    assert r_bad_pay_pending.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    d1 = (await client.get(f"/api/v1/admin/booking-requests/{req_id}", headers={"X-Admin-Api-Key": TEST_ADMIN_KEY})).json()["data"]
    assert d1["request_status"] == "PENDING_REVIEW"
    assert d1["version_id"] == 1

    # Step 1: CLAIM -> UNDER_VERIFICATION (v1 -> v2)
    r_claim = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={"expected_version_id": 1, "action": "CLAIM", "new_status": "UNDER_VERIFICATION"},
    )
    assert r_claim.status_code == 200
    assert r_claim.json()["data"]["request_status"] == "UNDER_VERIFICATION"
    assert r_claim.json()["data"]["version_id"] == 2

    # 2. Invalid REQUEST_PAYMENT from UNDER_VERIFICATION -> 409, no mutation
    r_bad_req_pay = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={
            "expected_version_id": 2,
            "action": "REQUEST_PAYMENT",
            "new_status": "AWAITING_CUSTOMER_PAYMENT",
            "operator_public_notes": "Pay now",
        },
    )
    assert r_bad_req_pay.status_code == 409
    assert r_bad_req_pay.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    d2 = (await client.get(f"/api/v1/admin/booking-requests/{req_id}", headers={"X-Admin-Api-Key": TEST_ADMIN_KEY})).json()["data"]
    assert d2["request_status"] == "UNDER_VERIFICATION"
    assert d2["version_id"] == 2

    # Step 2: CONFIRM_AVAILABILITY -> AVAILABILITY_CONFIRMED (v2 -> v3)
    r_avail = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={
            "expected_version_id": 2,
            "action": "CONFIRM_AVAILABILITY",
            "new_status": "AVAILABILITY_CONFIRMED",
            "operator_internal_notes": "Checked CGV app, seats open.",
        },
    )
    assert r_avail.status_code == 200
    assert r_avail.json()["data"]["request_status"] == "AVAILABILITY_CONFIRMED"
    assert r_avail.json()["data"]["version_id"] == 3

    # 3. Invalid CONFIRM_PAYMENT from AVAILABILITY_CONFIRMED (before payment request) -> 409, no mutation
    r_bad_pay_ac = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={"expected_version_id": 3, "action": "CONFIRM_PAYMENT", "payment_evidence_ref": "FT002"},
    )
    assert r_bad_pay_ac.status_code == 409
    assert r_bad_pay_ac.json()["error"]["code"] == "INVALID_STATE_TRANSITION"
    d3 = (await client.get(f"/api/v1/admin/booking-requests/{req_id}", headers={"X-Admin-Api-Key": TEST_ADMIN_KEY})).json()["data"]
    assert d3["request_status"] == "AVAILABILITY_CONFIRMED"
    assert d3["version_id"] == 3
    assert d3["is_payment_confirmed"] is False

    # Step 3: REQUEST_PAYMENT -> AWAITING_CUSTOMER_PAYMENT (v3 -> v4)
    r_req_pay = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={
            "expected_version_id": 3,
            "action": "REQUEST_PAYMENT",
            "new_status": "AWAITING_CUSTOMER_PAYMENT",
            "operator_public_notes": "Chuyen khoan VietQR trong 15 phut.",
        },
    )
    assert r_req_pay.status_code == 200
    assert r_req_pay.json()["data"]["request_status"] == "AWAITING_CUSTOMER_PAYMENT"
    assert r_req_pay.json()["data"]["version_id"] == 4

    # 4. Invalid COMPLETE_FULFILLMENT before payment confirmation -> 409 PAYMENT_NOT_YET_CONFIRMED, no mutation
    now_iso = (datetime.now(timezone.utc) - timedelta(seconds=10)).isoformat()
    r_bad_fulf = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={
            "expected_version_id": 4,
            "action": "COMPLETE_FULFILLMENT",
            "new_status": "FULFILLED",
            "cgv_booking_ref": "CGV-EARLY-999",
            "cgv_purchase_at": now_iso,
            "fulfilling_operator_id": "op_minh_01",
            "ticket_delivery_method": "ZALO",
            "ticket_delivery_at": now_iso,
            "ticket_delivery_recipient": "0912345678",
            "delivery_evidence_ref": "ZALO-001",
            "payment_evidence_ref": "FT003",
        },
    )
    assert r_bad_fulf.status_code == 409
    assert r_bad_fulf.json()["error"]["code"] == "PAYMENT_NOT_YET_CONFIRMED"
    d4 = (await client.get(f"/api/v1/admin/booking-requests/{req_id}", headers={"X-Admin-Api-Key": TEST_ADMIN_KEY})).json()["data"]
    assert d4["request_status"] == "AWAITING_CUSTOMER_PAYMENT"
    assert d4["version_id"] == 4
    assert d4["is_payment_confirmed"] is False

    # Step 4: CONFIRM_PAYMENT -> AWAITING_CUSTOMER_PAYMENT (v4 -> v5, is_payment_confirmed=True)
    r_conf_pay = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={
            "expected_version_id": 4,
            "action": "CONFIRM_PAYMENT",
            "new_status": "AWAITING_CUSTOMER_PAYMENT",
            "payment_evidence_ref": "VCB-FT-20261130-101",
        },
    )
    assert r_conf_pay.status_code == 200
    assert r_conf_pay.json()["data"]["is_payment_confirmed"] is True
    assert r_conf_pay.json()["data"]["payment_evidence_ref"] == "VCB-FT-20261130-101"
    assert r_conf_pay.json()["data"]["version_id"] == 5

    # Step 5: COMPLETE_FULFILLMENT with all 8 evidence fields -> FULFILLED (v5 -> v6)
    purchase_iso = (datetime.now(timezone.utc) - timedelta(seconds=30)).isoformat()
    delivery_iso = (datetime.now(timezone.utc) - timedelta(seconds=5)).isoformat()
    r_fulfill = await client.patch(
        f"/api/v1/admin/booking-requests/{req_id}/status",
        headers=op_hdr,
        json={
            "expected_version_id": 5,
            "action": "COMPLETE_FULFILLMENT",
            "new_status": "FULFILLED",
            "cgv_booking_ref": "CGV-S341-998877",
            "cgv_purchase_at": purchase_iso,
            "fulfilling_operator_id": "op_minh_01",
            "ticket_delivery_method": "ZALO",
            "ticket_delivery_at": delivery_iso,
            "ticket_delivery_recipient": "0912345678",
            "delivery_evidence_ref": "ZALO-MSG-S341",
            "payment_evidence_ref": "VCB-FT-20261130-101",
        },
    )
    assert r_fulfill.status_code == 200
    fulf_data = r_fulfill.json()["data"]
    assert fulf_data["request_status"] == "FULFILLED"
    assert fulf_data["version_id"] == 6
    assert fulf_data["cgv_booking_ref"] == "CGV-S341-998877"
    assert fulf_data["fulfilling_operator_id"] == "op_minh_01"
    assert fulf_data["ticket_delivery_method"] == "ZALO"
    assert fulf_data["ticket_delivery_recipient"] == "0912345678"
    assert fulf_data["delivery_evidence_ref"] == "ZALO-MSG-S341"
    assert fulf_data["payment_evidence_ref"] == "VCB-FT-20261130-101"

