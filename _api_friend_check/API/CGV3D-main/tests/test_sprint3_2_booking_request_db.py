"""Sprint 3.2 Comprehensive Test Suite: Booking Request Database & Domain Implementation.

Covers:
1. Cryptographic and idempotency utilities:
   - HKDF key derivation
   - AES-256-GCM authenticated encryption, decryption, and tampering detection
   - Canonical JSON serialization
   - Composite request fingerprint computation & isolation
   - Secure token generation and constant-time verification
2. Database schema, constraints, and relationships:
   - Foreign key to booking quote and source snapshot
   - 1-to-1 unique constraint on booking_quote_id
   - Check constraints: valid status, nonnegative totals, delivery methods, fulfillment evidence,
     claimed operator attribution, payment confirmation prerequisite, terminal closed_at guard
3. PostgreSQL triggers:
   - fn_validate_booking_request_agreed_breakdown: mathematical consistency and Sweet Box integrity
   - fn_validate_booking_request_terminal_guard: strict immutability of terminal states
4. Idempotency records persistence, FK constraints, and payload encryption/decryption roundtrip.
5. Migration 0008 upgrade/downgrade guard behavior.
"""

from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from cryptography.exceptions import InvalidTag
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.config import get_settings
from app.core.crypto import (
    canonical_json_dumps,
    compute_request_fingerprint,
    decrypt_payload_aes_gcm,
    derive_encryption_key,
    encrypt_payload_aes_gcm,
    generate_secure_token,
    hash_token,
    verify_token_hash,
)
from app.db.base import Base
from app.db.models.booking_request import BookingRequestRecord, IdempotencyRecord
from app.db.models.quote import BookingQuoteRecord
from app.db.models.snapshot import CGVSourceSnapshotRecord
from app.db.session import DatabaseManager
from app.schemas.booking_request import (
    TERMINAL_BOOKING_REQUEST_STATES,
    BookingRequestStatus,
    TicketDeliveryMethod,
)

T0 = datetime(2026, 11, 26, 10, 0, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 11, 26, 10, 5, 0, tzinfo=timezone.utc)


# =============================================================================
# 1. Unit Tests: Cryptography & Idempotency Utilities
# =============================================================================


def test_hkdf_key_derivation() -> None:
    """HKDF derives deterministic 32-byte keys from secret and salt."""
    key1 = derive_encryption_key("secret-key-1", salt=b"salt-a")
    key2 = derive_encryption_key("secret-key-1", salt=b"salt-a")
    key3 = derive_encryption_key("secret-key-1", salt=b"salt-b")
    key4 = derive_encryption_key("secret-key-2", salt=b"salt-a")

    assert len(key1) == 32
    assert key1 == key2
    assert key1 != key3
    assert key1 != key4


def test_aes_gcm_encrypt_decrypt_roundtrip() -> None:
    """AES-256-GCM successfully encrypts and decrypts arbitrary payload."""
    key = derive_encryption_key("test-secret-2026")
    plaintext = b"Sensitive customer booking data: John Doe, 0901234567"

    nonce, ciphertext, auth_tag = encrypt_payload_aes_gcm(plaintext, key)

    assert len(nonce) == 12
    assert len(ciphertext) == len(plaintext)
    assert len(auth_tag) == 16
    assert ciphertext != plaintext

    decrypted = decrypt_payload_aes_gcm(ciphertext, nonce, auth_tag, key)
    assert decrypted == plaintext


def test_aes_gcm_tampered_ciphertext_fails() -> None:
    """AES-256-GCM rejects tampered ciphertext with InvalidTag."""
    key = derive_encryption_key("test-secret-2026")
    plaintext = b"Unmodified booking payload"
    nonce, ciphertext, auth_tag = encrypt_payload_aes_gcm(plaintext, key)

    # Tamper one bit in ciphertext
    tampered_ct = bytearray(ciphertext)
    tampered_ct[0] ^= 0x01

    with pytest.raises(InvalidTag):
        decrypt_payload_aes_gcm(bytes(tampered_ct), nonce, auth_tag, key)


