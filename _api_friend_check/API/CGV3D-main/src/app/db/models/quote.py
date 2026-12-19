# noqa: D100, D103
"""SQLAlchemy ORM model for mutable operator-negotiated booking quotes."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.booking_request import BookingRequestRecord
    from app.db.models.snapshot import CGVSourceSnapshotRecord


class BookingQuoteRecord(Base):
    """Persisted operator-negotiated booking quote bound to a CGV source snapshot."""

    __tablename__ = "booking_quotes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cgv_source_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    customer_token_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    quote_breakdown_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    cgv_original_total_vnd: Mapped[int] = mapped_column(
        BigInteger, nullable=False
    )
    operator_selling_total_vnd: Mapped[int | None] = mapped_column(
        BigInteger, nullable=True
    )
    price_difference_vnd: Mapped[int | None] = mapped_column(
        BigInteger,
        Computed(
            "operator_selling_total_vnd - cgv_original_total_vnd", persisted=True
        ),
        nullable=True,
    )
    comparison_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="UNQUOTED"
    )
    quote_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DRAFT"
    )
    version_id: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    audit_trail_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    operator_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    operator_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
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
    expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    source_snapshot: Mapped["CGVSourceSnapshotRecord"] = relationship(
        "CGVSourceSnapshotRecord",
        back_populates="booking_quotes",
    )
    booking_request: Mapped["BookingRequestRecord | None"] = relationship(
        "BookingRequestRecord",
        back_populates="booking_quote",
        uselist=False,
        passive_deletes=True,
    )

    __table_args__ = (
        CheckConstraint(
            "cgv_original_total_vnd >= 0",
            name="ck_booking_quotes_cgv_original_nonneg",
        ),
        CheckConstraint(
            "operator_selling_total_vnd IS NULL OR operator_selling_total_vnd >= 0",
            name="ck_booking_quotes_selling_nonneg",
        ),
        CheckConstraint(
            "quote_status IN ('DRAFT', 'OFFERED', 'ACCEPTED', 'EXPIRED', 'CANCELLED')",
            name="ck_booking_quotes_status",
        ),
        CheckConstraint(
            """(
                (operator_selling_total_vnd IS NULL AND comparison_status = 'UNQUOTED' AND price_difference_vnd IS NULL)
                OR
                (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd < cgv_original_total_vnd AND comparison_status = 'CHEAPER' AND price_difference_vnd < 0)
                OR
                (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd = cgv_original_total_vnd AND comparison_status = 'EQUAL' AND price_difference_vnd = 0)
                OR
                (operator_selling_total_vnd IS NOT NULL AND operator_selling_total_vnd > cgv_original_total_vnd AND comparison_status = 'MORE_EXPENSIVE' AND price_difference_vnd > 0)
            )""",
            name="ck_booking_quotes_status_consistency",
        ),
        Index("ix_booking_quotes_snapshot_id", "source_snapshot_id"),
        Index("ix_booking_quotes_token_hash", "customer_token_hash"),
        Index("ix_booking_quotes_status_expires", "quote_status", "expires_at"),
    )
