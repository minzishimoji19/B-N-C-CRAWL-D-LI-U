"""Sprint 3.3 Unit Test Suite: Domain Logic, State Machine, SLAs, Crypto, Masking & Audit.

Covers Section 9.1 unit test requirements without requiring live HTTP calls:
- Quote breakdown & Sweet Box pair immutability (no per-seat division, no double counting)
- Every valid state transition in the 9-state machine
- Every invalid state transition & terminal lock guard
- Customer cancellation guards (allowed states, UNDER_VERIFICATION block, payment lock, version check)
- Payment confirmation & fulfillment evidence validation
- Sensitive payment card (Luhn PAN / CVV) rejection
- Operator identity & attribution validation
- Canonical JSON idempotency fingerprinting & isolation
- Secret hashing, constant-time comparison, and PII masking
- Multi-stage SLA deadline & overdue computation
- Append-only audit service structure & secret exclusion
"""

from datetime import datetime, timedelta, timezone
from uuid import uuid4

from pydantic import ValidationError
import pytest

from app.core.config import Settings
from app.core.crypto import verify_token_hash
from app.db.models.booking_request import BookingRequestRecord
from app.schemas.booking_request import (
    TERMINAL_BOOKING_REQUEST_STATES,
    AdminBookingRequestStatusUpdateRequest,
    BookingRequestAction,
    BookingRequestCreateRequest,
    BookingRequestReasonCode,
    BookingRequestStatus,
    TicketDeliveryMethod,
    contains_sensitive_card_data,
    mask_email,
    mask_phone_number,
)
from app.services.booking_requests.audit_service import BookingRequestAuditService
from app.services.booking_requests.exceptions import (
    BookingRequestAccessDeniedError,
    BookingRequestConcurrencyError,
    BookingRequestValidationError,
    InvalidStateTransitionError,
    MissingIdempotencyKeyError,
    MissingOperatorIdError,
    PaymentAlreadyConfirmedError,
    PaymentNotYetConfirmedError,
    TerminalStateLockedError,
    UnrecognizedOperatorError,
)
from app.services.booking_requests.idempotency_service import (
    BookingRequestIdempotencyService,
)
from app.services.booking_requests.service import (
    BookingRequestService,
    build_agreed_pricing_dto,
    build_customer_dto,
)
from app.services.booking_requests.state_machine import (
    BookingRequestStateMachineService,
)

T0 = datetime(2026, 11, 26, 12, 0, 0, tzinfo=timezone.utc)


def _make_settings() -> Settings:
    return Settings(
        _env_file=None,
        APP_ENV="test",
        DATABASE_URL="postgresql+asyncpg://u:p@localhost:5432/testdb",
        ADMIN_API_KEY="unit-test-admin-secret-key-2026",
        APPROVED_OPERATOR_IDS="op_minh_01,op_linh_hn,op_tuan_sg,op_admin_lead",
        CLAIM_SLA_MINUTES=10,
        VERIFICATION_SLA_MINUTES=5,
        PAYMENT_SLA_MINUTES=15,
        FULFILLMENT_SLA_MINUTES=10,
        IDEMPOTENCY_TTL_MINUTES=15,
    )


def _make_record(
    *,
    status: str = "PENDING_REVIEW",
    version_id: int = 1,
    assigned_operator_id: str | None = None,
    claimed_at: datetime | None = None,
    availability_confirmed_at: datetime | None = None,
    payment_requested_at: datetime | None = None,
    payment_confirmed_at: datetime | None = None,
) -> BookingRequestRecord:
    return BookingRequestRecord(
        id=uuid4(),
        booking_quote_id=uuid4(),
        source_snapshot_id=uuid4(),
        request_status=status,
        customer_name="Tran Thi B",
        customer_phone="0987654321",
        customer_email="tranthib@example.com",
        customer_notes="Hang ghe giua",
        customer_request_secret_hash="a" * 64,
        customer_access_secret_hash="b" * 64,
        assigned_operator_id=assigned_operator_id,
        operator_internal_notes="Internal private operator note",
        operator_public_notes="Public customer notice",
        agreed_cgv_original_total_vnd=385000,
        agreed_operator_selling_total_vnd=360000,
        agreed_comparison_status="CHEAPER",
        agreed_breakdown_json={
            "ordinary_seats": [
                {
                    "seat_identity": "F05",
                    "original_price_vnd": 85000,
                    "operator_selling_price_vnd": 80000,
                }
            ],
            "sweetbox_pairs": [
                {
                    "couple_code": "SB_L1_L2",
                    "seat_identities": ["L01", "L02"],
                    "original_pair_price_vnd": 300000,
                    "operator_selling_pair_price_vnd": 280000,
                }
            ],
        },
        audit_trail_json=[],
        version_id=version_id,
        created_at=T0,
        updated_at=T0,
        claimed_at=claimed_at,
        availability_confirmed_at=availability_confirmed_at,
        payment_requested_at=payment_requested_at,
        payment_confirmed_at=payment_confirmed_at,
    )