def test_aes_gcm_tampered_auth_tag_fails() -> None:
    """AES-256-GCM rejects tampered authentication tag."""
    key = derive_encryption_key("test-secret-2026")
    plaintext = b"Unmodified booking payload"
    nonce, ciphertext, auth_tag = encrypt_payload_aes_gcm(plaintext, key)

    tampered_tag = bytearray(auth_tag)
    tampered_tag[0] ^= 0xFF

    with pytest.raises(InvalidTag):
        decrypt_payload_aes_gcm(ciphertext, nonce, bytes(tampered_tag), key)


def test_aes_gcm_wrong_key_fails() -> None:
    """AES-256-GCM rejects decryption under a different key."""
    key1 = derive_encryption_key("key-one")
    key2 = derive_encryption_key("key-two")
    plaintext = b"Confidential quote payload"
    nonce, ciphertext, auth_tag = encrypt_payload_aes_gcm(plaintext, key1)

    with pytest.raises(InvalidTag):
        decrypt_payload_aes_gcm(ciphertext, nonce, auth_tag, key2)


def test_aes_gcm_invalid_key_or_nonce_length() -> None:
    """AES-256-GCM enforces key length 32 and nonce length 12."""
    with pytest.raises(ValueError, match="32 bytes"):
        encrypt_payload_aes_gcm(b"data", b"too-short")

    key = derive_encryption_key("valid-key")
    with pytest.raises(ValueError, match="12 bytes"):
        decrypt_payload_aes_gcm(b"ct", b"short_nonce", b"tag" * 5 + b"0", key)


def test_canonical_json_dumps() -> None:
    """Canonical JSON serialization produces identical bytes regardless of key insertion order."""
    dict_a = {"customer": "Minh", "phone": "0912345678", "seats": [1, 2]}
    dict_b = {"seats": [1, 2], "customer": "Minh", "phone": "0912345678"}

    bytes_a = canonical_json_dumps(dict_a)
    bytes_b = canonical_json_dumps(dict_b)

    assert bytes_a == bytes_b
    assert b" " not in bytes_a  # No extraneous spaces
    assert bytes_a == b'{"customer":"Minh","phone":"0912345678","seats":[1,2]}'


def test_compute_request_fingerprint_isolation() -> None:
    """Fingerprint changes when method, endpoint, quote_id, token, or payload change."""
    method = "POST"
    endpoint = "/api/v1/booking-requests"
    quote_id = uuid4()
    token_hash = hash_token("cst_tok_valid123")
    payload = b'{"customer_name":"Test Customer"}'

    fp_base = compute_request_fingerprint(method, endpoint, quote_id, token_hash, payload)
    assert len(fp_base) == 64

    # Identical inputs yield identical fingerprint
    fp_same = compute_request_fingerprint(method, endpoint, quote_id, token_hash, payload)
    assert fp_base == fp_same

    # Changing endpoint
    fp_diff_ep = compute_request_fingerprint(method, "/api/v1/other", quote_id, token_hash, payload)
    assert fp_base != fp_diff_ep

    # Changing quote_id
    fp_diff_quote = compute_request_fingerprint(method, endpoint, uuid4(), token_hash, payload)
    assert fp_base != fp_diff_quote

    # Changing token hash (IDOR replay defense)
    other_token_hash = hash_token("cst_tok_attacker999")
    fp_diff_tok = compute_request_fingerprint(method, endpoint, quote_id, other_token_hash, payload)
    assert fp_base != fp_diff_tok

    # Changing payload
    fp_diff_body = compute_request_fingerprint(
        method, endpoint, quote_id, token_hash, b'{"customer_name":"Other Customer"}'
    )
    assert fp_base != fp_diff_body


def test_secure_token_generation_and_verification() -> None:
    """Secure tokens have prefix, high entropy, and constant-time verification."""
    token = generate_secure_token("cst_req_")
    assert token.startswith("cst_req_")
    assert len(token) > 40

    thash = hash_token(token)
    assert len(thash) == 64
    assert verify_token_hash(token, thash) is True
    assert verify_token_hash("wrong_token", thash) is False


