"""Domain schemas, enums, PII masking, and API envelopes for Booking Requests."""

from datetime import datetime
from enum import Enum
import re
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.admin_quotes import PaginationMeta
from app.schemas.common import ResponseMeta
from app.schemas.quote import QuoteBreakdownSchema

_VN_PHONE_RE = re.compile(r"^(0|\+84)(3|5|7|8|9)[0-9]{8}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_CARD_CANDIDATE_RE = re.compile(r"(?<!\d)(?:\d[ -]?){13,19}(?!\d)")
_CVV_KEYWORD_RE = re.compile(r"\b(?:cvv|cvc|cvv2|csc)\s*[:=]?\s*\d{3,4}\b", re.IGNORECASE)


class BookingRequestStatus(str, Enum):
    """Canonical lifecycle states for a customer booking request."""

    PENDING_REVIEW = "PENDING_REVIEW"
    UNDER_VERIFICATION = "UNDER_VERIFICATION"
    AVAILABILITY_CONFIRMED = "AVAILABILITY_CONFIRMED"
    AWAITING_CUSTOMER_PAYMENT = "AWAITING_CUSTOMER_PAYMENT"
    FULFILLED = "FULFILLED"
    REJECTED_UNAVAILABLE = "REJECTED_UNAVAILABLE"
    REJECTED_PRICE_CHANGED = "REJECTED_PRICE_CHANGED"
    CANCELLED_CUSTOMER = "CANCELLED_CUSTOMER"
    CANCELLED_OPERATOR = "CANCELLED_OPERATOR"


class TicketDeliveryMethod(str, Enum):
    """Supported ticket delivery channels for fulfilled booking requests."""

    ZALO = "ZALO"
    SMS = "SMS"
    EMAIL = "EMAIL"
    DIRECT_DOWNLOAD = "DIRECT_DOWNLOAD"
    PHONE_CALL = "PHONE_CALL"


class BookingRequestReasonCode(str, Enum):
    """Standardized cancellation and rejection reason codes."""

    CUSTOMER_WITHDRAWAL = "CUSTOMER_WITHDRAWAL"
    SEATS_UNAVAILABLE_CGV = "SEATS_UNAVAILABLE_CGV"
    CGV_PRICE_DISCREPANCY = "CGV_PRICE_DISCREPANCY"
    CUSTOMER_UNREACHABLE = "CUSTOMER_UNREACHABLE"
    PAYMENT_UNVERIFIED = "PAYMENT_UNVERIFIED"
    OPERATOR_SLA_TIMEOUT = "OPERATOR_SLA_TIMEOUT"


class BookingRequestAction(str, Enum):
    """Canonical operator actions supported by PATCH /status."""

    CLAIM = "CLAIM"
    START_VERIFICATION = "START_VERIFICATION"
    CONFIRM_AVAILABILITY = "CONFIRM_AVAILABILITY"
    REJECT_UNAVAILABLE = "REJECT_UNAVAILABLE"
    REJECT_PRICE_CHANGED = "REJECT_PRICE_CHANGED"
    REQUEST_PAYMENT = "REQUEST_PAYMENT"
    CONFIRM_PAYMENT = "CONFIRM_PAYMENT"
    COMPLETE_FULFILLMENT = "COMPLETE_FULFILLMENT"
    CANCEL_OPERATOR = "CANCEL_OPERATOR"


TERMINAL_BOOKING_REQUEST_STATES: frozenset[BookingRequestStatus] = frozenset(
    {
        BookingRequestStatus.FULFILLED,
        BookingRequestStatus.REJECTED_UNAVAILABLE,
        BookingRequestStatus.REJECTED_PRICE_CHANGED,
        BookingRequestStatus.CANCELLED_CUSTOMER,
        BookingRequestStatus.CANCELLED_OPERATOR,
    }
)

TERMINAL_BOOKING_REQUEST_STATUS_STRINGS: frozenset[str] = frozenset(
    {s.value for s in TERMINAL_BOOKING_REQUEST_STATES}
)

CUSTOMER_CANCELLABLE_STATES: frozenset[BookingRequestStatus] = frozenset(
    {
        BookingRequestStatus.PENDING_REVIEW,
        BookingRequestStatus.AVAILABILITY_CONFIRMED,
        BookingRequestStatus.AWAITING_CUSTOMER_PAYMENT,
    }
)


def _passes_luhn(digits: str) -> bool:
    """Return True if a 13-19 digit string passes the Luhn payment card checksum."""
    if not (13 <= len(digits) <= 19) or not digits.isdigit():
        return False
    if len(set(digits)) == 1:
        return False
    total = 0
    reverse_digits = digits[::-1]
    for idx, ch in enumerate(reverse_digits):
        n = int(ch)
        if idx % 2 == 1:
            n *= 2
            if n > 9:
                n -= 9
        total += n
    return total % 10 == 0


def contains_sensitive_card_data(text_val: str | None) -> bool:
    """Detect forbidden payment card numbers (Luhn PAN) or CVV codes in text fields."""
    if not text_val:
        return False
    if _CVV_KEYWORD_RE.search(text_val):
        return True
    for match in _CARD_CANDIDATE_RE.finditer(text_val):
        digits = re.sub(r"[^0-9]", "", match.group(0))
        if _passes_luhn(digits):
            return True
    return False


def mask_phone_number(phone: str) -> str:
    """Mask middle digits of customer phone number for admin list views (e.g. 0912***678)."""
    cleaned = (phone or "").strip()
    if len(cleaned) < 7:
        return "***"
    if cleaned.startswith("+84") and len(cleaned) >= 11:
        return f"{cleaned[:5]}***{cleaned[-3:]}"
    return f"{cleaned[:4]}***{cleaned[-3:]}"


def mask_email(email: str | None) -> str | None:
    """Mask local part of customer email for admin list views."""
    if not email:
        return None
    cleaned = email.strip()
    if "@" not in cleaned:
        return "***"
    local, domain = cleaned.split("@", 1)
    prefix = local[:2] if len(local) >= 2 else local[:1]
    return f"{prefix}***@{domain}"


# =============================================================================
# Request Payloads
# =============================================================================


class BookingRequestCreateRequest(BaseModel):
    """Payload to atomically accept an offered quote and create a BookingRequest."""

    model_config = ConfigDict(extra="forbid")

    quote_id: UUID = Field(..., description="Target offered BookingQuote ID")
    expected_quote_version_id: int = Field(
        ..., ge=1, description="Expected quote version ID for optimistic concurrency"
    )
    customer_name: str = Field(
        ..., min_length=2, max_length=128, description="Customer full name"
    )
    customer_phone: str = Field(
        ..., min_length=10, max_length=16, description="Vietnamese mobile phone number"
    )
    customer_email: str | None = Field(
        default=None, max_length=255, description="Optional customer email address"
    )
    customer_notes: str | None = Field(
        default=None, max_length=500, description="Optional customer booking instructions"
    )

    @field_validator("customer_name")
    @classmethod
    def validate_customer_name(cls, val: str) -> str:
        cleaned = val.strip()
        if len(cleaned) < 2:
            raise ValueError("customer_name must be at least 2 non-whitespace characters.")
        if contains_sensitive_card_data(cleaned):
            raise ValueError("Sensitive payment card details are not permitted.")
        return cleaned

    @field_validator("customer_phone")
    @classmethod
    def validate_customer_phone(cls, val: str) -> str:
        cleaned = re.sub(r"[\s.-]", "", val.strip())
        if not _VN_PHONE_RE.match(cleaned):
            raise ValueError(
                "customer_phone must be a valid Vietnamese mobile number (e.g. 0912345678 or +84912345678)."
            )
        return cleaned

    @field_validator("customer_email")
    @classmethod
    def validate_customer_email(cls, val: str | None) -> str | None:
        if val is None:
            return None
        cleaned = val.strip()
        if not cleaned:
            return None
        if not _EMAIL_RE.match(cleaned):
            raise ValueError("customer_email must be a valid email address.")
        return cleaned

    @field_validator("customer_notes")
    @classmethod
    def validate_customer_notes(cls, val: str | None) -> str | None:
        if val is None:
            return None
        cleaned = val.strip()
        if not cleaned:
            return None
        if contains_sensitive_card_data(cleaned):
            raise ValueError(
                "Sensitive payment card numbers or CVV codes must never be entered in notes."
            )
        return cleaned


class CustomerBookingRequestCancelRequest(BaseModel):
    """Payload for customer cancellation in permitted pre-payment states."""

    model_config = ConfigDict(extra="forbid")

    expected_version_id: int = Field(
        ..., ge=1, description="Expected BookingRequest version ID for optimistic concurrency"
    )
    customer_notes: str | None = Field(
        default=None, max_length=500, description="Optional customer cancellation note"
    )

    @field_validator("customer_notes")
    @classmethod
    def validate_cancel_notes(cls, val: str | None) -> str | None:
        if val is None:
            return None
        cleaned = val.strip()
        if not cleaned:
            return None
        if contains_sensitive_card_data(cleaned):
            raise ValueError("Sensitive payment card details are not permitted in notes.")
        return cleaned


class AdminBookingRequestStatusUpdateRequest(BaseModel):
    """Payload for operator state transitions, payment confirmation, and fulfillment."""

    model_config = ConfigDict(extra="forbid")

    expected_version_id: int = Field(
        ..., ge=1, description="Expected BookingRequest version ID for optimistic concurrency"
    )
    new_status: BookingRequestStatus | None = Field(
        default=None, description="Target status when performing a state transition"
    )
    action: str | None = Field(
        default=None,
        max_length=64,
        description="Explicit workflow action (e.g. CLAIM, CONFIRM_PAYMENT, COMPLETE_FULFILLMENT)",
    )
    operator_internal_notes: str | None = Field(
        default=None,
        max_length=2000,
        description="Private operator notes (never exposed to customers)",
    )
    operator_public_notes: str | None = Field(
        default=None,
        max_length=2000,
        description="Customer-visible status guidance or payment instructions",
    )
    cancellation_reason_code: BookingRequestReasonCode | None = Field(
        default=None,
        description="Standardized reason code for rejection or cancellation",
    )
    payment_evidence_ref: str | None = Field(
        default=None,
        max_length=255,
        description="Non-sensitive bank transfer/receipt reference ID",
    )
    cgv_booking_ref: str | None = Field(
        default=None,
        max_length=64,
        description="Official CGV booking confirmation code (min 5 chars when fulfilling)",
    )
    cgv_purchase_at: datetime | None = Field(
        default=None, description="Timestamp when operator completed manual CGV checkout"
    )
    fulfilling_operator_id: str | None = Field(
        default=None,
        max_length=64,
        description="Approved operator ID who completed the manual CGV purchase",
    )
    ticket_delivery_method: TicketDeliveryMethod | None = Field(
        default=None, description="Channel used to deliver tickets to customer"
    )
    ticket_delivery_at: datetime | None = Field(
        default=None, description="Timestamp when tickets were dispatched to customer"
    )
    ticket_delivery_recipient: str | None = Field(
        default=None, max_length=255, description="Optional delivery recipient identifier"
    )
    delivery_evidence_ref: str | None = Field(
        default=None,
        max_length=255,
        description="Optional ticket dispatch message/receipt reference",
    )


# =============================================================================
# Response DTOs & Envelopes
# =============================================================================


class AgreedPricingDTO(BaseModel):
    """Immutable agreed pricing snapshot preserved on a BookingRequest."""

    model_config = ConfigDict(frozen=True)

    cgv_original_total_vnd: int
    operator_selling_total_vnd: int
    price_difference_vnd: int
    comparison_status: Literal["CHEAPER", "EQUAL", "MORE_EXPENSIVE"]
    breakdown: QuoteBreakdownSchema


class CustomerContactDTO(BaseModel):
    """Customer contact details."""

    model_config = ConfigDict(frozen=True)

    customer_name: str
    customer_phone: str
    customer_email: str | None = None
    customer_notes: str | None = None


class BookingRequestSnapshotContextDTO(BaseModel):
    """Contextual showtime metadata from the CGV source snapshot."""

    model_config = ConfigDict(frozen=True)

    source_snapshot_id: UUID
    cinema_id: str
    session_id: str
    show_date: str
    retrieved_at: datetime


class CustomerBookingRequestDTO(BaseModel):
    """Customer-safe BookingRequest view. Strictly excludes internal notes, hashes, and audit metadata."""

    model_config = ConfigDict(frozen=True)

    request_id: UUID
    booking_quote_id: UUID
    source_snapshot_id: UUID
    request_status: BookingRequestStatus
    is_payment_confirmed: bool
    agreed_pricing: AgreedPricingDTO
    customer_contact: CustomerContactDTO
    snapshot_context: BookingRequestSnapshotContextDTO | None = None
    operator_public_notes: str | None = None
    cancellation_reason_code: BookingRequestReasonCode | None = None
    cgv_booking_ref: str | None = None
    ticket_delivery_method: TicketDeliveryMethod | None = None
    ticket_delivery_at: datetime | None = None
    created_at: datetime
    payment_requested_at: datetime | None = None
    fulfilled_at: datetime | None = None
    closed_at: datetime | None = None
    updated_at: datetime
    version_id: int


class CustomerBookingRequestCreatedDTO(CustomerBookingRequestDTO):
    """Customer response returned ONLY on initial creation and authorized TTL replay."""

    customer_access_secret: str


class CustomerBookingRequestCreatedApiResponse(BaseModel):
    """Standard API envelope for POST /api/v1/booking-requests."""

    data: CustomerBookingRequestCreatedDTO
    meta: ResponseMeta


class CustomerBookingRequestApiResponse(BaseModel):
    """Standard API envelope for customer GET and cancel endpoints."""

    data: CustomerBookingRequestDTO
    meta: ResponseMeta


class SLAStatusDTO(BaseModel):
    """Multi-stage operational SLA deadlines and overdue indicators."""

    model_config = ConfigDict(frozen=True)

    claim_deadline_at: datetime | None = None
    verification_deadline_at: datetime | None = None
    payment_deadline_at: datetime | None = None
    fulfillment_deadline_at: datetime | None = None
    is_claim_overdue: bool = False
    is_verification_overdue: bool = False
    is_payment_overdue: bool = False
    is_fulfillment_overdue: bool = False
    is_overdue: bool = False


class AdminBookingRequestSummaryDTO(BaseModel):
    """Operator list-view summary with masked customer PII."""

    model_config = ConfigDict(frozen=True)

    request_id: UUID
    booking_quote_id: UUID
    source_snapshot_id: UUID
    request_status: BookingRequestStatus
    is_payment_confirmed: bool
    customer_name: str
    customer_phone_masked: str
    customer_email_masked: str | None = None
    agreed_cgv_original_total_vnd: int
    agreed_operator_selling_total_vnd: int
    price_difference_vnd: int
    comparison_status: Literal["CHEAPER", "EQUAL", "MORE_EXPENSIVE"]
    selected_component_count: int
    total_seat_count: int
    assigned_operator_id: str | None = None
    fulfilling_operator_id: str | None = None
    operator_public_notes: str | None = None
    operator_internal_notes_excerpt: str | None = None
    cancellation_reason_code: BookingRequestReasonCode | None = None
    sla_status: SLAStatusDTO
    snapshot_context: BookingRequestSnapshotContextDTO | None = None
    created_at: datetime
    updated_at: datetime
    claimed_at: datetime | None = None
    payment_requested_at: datetime | None = None
    payment_confirmed_at: datetime | None = None
    fulfilled_at: datetime | None = None
    closed_at: datetime | None = None
    version_id: int


class AdminBookingRequestListData(BaseModel):
    """Paginated admin booking request list payload."""

    model_config = ConfigDict(frozen=True)

    items: list[AdminBookingRequestSummaryDTO]
    pagination: PaginationMeta


class AdminBookingRequestListApiResponse(BaseModel):
    """Response envelope for GET /api/v1/admin/booking-requests."""

    data: AdminBookingRequestListData
    meta: ResponseMeta


class AdminBookingRequestDetailDTO(BaseModel):
    """Complete operator inspection view including unmasked contact, notes, SLAs, and audit trail."""

    model_config = ConfigDict(frozen=True)

    request_id: UUID
    booking_quote_id: UUID
    source_snapshot_id: UUID
    request_status: BookingRequestStatus
    is_payment_confirmed: bool
    customer_contact: CustomerContactDTO
    agreed_pricing: AgreedPricingDTO
    snapshot_context: BookingRequestSnapshotContextDTO | None = None
    assigned_operator_id: str | None = None
    fulfilling_operator_id: str | None = None
    operator_internal_notes: str | None = None
    operator_public_notes: str | None = None
    cancellation_reason_code: BookingRequestReasonCode | None = None
    payment_evidence_ref: str | None = None
    cgv_booking_ref: str | None = None
    cgv_purchase_at: datetime | None = None
    ticket_delivery_method: TicketDeliveryMethod | None = None
    ticket_delivery_recipient: str | None = None
    ticket_delivery_at: datetime | None = None
    delivery_evidence_ref: str | None = None
    sla_status: SLAStatusDTO
    created_at: datetime
    updated_at: datetime
    claimed_at: datetime | None = None
    verification_started_at: datetime | None = None
    verified_at: datetime | None = None
    payment_requested_at: datetime | None = None
    payment_confirmed_at: datetime | None = None
    fulfilled_at: datetime | None = None
    closed_at: datetime | None = None
    version_id: int
    audit_trail: list[dict[str, Any]] = Field(default_factory=list)


class AdminBookingRequestDetailApiResponse(BaseModel):
    """Response envelope for admin detail and status update endpoints."""

    data: AdminBookingRequestDetailDTO
    meta: ResponseMeta