# =============================================================================
# 1. Immutable Pricing, Ordinary Seats & Sweet Box Pair Semantics
# =============================================================================


def test_immutable_pricing_and_sweetbox_pair_semantics() -> None:
    """Sweet Box pair price is preserved as a single indivisible pair without division or double counting."""
    record = _make_record()
    pricing = build_agreed_pricing_dto(record)

    assert pricing.cgv_original_total_vnd == 385000  # 85k + 300k (counted once!)
    assert pricing.operator_selling_total_vnd == 360000  # 80k + 280k (counted once!)
    assert pricing.price_difference_vnd == -25000
    assert pricing.comparison_status == "CHEAPER"

    assert len(pricing.breakdown.ordinary_seats) == 1
    assert pricing.breakdown.ordinary_seats[0].seat_identity == "F05"
    assert pricing.breakdown.ordinary_seats[0].original_price_vnd == 85000
    assert pricing.breakdown.ordinary_seats[0].operator_selling_price_vnd == 80000

    assert len(pricing.breakdown.sweetbox_pairs) == 1
    sb = pricing.breakdown.sweetbox_pairs[0]
    assert sb.couple_code == "SB_L1_L2"
    assert sb.seat_identities == ("L01", "L02")
    assert sb.original_pair_price_vnd == 300000
    assert sb.operator_selling_pair_price_vnd == 280000


def test_customer_dto_shields_internal_fields() -> None:
    """CustomerBookingRequestDTO strictly excludes internal notes, hashes, operator IDs, and audit trail."""
    record = _make_record(assigned_operator_id="op_minh_01")
    record.payment_evidence_ref = "VCB-TXN-9988"
    record.delivery_evidence_ref = "ZALO-MSG-1122"
    dto = build_customer_dto(record)
    dumped = dto.model_dump()

    assert "operator_internal_notes" not in dumped
    assert "audit_trail" not in dumped
    assert "assigned_operator_id" not in dumped
    assert "fulfilling_operator_id" not in dumped
    assert "payment_evidence_ref" not in dumped
    assert "delivery_evidence_ref" not in dumped
    assert "customer_access_secret" not in dumped
    assert "customer_access_secret_hash" not in dumped
    assert dumped["operator_public_notes"] == "Public customer notice"


# =============================================================================
# 2. Input Validation, PII Masking & Sensitive Payment Data Rejection
# =============================================================================


def test_pii_masking_helpers() -> None:
    """Phone numbers and emails are deterministically masked for admin list responses."""
    assert mask_phone_number("0912345678") == "0912***678"
    assert mask_phone_number("+84912345678") == "+8491***678"
    assert mask_phone_number("123") == "***"

    assert mask_email("nguyenvana@example.com") == "ng***@example.com"
    assert mask_email("a@domain.vn") == "a***@domain.vn"
    assert mask_email(None) is None


def test_create_request_phone_and_email_validation() -> None:
    """BookingRequestCreateRequest enforces Vietnamese phone format and valid email."""
    valid = BookingRequestCreateRequest(
        quote_id=uuid4(),
        expected_quote_version_id=2,
        customer_name="  Le Hoang Nam  ",
        customer_phone="0912-345-678",
        customer_email="nam@example.com",
    )
    assert valid.customer_name == "Le Hoang Nam"
    assert valid.customer_phone == "0912345678"

    with pytest.raises(ValidationError):
        BookingRequestCreateRequest(
            quote_id=uuid4(),
            expected_quote_version_id=1,
            customer_name="Le Hoang Nam",
            customer_phone="0123456789",  # Invalid VN carrier prefix
        )

    with pytest.raises(ValidationError):
        BookingRequestCreateRequest(
            quote_id=uuid4(),
            expected_quote_version_id=1,
            customer_name="Le Hoang Nam",
            customer_phone="0912345678",
            customer_email="not-an-email",
        )


def test_sensitive_card_pan_and_cvv_rejected() -> None:
    """Luhn-valid card PANs and CVV strings are detected and blocked."""
    # Standard Visa test PAN 4532015112830366 passes Luhn
    assert contains_sensitive_card_data("The: 4532 0151 1283 0366") is True
    assert contains_sensitive_card_data("Ma bao mat CVV: 123") is True
    # Ordinary VietQR bank transfer ref does not trigger false positive
    assert contains_sensitive_card_data("VietQR FT2633099123") is False

    with pytest.raises(ValidationError):
        BookingRequestCreateRequest(
            quote_id=uuid4(),
            expected_quote_version_id=1,
            customer_name="Le Hoang Nam",
            customer_phone="0912345678",
            customer_notes="My card is 4532 0151 1283 0366",
        )


# =============================================================================
# 3. Operator Identity Validation
# =============================================================================