# =============================================================================
# 2. Database Integration Fixtures & Setup
# =============================================================================


@pytest.fixture
def db_manager() -> DatabaseManager:
    settings = get_settings()
    return DatabaseManager(settings.DATABASE_URL)


@pytest.fixture
def sample_agreed_breakdown() -> dict:
    """Valid agreed breakdown with 2 ordinary seats and 1 Sweet Box pair."""
    return {
        "ordinary_seats": [
            {
                "seat_identity": "00100101",
                "original_price_vnd": 85000,
                "operator_selling_price_vnd": 80000,
            },
            {
                "seat_identity": "00100201",
                "original_price_vnd": 85000,
                "operator_selling_price_vnd": 80000,
            },
        ],
        "sweetbox_pairs": [
            {
                "couple_code": "82",
                "seat_identities": ["01200701", "01200801"],
                "original_pair_price_vnd": 300000,
                "operator_selling_pair_price_vnd": 280000,
            }
        ],
    }


async def _create_test_snapshot_and_quote(session) -> tuple[CGVSourceSnapshotRecord, BookingQuoteRecord]:
    """Helper to create a parent CGV source snapshot and accepted booking quote."""
    snapshot = CGVSourceSnapshotRecord(
        cinema_id="006",
        session_id="20261126-001",
        show_date="2026-11-26",
        retrieved_at=T0,
        source_payload_json={"sample": True},
        diagnostics_json={"latency_ms": 42},
    )
    session.add(snapshot)
    await session.flush()

    raw_token = generate_secure_token("cst_qte_")
    token_hash = hash_token(raw_token)

    quote = BookingQuoteRecord(
        source_snapshot_id=snapshot.id,
        customer_token_hash=token_hash,
        quote_breakdown_json={
            "ordinary_seats": [
                {
                    "seat_identity": "00100101",
                    "original_price_vnd": 85000,
                    "operator_selling_price_vnd": 80000,
                },
                {
                    "seat_identity": "00100201",
                    "original_price_vnd": 85000,
                    "operator_selling_price_vnd": 80000,
                },
            ],
            "sweetbox_pairs": [
                {
                    "couple_code": "82",
                    "seat_identities": ["01200701", "01200801"],
                    "original_pair_price_vnd": 300000,
                    "operator_selling_pair_price_vnd": 280000,
                }
            ],
        },
        cgv_original_total_vnd=470000,
        operator_selling_total_vnd=440000,
        comparison_status="CHEAPER",
        quote_status="ACCEPTED",
        operator_id="op_minh_01",
        created_at=T0,
        updated_at=T0,
        expires_at=T0 + timedelta(minutes=15),
    )
    session.add(quote)
    await session.flush()
    return snapshot, quote


# =============================================================================
# 3. Database Schema & Constraints Integration Tests
# =============================================================================


