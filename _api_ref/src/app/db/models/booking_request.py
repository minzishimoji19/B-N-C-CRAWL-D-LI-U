# noqa: D100, D103
"""SQLAlchemy ORM models for Booking Requests and Idempotency Records."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.quote import BookingQuoteRecord
    from app.db.models.snapshot import CGVSourceSnapshotRecord


class BookingRequestRecord(Base):
    """Persisted customer booking request created from an accepted operator quote."""

    __tablename__ = "booking_requests"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    booking_quote_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("booking_quotes.id", ondelete="RESTRICT"),
        unique=True,
        nullable=False,
    )
    source_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cgv_source_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    request_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="PENDING_REVIEW"
    )
    customer_name: Mapped[str] = mapped_column(String(128), nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(32), nullable=False)
    customer_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    customer_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    customer_request_secret_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    customer_access_secret_hash: Mapped[str] = mapped_column(
        String(64), nullable=False
    )
    assigned_operator_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    fulfilling_operator_id: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    operator_internal_notes: Mapped[str | None] = mapped_column(
        Text, nullable=True
    )
    operator_public_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    cancellation_reason_code: Mapped[str | None] = mapped_column(
        String(64), nullable=True
    )
    rejection_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    rejection_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    payment_evidence_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    cgv_booking_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    ticket_delivery_method: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    ticket_delivery_recipient: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    delivery_evidence_ref: Mapped[str | None] = mapped_column(
        String(255), nullable=True
    )
    agreed_cgv_original_total_vnd: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    agreed_operator_selling_total_vnd: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    agreed_comparison_status: Mapped[str | None] = mapped_column(
        String(32), nullable=True
    )
    agreed_breakdown_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    audit_trail_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    version_id: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
    claim_deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    verification_deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    payment_deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fulfillment_deadline_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    claimed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    verification_started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    availability_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    payment_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    payment_confirmed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cgv_purchase_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    ticket_delivery_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fulfilled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    booking_quote: Mapped["BookingQuoteRecord"] = relationship(
        "BookingQuoteRecord",
        back_populates="booking_request",
    )
    source_snapshot: Mapped["CGVSourceSnapshotRecord"] = relationship(
        "CGVSourceSnapshotRecord",
        back_populates="booking_requests",
    )

    __table_args__ = (
        CheckConstraint(
            "request_status IN ("
            "'PENDING_REVIEW', "
            "'UNDER_VERIFICATION', "
            "'AVAILABILITY_CONFIRMED', "
            "'AWAITING_CUSTOMER_PAYMENT', "
            "'FULFILLED', "
            "'REJECTED_UNAVAILABLE', "
            "'REJECTED_PRICE_CHANGED', "
            "'CANCELLED_CUSTOMER', "
            "'CANCELLED_OPERATOR'"
            ")",
            name="ck_booking_requests_status_valid",
        ),
        CheckConstraint(
            "agreed_cgv_original_total_vnd >= 0",
            name="ck_booking_requests_agreed_cgv_nonneg",
        ),
        CheckConstraint(
            "agreed_operator_selling_total_vnd >= 0",
            name="ck_booking_requests_agreed_selling_nonneg",
        ),
        CheckConstraint(
            "agreed_comparison_status IS NULL OR agreed_comparison_status IN "
            "('CHEAPER', 'EQUAL', 'MORE_EXPENSIVE')",
            name="ck_booking_requests_agreed_comparison_valid",
        ),
        CheckConstraint(
            "cancellation_reason_code IS NULL OR cancellation_reason_code IN ("
            "'CUSTOMER_WITHDRAWAL', "
            "'SEATS_UNAVAILABLE_CGV', "
            "'CGV_PRICE_DISCREPANCY', "
            "'CUSTOMER_UNREACHABLE', "
            "'PAYMENT_UNVERIFIED', "
            "'OPERATOR_SLA_TIMEOUT'"
            ")",
            name="ck_booking_requests_reason_code_valid",
        ),
        CheckConstraint(
            "ticket_delivery_method IS NULL OR ticket_delivery_method IN ("
            "'ZALO', 'SMS', 'EMAIL', 'DIRECT_DOWNLOAD', 'PHONE_CALL'"
            ")",
            name="ck_booking_requests_ticket_delivery_method_valid",
        ),
        CheckConstraint(
            "request_status != 'FULFILLED' OR ("
            "cgv_booking_ref IS NOT NULL AND "
            "cgv_purchase_at IS NOT NULL AND "
            "fulfilling_operator_id IS NOT NULL AND "
            "ticket_delivery_at IS NOT NULL AND "
            "ticket_delivery_method IS NOT NULL"
            ")",
            name="ck_booking_requests_fulfilled_has_evidence",
        ),
        CheckConstraint(
            "claimed_at IS NULL OR assigned_operator_id IS NOT NULL",
            name="ck_booking_requests_claimed_has_operator",
        ),
        CheckConstraint(
            "payment_confirmed_at IS NULL OR availability_confirmed_at IS NOT NULL",
            name="ck_booking_requests_payment_confirmed",
        ),
        CheckConstraint(
            "closed_at IS NULL OR request_status IN ("
            "'FULFILLED', "
            "'REJECTED_UNAVAILABLE', "
            "'REJECTED_PRICE_CHANGED', "
            "'CANCELLED_CUSTOMER', "
            "'CANCELLED_OPERATOR'"
            ")",
            name="ck_booking_requests_closed_terminal",
        ),
        Index("ix_booking_requests_booking_quote_id", "booking_quote_id", unique=True),
        Index("ix_booking_requests_source_snapshot_id", "source_snapshot_id"),
        Index(
            "ix_booking_requests_customer_request_secret_hash",
            "customer_request_secret_hash",
        ),
        Index(
            "ix_booking_requests_customer_access_secret_hash",
            "customer_access_secret_hash",
        ),
        Index("ix_booking_requests_customer_phone", "customer_phone"),
        Index(
            "ix_booking_requests_status_created",
            "request_status",
            "created_at",
        ),
        Index(
            "ix_booking_requests_assigned_operator",
            "assigned_operator_id",
            "request_status",
        ),
        Index(
            "ix_booking_requests_fulfilling_operator",
            "fulfilling_operator_id",
        ),
        Index(
            "ix_booking_requests_claim_deadline",
            "claim_deadline_at",
            "request_status",
        ),
        Index(
            "ix_booking_requests_payment_deadline",
            "payment_deadline_at",
            "request_status",
        ),
        Index(
            "ix_booking_requests_fulfillment_deadline",
            "fulfillment_deadline_at",
            "request_status",
        ),
    )


class IdempotencyRecord(Base):
    """Persisted record for cryptographic idempotency isolation and safe retries."""

    __tablename__ = "idempotency_records"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    request_fingerprint: Mapped[str] = mapped_column(
        String(64), nullable=False, unique=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    endpoint: Mapped[str] = mapped_column(String(255), nullable=False)
    booking_quote_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("booking_quotes.id", ondelete="CASCADE"),
        nullable=False,
    )
    booking_request_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("booking_requests.id", ondelete="SET NULL"),
        nullable=True,
    )
    response_status_code: Mapped[int] = mapped_column(Integer, nullable=False)
    encrypted_response_payload: Mapped[bytes] = mapped_column(
        LargeBinary, nullable=False
    )
    encryption_nonce: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    auth_tag: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    key_derivation_salt: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False
    )

    booking_quote: Mapped["BookingQuoteRecord"] = relationship(
        "BookingQuoteRecord",
    )
    booking_request: Mapped["BookingRequestRecord | None"] = relationship(
        "BookingRequestRecord",
    )

    __table_args__ = (
        Index(
            "ix_idempotency_records_fingerprint",
            "request_fingerprint",
            unique=True,
        ),
        Index(
            "ix_idempotency_records_quote_key",
            "booking_quote_id",
            "idempotency_key",
        ),
        Index(
            "ix_idempotency_records_endpoint_key",
            "endpoint",
            "idempotency_key",
        ),
        Index("ix_idempotency_records_expires_at", "expires_at"),
        Index("ix_idempotency_records_booking_request_id", "booking_request_id"),
    )