def test_operator_identity_whitelist_validation() -> None:
    """State machine validates X-Operator-Id format and APPROVED_OPERATOR_IDS membership."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()

    assert sm.validate_operator_identity("op_minh_01", settings) == "op_minh_01"

    with pytest.raises(MissingOperatorIdError):
        sm.validate_operator_identity(None, settings)

    with pytest.raises(MissingOperatorIdError):
        sm.validate_operator_identity("ab", settings)  # Too short (< 3 chars)

    with pytest.raises(MissingOperatorIdError):
        sm.validate_operator_identity("bad space id", settings)

    with pytest.raises(UnrecognizedOperatorError):
        sm.validate_operator_identity("op_rogue_99", settings)


# =============================================================================
# 4. Every Valid State Machine Transition
# =============================================================================


def test_all_valid_operator_transitions() -> None:
    """Verify every valid operator transition and sub-state action in the 9-state machine."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()

    # 1. PENDING_REVIEW -> UNDER_VERIFICATION (CLAIM)
    rec = _make_record(status="PENDING_REVIEW", version_id=1)
    t_claim = sm.validate_operator_transition(
        rec,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=1, action="CLAIM"
        ),
        settings=settings,
        now=T0,
    )
    assert t_claim.new_state == "UNDER_VERIFICATION"
    assert t_claim.resolved_action == BookingRequestAction.CLAIM

    # 2. UNDER_VERIFICATION -> UNDER_VERIFICATION (START_VERIFICATION)
    rec_uv = _make_record(
        status="UNDER_VERIFICATION",
        version_id=2,
        assigned_operator_id="op_minh_01",
        claimed_at=T0,
    )
    t_sv = sm.validate_operator_transition(
        rec_uv,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=2, action="START_VERIFICATION"
        ),
        settings=settings,
        now=T0,
    )
    assert t_sv.new_state == "UNDER_VERIFICATION"
    assert t_sv.audit_action_name == "VERIFICATION_STARTED"

    # 3. UNDER_VERIFICATION -> AVAILABILITY_CONFIRMED
    t_avail = sm.validate_operator_transition(
        rec_uv,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=2,
            new_status=BookingRequestStatus.AVAILABILITY_CONFIRMED,
            operator_internal_notes="Checked CGV app; seats F05, L01, L02 empty.",
        ),
        settings=settings,
        now=T0,
    )
    assert t_avail.new_state == "AVAILABILITY_CONFIRMED"

    # 4. AVAILABILITY_CONFIRMED -> AWAITING_CUSTOMER_PAYMENT
    rec_ac = _make_record(
        status="AVAILABILITY_CONFIRMED",
        version_id=3,
        assigned_operator_id="op_minh_01",
        claimed_at=T0,
        availability_confirmed_at=T0,
    )
    t_req_pay = sm.validate_operator_transition(
        rec_ac,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=3,
            action="REQUEST_PAYMENT",
            operator_public_notes="Vui long chuyen khoan 360.000d qua VietQR.",
        ),
        settings=settings,
        now=T0,
    )
    assert t_req_pay.new_state == "AWAITING_CUSTOMER_PAYMENT"

    # 5. AWAITING_CUSTOMER_PAYMENT -> AWAITING_CUSTOMER_PAYMENT (CONFIRM_PAYMENT)
    rec_acp = _make_record(
        status="AWAITING_CUSTOMER_PAYMENT",
        version_id=4,
        assigned_operator_id="op_minh_01",
        claimed_at=T0,
        availability_confirmed_at=T0,
        payment_requested_at=T0,
    )
    t_conf_pay = sm.validate_operator_transition(
        rec_acp,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=4,
            action="CONFIRM_PAYMENT",
            payment_evidence_ref="FT26330112233",
        ),
        settings=settings,
        now=T0,
    )
    assert t_conf_pay.new_state == "AWAITING_CUSTOMER_PAYMENT"
    assert t_conf_pay.payment_evidence_ref == "FT26330112233"

    # 6. AWAITING_CUSTOMER_PAYMENT (paid) -> FULFILLED (by fulfilling operator op_tuan_sg)
    rec_paid = _make_record(
        status="AWAITING_CUSTOMER_PAYMENT",
        version_id=5,
        assigned_operator_id="op_minh_01",
        claimed_at=T0,
        availability_confirmed_at=T0,
        payment_requested_at=T0,
        payment_confirmed_at=T0,
    )
    t_fulf = sm.validate_operator_transition(
        rec_paid,
        operator_id="op_tuan_sg",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=5,
            action="COMPLETE_FULFILLMENT",
            new_status=BookingRequestStatus.FULFILLED,
            cgv_booking_ref="CGV-VN-889900",
            cgv_purchase_at=T0 - timedelta(minutes=2),
            fulfilling_operator_id="op_tuan_sg",
            ticket_delivery_method=TicketDeliveryMethod.ZALO,
            ticket_delivery_at=T0 - timedelta(minutes=1),
            delivery_evidence_ref="zalo_msg_001",
        ),
        settings=settings,
        now=T0,
    )
    assert t_fulf.new_state == "FULFILLED"

    # 7. Rejections & Operator Cancellations
    t_rej_unavail = sm.validate_operator_transition(
        rec_uv,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=2,
            new_status=BookingRequestStatus.REJECTED_UNAVAILABLE,
            cancellation_reason_code=BookingRequestReasonCode.SEATS_UNAVAILABLE_CGV,
            operator_internal_notes="Seat L01 sold on CGV.",
            operator_public_notes="Ghe da duoc khach khac mua tren CGV.",
        ),
        settings=settings,
        now=T0,
    )
    assert t_rej_unavail.new_state == "REJECTED_UNAVAILABLE"

    t_rej_price = sm.validate_operator_transition(
        rec_uv,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=2,
            new_status=BookingRequestStatus.REJECTED_PRICE_CHANGED,
            cancellation_reason_code=BookingRequestReasonCode.CGV_PRICE_DISCREPANCY,
            operator_internal_notes="CGV holiday surcharge +30k.",
            operator_public_notes="Gia ve tai rap CGV da thay doi.",
        ),
        settings=settings,
        now=T0,
    )
    assert t_rej_price.new_state == "REJECTED_PRICE_CHANGED"

    t_op_cancel = sm.validate_operator_transition(
        rec_acp,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=4,
            new_status=BookingRequestStatus.CANCELLED_OPERATOR,
            cancellation_reason_code=BookingRequestReasonCode.PAYMENT_UNVERIFIED,
            operator_internal_notes="15m payment SLA elapsed without bank transfer.",
            operator_public_notes="Yeu cau bi huy do qua thoi gian thanh toan.",
        ),
        settings=settings,
        now=T0,
    )
    assert t_op_cancel.new_state == "CANCELLED_OPERATOR"