@pytest.mark.asyncio
async def test_booking_request_create_valid(db_manager, sample_agreed_breakdown) -> None:
    """BookingRequestRecord creates successfully with valid fields and relationships."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        raw_req_secret = generate_secure_token("cst_req_")
        raw_acc_secret = generate_secure_token("cst_acc_")

        booking_req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.PENDING_REVIEW.value,
            customer_name="Nguyen Van A",
            customer_phone="0912345678",
            customer_email="nguyenvana@example.com",
            customer_notes="Please book aisle if possible",
            customer_request_secret_hash=hash_token(raw_req_secret),
            customer_access_secret_hash=hash_token(raw_acc_secret),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
            claim_deadline_at=T0 + timedelta(minutes=10),
            created_at=T0,
            updated_at=T0,
        )
        session.add(booking_req)
        await session.commit()

        # Query back with selectinload and verify relationships
        from sqlalchemy.orm import selectinload

        stmt = (
            select(BookingRequestRecord)
            .where(BookingRequestRecord.id == booking_req.id)
            .options(
                selectinload(BookingRequestRecord.booking_quote),
                selectinload(BookingRequestRecord.source_snapshot),
            )
        )
        res = await session.execute(stmt)
        refetched = res.scalar_one_or_none()
        assert refetched is not None
        assert refetched.customer_name == "Nguyen Van A"
        assert refetched.request_status == "PENDING_REVIEW"
        assert refetched.booking_quote.id == quote.id
        assert refetched.source_snapshot.id == snapshot.id

        quote_stmt = (
            select(BookingQuoteRecord)
            .where(BookingQuoteRecord.id == quote.id)
            .options(selectinload(BookingQuoteRecord.booking_request))
        )
        q_res = await session.execute(quote_stmt)
        refetched_quote = q_res.scalar_one_or_none()
        assert refetched_quote is not None
        assert refetched_quote.booking_request is not None
        assert refetched_quote.booking_request.id == refetched.id


@pytest.mark.asyncio
async def test_booking_request_unique_quote_constraint(db_manager, sample_agreed_breakdown) -> None:
    """Exactly one BookingRequest can be bound to a BookingQuote (1-to-1 unique)."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        req1 = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.PENDING_REVIEW.value,
            customer_name="First Request",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec1"),
            customer_access_secret_hash=hash_token("acc1"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
        )
        session.add(req1)
        await session.flush()

        req2 = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.PENDING_REVIEW.value,
            customer_name="Duplicate Request",
            customer_phone="0987654321",
            customer_request_secret_hash=hash_token("sec2"),
            customer_access_secret_hash=hash_token("acc2"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
        )
        session.add(req2)
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()


@pytest.mark.asyncio
async def test_booking_request_status_check_constraint(db_manager, sample_agreed_breakdown) -> None:
    """Invalid status values are rejected by ck_booking_requests_status_valid."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status="INVALID_STATUS_XYZ",
            customer_name="Test Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
        )
        session.add(req)
        with pytest.raises(IntegrityError, match="ck_booking_requests_status_valid"):
            await session.flush()
        await session.rollback()


@pytest.mark.asyncio
async def test_booking_request_fulfilled_evidence_constraint(db_manager, sample_agreed_breakdown) -> None:
    """FULFILLED requires cgv_booking_ref, cgv_purchase_at, fulfilling_operator_id, delivery method & timestamp."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        # Incomplete fulfillment evidence: missing fulfilling_operator_id
        req_incomplete = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.FULFILLED.value,
            customer_name="Test Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
            cgv_booking_ref="CGV-999888",
            cgv_purchase_at=T0,
            ticket_delivery_at=T0,
            ticket_delivery_method=TicketDeliveryMethod.ZALO.value,
            fulfilling_operator_id=None,  # Missing!
        )
        session.add(req_incomplete)
        with pytest.raises(IntegrityError, match="ck_booking_requests_fulfilled_has_evidence"):
            await session.flush()
        await session.rollback()

        # Complete fulfillment evidence: succeeds
        snapshot2, quote2 = await _create_test_snapshot_and_quote(session)
        req_complete = BookingRequestRecord(
            booking_quote_id=quote2.id,
            source_snapshot_id=snapshot2.id,
            request_status=BookingRequestStatus.FULFILLED.value,
            customer_name="Test Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
            cgv_booking_ref="CGV-999888",
            cgv_purchase_at=T0,
            fulfilling_operator_id="op_tuan_sg",
            ticket_delivery_at=T0,
            ticket_delivery_method=TicketDeliveryMethod.ZALO.value,
            ticket_delivery_recipient="0912345678",
            closed_at=T0,
        )
        session.add(req_complete)
        await session.flush()
        await session.rollback()


@pytest.mark.asyncio
async def test_booking_request_claimed_operator_constraint(db_manager, sample_agreed_breakdown) -> None:
    """claimed_at set without assigned_operator_id violates check constraint."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.PENDING_REVIEW.value,
            customer_name="Test Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
            claimed_at=T0,
            assigned_operator_id=None,  # Violates constraint!
        )
        session.add(req)
        with pytest.raises(IntegrityError, match="ck_booking_requests_claimed_has_operator"):
            await session.flush()
        await session.rollback()


@pytest.mark.asyncio
async def test_booking_request_payment_confirmed_constraint(db_manager, sample_agreed_breakdown) -> None:
    """payment_confirmed_at cannot be set if availability_confirmed_at is NULL."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT.value,
            customer_name="Test Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
            availability_confirmed_at=None,
            payment_confirmed_at=T0,  # Invalid: payment confirmed before availability!
        )
        session.add(req)
        with pytest.raises(IntegrityError, match="ck_booking_requests_payment_confirmed"):
            await session.flush()
        await session.rollback()


# =============================================================================
# 4. PostgreSQL Trigger Tests: Breakdown Validation
# =============================================================================


@pytest.mark.asyncio
async def test_trigger_agreed_breakdown_selling_mismatch_fails(db_manager, sample_agreed_breakdown) -> None:
    """Trigger rejects agreed breakdown when sum does not match agreed_operator_selling_total_vnd."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.PENDING_REVIEW.value,
            customer_name="Test Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=500000,  # Mismatch! Breakdown sum is 440000
            agreed_breakdown_json=sample_agreed_breakdown,
        )
        session.add(req)
        with pytest.raises(DBAPIError, match="Agreed breakdown selling sum"):
            await session.flush()
        await session.rollback()


@pytest.mark.asyncio
async def test_trigger_agreed_breakdown_sweetbox_pair_count_fails(db_manager) -> None:
    """Trigger rejects Sweet Box pair with fewer or more than 2 seat identities."""
    invalid_sb_breakdown = {
        "ordinary_seats": [],
        "sweetbox_pairs": [
            {
                "couple_code": "82",
                "seat_identities": ["01200701"],  # Invalid: only 1 seat!
                "original_pair_price_vnd": 300000,
                "operator_selling_pair_price_vnd": 280000,
            }
        ],
    }
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.PENDING_REVIEW.value,
            customer_name="Test Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=300000,
            agreed_operator_selling_total_vnd=280000,
            agreed_breakdown_json=invalid_sb_breakdown,
        )
        session.add(req)
        with pytest.raises(DBAPIError, match="must contain an array seat_identities of exactly 2 items"):
            await session.flush()
        await session.rollback()


# =============================================================================
# 5. PostgreSQL Trigger Tests: Terminal State Guard
# =============================================================================


@pytest.mark.asyncio
@pytest.mark.parametrize("terminal_status", [s.value for s in TERMINAL_BOOKING_REQUEST_STATES])
async def test_trigger_terminal_guard_rejects_mutation(
    db_manager, sample_agreed_breakdown, terminal_status
) -> None:
    """Trigger trg_validate_booking_request_terminal_guard strictly forbids any update to terminal records."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        # Create record in terminal state
        req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=terminal_status,
            customer_name="Terminal Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
            closed_at=T0,
        )
        if terminal_status == BookingRequestStatus.FULFILLED.value:
            req.cgv_booking_ref = "CGV-123456"
            req.cgv_purchase_at = T0
            req.fulfilling_operator_id = "op_admin_lead"
            req.ticket_delivery_at = T0
            req.ticket_delivery_method = TicketDeliveryMethod.DIRECT_DOWNLOAD.value

        session.add(req)
        await session.flush()

        # Attempt to modify an attribute on this terminal record
        req.operator_internal_notes = "Attempting illegal post-terminal edit"
        with pytest.raises(DBAPIError, match="Cannot update booking request .* in terminal state"):
            await session.flush()
        await session.rollback()