# =============================================================================
# 5. Every Invalid State Machine Transition & Guard Violation
# =============================================================================


@pytest.mark.parametrize(
    ("from_status", "target_status"),
    [
        ("PENDING_REVIEW", BookingRequestStatus.AVAILABILITY_CONFIRMED),
        ("PENDING_REVIEW", BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT),
        ("PENDING_REVIEW", BookingRequestStatus.FULFILLED),
        ("PENDING_REVIEW", BookingRequestStatus.REJECTED_UNAVAILABLE),
        ("PENDING_REVIEW", BookingRequestStatus.REJECTED_PRICE_CHANGED),
        ("PENDING_REVIEW", BookingRequestStatus.CANCELLED_CUSTOMER),
        ("UNDER_VERIFICATION", BookingRequestStatus.PENDING_REVIEW),
        ("UNDER_VERIFICATION", BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT),
        ("UNDER_VERIFICATION", BookingRequestStatus.FULFILLED),
        ("AVAILABILITY_CONFIRMED", BookingRequestStatus.UNDER_VERIFICATION),
        ("AVAILABILITY_CONFIRMED", BookingRequestStatus.FULFILLED),
        ("AWAITING_CUSTOMER_PAYMENT", BookingRequestStatus.UNDER_VERIFICATION),
        ("AWAITING_CUSTOMER_PAYMENT", BookingRequestStatus.AVAILABILITY_CONFIRMED),
    ],
)
def test_invalid_state_transitions_rejected(
    from_status: str, target_status: BookingRequestStatus
) -> None:
    """Illegal forward-skipping, backward, or customer-spoofed operator transitions are blocked."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()
    rec = _make_record(
        status=from_status,
        version_id=1,
        assigned_operator_id="op_minh_01" if from_status != "PENDING_REVIEW" else None,
    )
    with pytest.raises((InvalidStateTransitionError, BookingRequestValidationError)):
        sm.validate_operator_transition(
            rec,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=1,
                new_status=target_status,
                operator_internal_notes="note",
                operator_public_notes="note",
                cancellation_reason_code=BookingRequestReasonCode.SEATS_UNAVAILABLE_CGV,
            ),
            settings=settings,
            now=T0,
        )


@pytest.mark.parametrize("terminal_state", [s.value for s in TERMINAL_BOOKING_REQUEST_STATES])
def test_terminal_states_permanently_locked(terminal_state: str) -> None:
    """All 5 terminal states reject both operator transitions and customer cancellations."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()
    rec = _make_record(status=terminal_state, version_id=3)

    with pytest.raises(TerminalStateLockedError):
        sm.validate_operator_transition(
            rec,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=3, action="CLAIM"
            ),
            settings=settings,
            now=T0,
        )

    with pytest.raises(TerminalStateLockedError):
        sm.validate_customer_cancellation(rec, expected_version_id=3)