@pytest.mark.asyncio
async def test_trigger_terminal_guard_allows_active_mutation(db_manager, sample_agreed_breakdown) -> None:
    """Active non-terminal states can be freely updated."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.PENDING_REVIEW.value,
            customer_name="Active Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
        )
        session.add(req)
        await session.flush()

        # Valid transition: claim by operator
        req.request_status = BookingRequestStatus.UNDER_VERIFICATION.value
        req.assigned_operator_id = "op_minh_01"
        req.claimed_at = T1
        req.verification_started_at = T1
        req.operator_internal_notes = "Claimed for verification"
        await session.flush()

        refetched = await session.get(BookingRequestRecord, req.id)
        assert refetched.request_status == "UNDER_VERIFICATION"
        assert refetched.assigned_operator_id == "op_minh_01"
        await session.rollback()


# =============================================================================
# 7. Migration 0008 Downgrade Guard & Isolated Schema Test
# =============================================================================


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


@pytest.mark.asyncio
async def test_migration_0008_downgrade_guard(tmp_path: Path) -> None:
    """Migration 0008 refuses downgrade when booking_requests has records, succeeds when empty."""
    import asyncio

    schema_name = f"test_mig0008_{uuid4().hex[:8]}"
    settings = get_settings()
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
        # 1. Upgrade to head (includes 0008)
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        source_id = uuid4()
        quote_id = uuid4()
        req_id = uuid4()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            # Insert snapshot
            await session.execute(
                text(
                    f"""
                    INSERT INTO {schema_name}.cgv_source_snapshots (
                        id, cinema_id, session_id, show_date, retrieved_at, created_at, source_payload_json, diagnostics_json
                    ) VALUES (
                        :id, '006', '9999', '2026-11-26', NOW(), NOW(), '{{}}'::jsonb, '{{}}'::jsonb
                    )
                    """
                ),
                {"id": source_id},
            )
            # Insert quote
            await session.execute(
                text(
                    f"""
                    INSERT INTO {schema_name}.booking_quotes (
                        id, source_snapshot_id, customer_token_hash, quote_status, comparison_status,
                        cgv_original_total_vnd, operator_selling_total_vnd, quote_breakdown_json,
                        version_id, created_at, updated_at
                    ) VALUES (
                        :id, :source_id, 'dummy_token_hash', 'ACCEPTED', 'CHEAPER',
                        85000, 80000,
                        '{{"ordinary_seats": [{{"seat_identity": "A1", "original_price_vnd": 85000, "operator_selling_price_vnd": 80000}}], "sweetbox_pairs": []}}'::jsonb,
                        1, NOW(), NOW()
                    )
                    """
                ),
                {"id": quote_id, "source_id": source_id},
            )
            # Insert booking request
            await session.execute(
                text(
                    f"""
                    INSERT INTO {schema_name}.booking_requests (
                        id, booking_quote_id, source_snapshot_id, request_status,
                        customer_name, customer_phone, customer_request_secret_hash, customer_access_secret_hash,
                        agreed_cgv_original_total_vnd, agreed_operator_selling_total_vnd,
                        agreed_breakdown_json, version_id, created_at, updated_at
                    ) VALUES (
                        :id, :quote_id, :source_id, 'PENDING_REVIEW',
                        'Guard Test Customer', '0900000000', 'req_sec_hash', 'acc_sec_hash',
                        85000, 80000,
                        '{{"ordinary_seats": [{{"seat_identity": "A1", "original_price_vnd": 85000, "operator_selling_price_vnd": 80000}}], "sweetbox_pairs": []}}'::jsonb,
                        1, NOW(), NOW()
                    )
                    """
                ),
                {"id": req_id, "quote_id": quote_id, "source_id": source_id},
            )
            await session.commit()

        # 2. Downgrade should be refused because records exist
        with pytest.raises(Exception) as exc_info:
            await asyncio.to_thread(command.downgrade, alembic_cfg, "-1")
        assert "REFUSING DESTRUCTIVE DOWNGRADE" in str(exc_info.value)
        assert "booking_requests" in str(exc_info.value)

        # 3. Delete booking request record and test successful downgrade
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.execute(text(f"DELETE FROM {schema_name}.booking_requests"))
            await session.commit()

        # Downgrade to 0007 succeeds now
        await asyncio.to_thread(command.downgrade, alembic_cfg, "-1")

        # 4. Re-upgrade to head succeeds
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

    finally:
        await test_mgr.dispose()
        teardown_mgr = DatabaseManager(settings.DATABASE_URL)
        async with teardown_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        await teardown_mgr.dispose()



@pytest.mark.asyncio
async def test_idempotency_record_persistence_and_crypto(db_manager, sample_agreed_breakdown) -> None:
    """IdempotencyRecord correctly stores encrypted payload and decrypts identically."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        # 1. Create booking request
        booking_req = BookingRequestRecord(
            booking_quote_id=quote.id,
            source_snapshot_id=snapshot.id,
            request_status=BookingRequestStatus.PENDING_REVIEW.value,
            customer_name="Idempotent Customer",
            customer_phone="0912345678",
            customer_request_secret_hash=hash_token("sec"),
            customer_access_secret_hash=hash_token("acc"),
            agreed_cgv_original_total_vnd=470000,
            agreed_operator_selling_total_vnd=440000,
            agreed_breakdown_json=sample_agreed_breakdown,
        )
        session.add(booking_req)
        await session.flush()

        # 2. Prepare idempotency encryption
        salt = os.urandom(16)
        encryption_key = derive_encryption_key("idempotency-master-secret", salt=salt)
        response_data = {
            "booking_request_id": str(booking_req.id),
            "customer_access_secret": "cst_acc_plain_value_for_recovery",
            "request_status": "PENDING_REVIEW",
        }
        plaintext_bytes = canonical_json_dumps(response_data)
        nonce, ciphertext, tag = encrypt_payload_aes_gcm(plaintext_bytes, encryption_key)

        fingerprint = compute_request_fingerprint(
            "POST",
            "/api/v1/booking-requests",
            quote.id,
            quote.customer_token_hash,
            b'{"customer_name":"Idempotent Customer"}',
        )

        idemp_record = IdempotencyRecord(
            request_fingerprint=fingerprint,
            idempotency_key="idemp-key-xyz-12345",
            endpoint="/api/v1/booking-requests",
            booking_quote_id=quote.id,
            booking_request_id=booking_req.id,
            response_status_code=201,
            encrypted_response_payload=ciphertext,
            encryption_nonce=nonce,
            auth_tag=tag,
            key_derivation_salt=salt,
            created_at=T0,
            expires_at=T0 + timedelta(minutes=15),
        )
        session.add(idemp_record)
        await session.commit()

        # 3. Refetch and decrypt
        refetched = await session.get(IdempotencyRecord, idemp_record.id)
        assert refetched is not None
        assert refetched.response_status_code == 201

        derived_read_key = derive_encryption_key(
            "idempotency-master-secret", salt=refetched.key_derivation_salt
        )
        decrypted_bytes = decrypt_payload_aes_gcm(
            refetched.encrypted_response_payload,
            refetched.encryption_nonce,
            refetched.auth_tag,
            derived_read_key,
        )
        recovered_data = json.loads(decrypted_bytes.decode("utf-8"))
        assert recovered_data == response_data
        assert recovered_data["customer_access_secret"] == "cst_acc_plain_value_for_recovery"