def test_customer_cancellation_guards() -> None:
    """Customer cancellation allowed only in pre-payment states and blocked in UNDER_VERIFICATION or post-payment."""
    sm = BookingRequestStateMachineService()

    # Allowed in PENDING_REVIEW, AVAILABILITY_CONFIRMED, AWAITING_CUSTOMER_PAYMENT (unpaid)
    for st in ("PENDING_REVIEW", "AVAILABILITY_CONFIRMED", "AWAITING_CUSTOMER_PAYMENT"):
        rec = _make_record(status=st, version_id=2, payment_confirmed_at=None)
        sm.validate_customer_cancellation(rec, expected_version_id=2)

    # Blocked in UNDER_VERIFICATION
    rec_uv = _make_record(status="UNDER_VERIFICATION", version_id=2)
    with pytest.raises(InvalidStateTransitionError):
        sm.validate_customer_cancellation(rec_uv, expected_version_id=2)

    # Blocked once payment_confirmed_at is set (even if version differs due to concurrent confirm!)
    rec_paid = _make_record(
        status="AWAITING_CUSTOMER_PAYMENT", version_id=3, payment_confirmed_at=T0
    )
    with pytest.raises(PaymentAlreadyConfirmedError):
        sm.validate_customer_cancellation(rec_paid, expected_version_id=2)

    # Version mismatch when unpaid -> BookingRequestConcurrencyError
    rec_unpaid = _make_record(status="PENDING_REVIEW", version_id=4)
    with pytest.raises(BookingRequestConcurrencyError):
        sm.validate_customer_cancellation(rec_unpaid, expected_version_id=3)


def test_payment_and_fulfillment_evidence_guards() -> None:
    """Fulfillment requires prior CONFIRM_PAYMENT, full evidence, matching operator ID, and sane timestamps."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()

    # 1. Cannot fulfill before payment confirmed
    rec_unpaid = _make_record(
        status="AWAITING_CUSTOMER_PAYMENT",
        version_id=4,
        assigned_operator_id="op_minh_01",
        payment_confirmed_at=None,
    )
    with pytest.raises(PaymentNotYetConfirmedError):
        sm.validate_operator_transition(
            rec_unpaid,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=4,
                action="COMPLETE_FULFILLMENT",
                cgv_booking_ref="CGV-99999",
                cgv_purchase_at=T0,
                fulfilling_operator_id="op_minh_01",
                ticket_delivery_method=TicketDeliveryMethod.ZALO,
                ticket_delivery_at=T0,
            ),
            settings=settings,
            now=T0,
        )

    rec_paid = _make_record(
        status="AWAITING_CUSTOMER_PAYMENT",
        version_id=5,
        assigned_operator_id="op_minh_01",
        payment_confirmed_at=T0,
    )

    # 2. Cannot confirm payment twice
    with pytest.raises(PaymentAlreadyConfirmedError):
        sm.validate_operator_transition(
            rec_paid,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=5, action="CONFIRM_PAYMENT"
            ),
            settings=settings,
            now=T0,
        )

    # 3. Missing evidence fields -> 422 MISSING_FULFILLMENT_EVIDENCE
    with pytest.raises(BookingRequestValidationError) as exc_missing:
        sm.validate_operator_transition(
            rec_paid,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=5,
                action="COMPLETE_FULFILLMENT",
                cgv_booking_ref="123",  # Too short (< 5)
            ),
            settings=settings,
            now=T0,
        )
    assert exc_missing.value.code == "MISSING_FULFILLMENT_EVIDENCE"

    # 4. Operator attribution mismatch (X-Operator-Id != fulfilling_operator_id) -> 403
    with pytest.raises(BookingRequestAccessDeniedError) as exc_attr:
        sm.validate_operator_transition(
            rec_paid,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=5,
                action="COMPLETE_FULFILLMENT",
                cgv_booking_ref="CGV-99999",
                cgv_purchase_at=T0 - timedelta(minutes=2),
                fulfilling_operator_id="op_tuan_sg",  # Spoofing another operator!
                ticket_delivery_method=TicketDeliveryMethod.SMS,
                ticket_delivery_at=T0 - timedelta(minutes=1),
            ),
            settings=settings,
            now=T0,
        )
    assert exc_attr.value.code == "OPERATOR_ATTRIBUTION_MISMATCH"

    # 5. Delivery timestamp earlier than purchase timestamp -> 422
    with pytest.raises(BookingRequestValidationError) as exc_ts:
        sm.validate_operator_transition(
            rec_paid,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=5,
                action="COMPLETE_FULFILLMENT",
                cgv_booking_ref="CGV-99999",
                cgv_purchase_at=T0,
                fulfilling_operator_id="op_minh_01",
                ticket_delivery_method=TicketDeliveryMethod.EMAIL,
                ticket_delivery_at=T0 - timedelta(minutes=5),
            ),
            settings=settings,
            now=T0,
        )
    assert exc_ts.value.code == "INVALID_FULFILLMENT_TIMESTAMPS"


# =============================================================================
# 6. SLA Calculation, Canonical Idempotency Fingerprinting & Audit Trail
# =============================================================================


def test_multi_stage_sla_overdue_calculation() -> None:
    """Verify Claim, Verification, Payment, and Fulfillment SLA overdue indicators."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()

    # Claim SLA (10m)
    rec_pending = _make_record(status="PENDING_REVIEW")
    assert sm.compute_sla_status(rec_pending, settings=settings, now=T0 + timedelta(minutes=9)).is_claim_overdue is False
    sla_claim = sm.compute_sla_status(rec_pending, settings=settings, now=T0 + timedelta(minutes=11))
    assert sla_claim.is_claim_overdue is True
    assert sla_claim.is_overdue is True

    # Verification SLA (5m from claimed_at)
    rec_uv = _make_record(status="UNDER_VERIFICATION", claimed_at=T0)
    assert sm.compute_sla_status(rec_uv, settings=settings, now=T0 + timedelta(minutes=4)).is_verification_overdue is False
    assert sm.compute_sla_status(rec_uv, settings=settings, now=T0 + timedelta(minutes=6)).is_verification_overdue is True

    # Payment SLA (15m from payment_requested_at while unpaid)
    rec_pay = _make_record(status="AWAITING_CUSTOMER_PAYMENT", payment_requested_at=T0)
    assert sm.compute_sla_status(rec_pay, settings=settings, now=T0 + timedelta(minutes=14)).is_payment_overdue is False
    assert sm.compute_sla_status(rec_pay, settings=settings, now=T0 + timedelta(minutes=16)).is_payment_overdue is True

    # Fulfillment SLA (10m from payment_confirmed_at)
    rec_fulf = _make_record(
        status="AWAITING_CUSTOMER_PAYMENT",
        payment_requested_at=T0,
        payment_confirmed_at=T0 + timedelta(minutes=5),
    )
    sla_fulf = sm.compute_sla_status(rec_fulf, settings=settings, now=T0 + timedelta(minutes=16))
    assert sla_fulf.is_payment_overdue is False
    assert sla_fulf.is_fulfillment_overdue is True
    assert sla_fulf.is_overdue is True


def test_idempotency_canonical_fingerprint_and_key_validation() -> None:
    """Canonical JSON fingerprinting produces identical hashes regardless of dict key order."""
    svc = BookingRequestIdempotencyService(settings=_make_settings())

    with pytest.raises(MissingIdempotencyKeyError):
        svc.validate_idempotency_key(None)
    with pytest.raises(MissingIdempotencyKeyError):
        svc.validate_idempotency_key("short")

    q_id = uuid4()
    fp1 = svc.build_fingerprint(
        method="POST",
        endpoint="/api/v1/booking-requests",
        quote_id=q_id,
        raw_quote_token="tok_abc",
        canonical_payload_dict={"a": 1, "b": "two", "nested": {"x": 10, "y": 20}},
    )
    fp2 = svc.build_fingerprint(
        method="POST",
        endpoint="/api/v1/booking-requests",
        quote_id=q_id,
        raw_quote_token="tok_abc",
        canonical_payload_dict={"nested": {"y": 20, "x": 10}, "b": "two", "a": 1},
    )
    assert fp1 == fp2

    fp_other_tok = svc.build_fingerprint(
        method="POST",
        endpoint="/api/v1/booking-requests",
        quote_id=q_id,
        raw_quote_token="tok_different",
        canonical_payload_dict={"a": 1, "b": "two", "nested": {"x": 10, "y": 20}},
    )
    assert fp1 != fp_other_tok


def test_audit_service_and_secret_generation() -> None:
    """Audit service is append-only and customer access secrets verify in constant time."""
    secret = BookingRequestService.generate_customer_access_secret()
    assert secret.startswith("cbr_sec_")
    from app.core.crypto import hash_token

    digest = hash_token(secret)
    assert verify_token_hash(secret, digest) is True
    assert verify_token_hash("cbr_sec_invalid", digest) is False

    audit = BookingRequestAuditService()
    req_id = uuid4()
    trail_1 = audit.append_event(
        None,
        booking_request_id=req_id,
        version_id=1,
        old_state=None,
        new_state="PENDING_REVIEW",
        action="REQUEST_CREATED",
        actor_type="CUSTOMER",
        timestamp=T0,
    )
    trail_2 = audit.append_event(
        trail_1,
        booking_request_id=req_id,
        version_id=2,
        old_state="PENDING_REVIEW",
        new_state="UNDER_VERIFICATION",
        action="CLAIMED_FOR_VERIFICATION",
        actor_type="OPERATOR",
        operator_id="op_minh_01",
        timestamp=T0 + timedelta(minutes=1),
    )
    assert len(trail_1) == 1
    assert len(trail_2) == 2
    assert trail_2[1]["operator_id"] == "op_minh_01"