@pytest.mark.asyncio
async def test_idempotency_duplicate_fingerprint_rejected(db_manager) -> None:
    """Duplicate request_fingerprint is rejected by unique index."""
    async with db_manager.session_factory() as session:
        snapshot, quote = await _create_test_snapshot_and_quote(session)

        salt = os.urandom(16)
        key = derive_encryption_key("secret", salt=salt)
        nonce, ct, tag = encrypt_payload_aes_gcm(b"response1", key)

        rec1 = IdempotencyRecord(
            request_fingerprint="unique-fingerprint-abc-123",
            idempotency_key="key1",
            endpoint="/api/v1/booking-requests",
            booking_quote_id=quote.id,
            response_status_code=201,
            encrypted_response_payload=ct,
            encryption_nonce=nonce,
            auth_tag=tag,
            key_derivation_salt=salt,
            expires_at=T0 + timedelta(minutes=15),
        )
        session.add(rec1)
        await session.flush()

        rec2 = IdempotencyRecord(
            request_fingerprint="unique-fingerprint-abc-123",  # DUPLICATE
            idempotency_key="key2",
            endpoint="/api/v1/booking-requests",
            booking_quote_id=quote.id,
            response_status_code=201,
            encrypted_response_payload=ct,
            encryption_nonce=nonce,
            auth_tag=tag,
            key_derivation_salt=salt,
            expires_at=T0 + timedelta(minutes=15),
        )
        session.add(rec2)
        with pytest.raises(IntegrityError):
            await session.flush()
        await session.rollback()