# =============================================================================
# 7. Sprint 3.4.1 Mandatory State Machine Compliance Tests
# =============================================================================


def test_sprint3_4_1_request_payment_from_under_verification_rejected() -> None:
    """REQUEST_PAYMENT from UNDER_VERIFICATION must be rejected without mutating the record."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()
    rec = _make_record(
        status="UNDER_VERIFICATION",
        version_id=2,
        assigned_operator_id="op_minh_01",
        claimed_at=T0,
    )
    with pytest.raises(InvalidStateTransitionError):
        sm.validate_operator_transition(
            rec,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=2,
                action="REQUEST_PAYMENT",
                new_status=BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT,
                operator_public_notes="Chuyen khoan VietQR 360k",
            ),
            settings=settings,
            now=T0,
        )
    assert rec.request_status == "UNDER_VERIFICATION"
    assert rec.version_id == 2


def test_sprint3_4_1_confirm_payment_from_availability_confirmed_rejected() -> None:
    """CONFIRM_PAYMENT from AVAILABILITY_CONFIRMED must be rejected without mutating the record."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()
    rec = _make_record(
        status="AVAILABILITY_CONFIRMED",
        version_id=3,
        assigned_operator_id="op_minh_01",
        claimed_at=T0,
        availability_confirmed_at=T0,
    )
    with pytest.raises(InvalidStateTransitionError):
        sm.validate_operator_transition(
            rec,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=3,
                action="CONFIRM_PAYMENT",
                payment_evidence_ref="FT2600001111",
            ),
            settings=settings,
            now=T0,
        )
    assert rec.request_status == "AVAILABILITY_CONFIRMED"
    assert rec.payment_confirmed_at is None
    assert rec.version_id == 3


def test_sprint3_4_1_confirm_payment_before_payment_request_rejected() -> None:
    """CONFIRM_PAYMENT in PENDING_REVIEW or UNDER_VERIFICATION (before payment request) is rejected."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()

    for early_status in ("PENDING_REVIEW", "UNDER_VERIFICATION"):
        rec = _make_record(
            status=early_status,
            version_id=1,
            assigned_operator_id="op_minh_01" if early_status != "PENDING_REVIEW" else None,
        )
        with pytest.raises(InvalidStateTransitionError):
            sm.validate_operator_transition(
                rec,
                operator_id="op_minh_01",
                payload=AdminBookingRequestStatusUpdateRequest(
                    expected_version_id=1,
                    action="CONFIRM_PAYMENT",
                    payment_evidence_ref="FT2600002222",
                ),
                settings=settings,
                now=T0,
            )
        assert rec.request_status == early_status
        assert rec.payment_confirmed_at is None


def test_sprint3_4_1_complete_fulfillment_before_payment_confirmation_rejected() -> None:
    """COMPLETE_FULFILLMENT before payment confirmation (both in AVAILABILITY_CONFIRMED and unpaid AWAITING_CUSTOMER_PAYMENT) is rejected."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()

    # Case A: From AVAILABILITY_CONFIRMED
    rec_ac = _make_record(
        status="AVAILABILITY_CONFIRMED",
        version_id=3,
        assigned_operator_id="op_minh_01",
        claimed_at=T0,
        availability_confirmed_at=T0,
    )
    with pytest.raises(InvalidStateTransitionError):
        sm.validate_operator_transition(
            rec_ac,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=3,
                action="COMPLETE_FULFILLMENT",
                new_status=BookingRequestStatus.FULFILLED,
                cgv_booking_ref="CGV-HN-12345",
                cgv_purchase_at=T0 - timedelta(minutes=1),
                fulfilling_operator_id="op_minh_01",
                ticket_delivery_method=TicketDeliveryMethod.ZALO,
                ticket_delivery_at=T0,
            ),
            settings=settings,
            now=T0,
        )
    assert rec_ac.request_status == "AVAILABILITY_CONFIRMED"

    # Case B: From AWAITING_CUSTOMER_PAYMENT with payment_confirmed_at=None
    rec_unpaid = _make_record(
        status="AWAITING_CUSTOMER_PAYMENT",
        version_id=4,
        assigned_operator_id="op_minh_01",
        claimed_at=T0,
        availability_confirmed_at=T0,
        payment_requested_at=T0,
        payment_confirmed_at=None,
    )
    with pytest.raises(PaymentNotYetConfirmedError):
        sm.validate_operator_transition(
            rec_unpaid,
            operator_id="op_minh_01",
            payload=AdminBookingRequestStatusUpdateRequest(
                expected_version_id=4,
                action="COMPLETE_FULFILLMENT",
                new_status=BookingRequestStatus.FULFILLED,
                cgv_booking_ref="CGV-HN-12345",
                cgv_purchase_at=T0 - timedelta(minutes=1),
                fulfilling_operator_id="op_minh_01",
                ticket_delivery_method=TicketDeliveryMethod.ZALO,
                ticket_delivery_at=T0,
            ),
            settings=settings,
            now=T0,
        )
    assert rec_unpaid.request_status == "AWAITING_CUSTOMER_PAYMENT"


def test_sprint3_4_1_valid_sequential_workflow_end_to_end() -> None:
    """Verify full sequential workflow: PENDING_REVIEW -> UNDER_VERIFICATION -> AVAILABILITY_CONFIRMED -> AWAITING_CUSTOMER_PAYMENT -> CONFIRM_PAYMENT -> FULFILLED."""
    sm = BookingRequestStateMachineService()
    settings = _make_settings()
    rec = _make_record(status="PENDING_REVIEW", version_id=1)

    # Step 1: CLAIM (PENDING_REVIEW -> UNDER_VERIFICATION)
    v1 = sm.validate_operator_transition(
        rec,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=1,
            action="CLAIM",
            new_status=BookingRequestStatus.UNDER_VERIFICATION,
        ),
        settings=settings,
        now=T0,
    )
    assert v1.new_state == "UNDER_VERIFICATION"
    rec.request_status = v1.new_state
    rec.assigned_operator_id = "op_minh_01"
    rec.claimed_at = T0
    rec.version_id += 1

    # Step 2: CONFIRM_AVAILABILITY (UNDER_VERIFICATION -> AVAILABILITY_CONFIRMED)
    v2 = sm.validate_operator_transition(
        rec,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=2,
            action="CONFIRM_AVAILABILITY",
            new_status=BookingRequestStatus.AVAILABILITY_CONFIRMED,
            operator_internal_notes="Verified seats open on CGV POS.",
        ),
        settings=settings,
        now=T0 + timedelta(minutes=1),
    )
    assert v2.new_state == "AVAILABILITY_CONFIRMED"
    rec.request_status = v2.new_state
    rec.availability_confirmed_at = T0 + timedelta(minutes=1)
    rec.version_id += 1

    # Step 3: REQUEST_PAYMENT (AVAILABILITY_CONFIRMED -> AWAITING_CUSTOMER_PAYMENT)
    v3 = sm.validate_operator_transition(
        rec,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=3,
            action="REQUEST_PAYMENT",
            new_status=BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT,
            operator_public_notes="Vui long chuyen khoan 360.000d qua VietQR.",
        ),
        settings=settings,
        now=T0 + timedelta(minutes=2),
    )
    assert v3.new_state == "AWAITING_CUSTOMER_PAYMENT"
    rec.request_status = v3.new_state
    rec.payment_requested_at = T0 + timedelta(minutes=2)
    rec.version_id += 1

    # Step 4: CONFIRM_PAYMENT (AWAITING_CUSTOMER_PAYMENT -> AWAITING_CUSTOMER_PAYMENT with payment_confirmed_at)
    v4 = sm.validate_operator_transition(
        rec,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=4,
            action="CONFIRM_PAYMENT",
            new_status=BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT,
            payment_evidence_ref="FT2633445566",
        ),
        settings=settings,
        now=T0 + timedelta(minutes=5),
    )
    assert v4.new_state == "AWAITING_CUSTOMER_PAYMENT"
    assert v4.payment_evidence_ref == "FT2633445566"
    rec.payment_confirmed_at = T0 + timedelta(minutes=5)
    rec.payment_evidence_ref = v4.payment_evidence_ref
    rec.version_id += 1

    # Step 5: COMPLETE_FULFILLMENT (AWAITING_CUSTOMER_PAYMENT -> FULFILLED)
    v5 = sm.validate_operator_transition(
        rec,
        operator_id="op_minh_01",
        payload=AdminBookingRequestStatusUpdateRequest(
            expected_version_id=5,
            action="COMPLETE_FULFILLMENT",
            new_status=BookingRequestStatus.FULFILLED,
            cgv_booking_ref="CGV-VN-20261130-9988",
            cgv_purchase_at=T0 + timedelta(minutes=6),
            fulfilling_operator_id="op_minh_01",
            ticket_delivery_method=TicketDeliveryMethod.ZALO,
            ticket_delivery_at=T0 + timedelta(minutes=7),
            ticket_delivery_recipient="0987654321",
            delivery_evidence_ref="ZALO-MSG-778899",
            payment_evidence_ref="FT2633445566",
        ),
        settings=settings,
        now=T0 + timedelta(minutes=7),
    )
    assert v5.new_state == "FULFILLED"
    assert v5.payment_evidence_ref == "FT2633445566"
    assert v5.fulfillment_evidence is not None
    assert v5.fulfillment_evidence["cgv_booking_ref"] == "CGV-VN-20261130-9988"
    assert v5.fulfillment_evidence["ticket_delivery_recipient"] == "0987654321"
    assert v5.fulfillment_evidence["delivery_evidence_ref"] == "ZALO-MSG-778899"

