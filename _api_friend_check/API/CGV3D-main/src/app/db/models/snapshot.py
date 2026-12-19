# noqa: D100, D103
"""SQLAlchemy ORM models for immutable CGV source snapshots and derived pricing snapshots."""

from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.db.models.booking_request import BookingRequestRecord


class CGVSourceSnapshotRecord(Base):
    """Immutable persisted normalized seat-map snapshot retrieved from upstream CGV."""

    __tablename__ = "cgv_source_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    cinema_id: Mapped[str] = mapped_column(String(64), nullable=False)
    session_id: Mapped[str] = mapped_column(String(64), nullable=False)
    show_date: Mapped[str] = mapped_column(String(32), nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    source_payload_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    diagnostics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    pricing_snapshots: Mapped[list["PricingSnapshotRecord"]] = relationship(
        "PricingSnapshotRecord",
        back_populates="source_snapshot",
        passive_deletes=True,
    )
    booking_quotes: Mapped[list["BookingQuoteRecord"]] = relationship(
        "BookingQuoteRecord",
        back_populates="source_snapshot",
        passive_deletes=True,
    )
    booking_requests: Mapped[list["BookingRequestRecord"]] = relationship(
        "BookingRequestRecord",
        back_populates="source_snapshot",
        passive_deletes=True,
    )

    __table_args__ = (
        Index(
            "ix_cgv_source_snapshots_showtime_retrieved",
            "cinema_id",
            "session_id",
            "show_date",
            "retrieved_at",
        ),
        Index("ix_cgv_source_snapshots_retrieved_at", "retrieved_at"),
    )


class PricingSnapshotRecord(Base):
    """Immutable persisted pricing calculation derived from a CGV source snapshot."""

    __tablename__ = "pricing_snapshots"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    source_snapshot_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("cgv_source_snapshots.id", ondelete="RESTRICT"),
        nullable=False,
    )
    pricing_version: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("pricing_configs.pricing_version", ondelete="RESTRICT"),
        nullable=True,
    )
    pricing_model: Mapped[str] = mapped_column(
        String(32), nullable=False, default="CGV_BASELINE"
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="VND")
    source_type: Mapped[str] = mapped_column(String(32), nullable=False)
    applied_deltas_json: Mapped[dict[str, int]] = mapped_column(
        JSONB, nullable=False
    )
    pricing_result_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    diagnostics_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False
    )
    pricing_calculated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    source_snapshot: Mapped[CGVSourceSnapshotRecord] = relationship(
        "CGVSourceSnapshotRecord",
        back_populates="pricing_snapshots",
    )

    __table_args__ = (
        CheckConstraint(
            "pricing_version IS NULL OR pricing_version >= 1",
            name="ck_pricing_snapshots_version_nonneg_or_null",
        ),
        CheckConstraint(
            "pricing_model IN ('DELTA', 'CGV_BASELINE')",
            name="ck_pricing_snapshots_model_valid",
        ),
        CheckConstraint(
            "currency = 'VND'", name="ck_pricing_snapshots_currency_vnd"
        ),
        CheckConstraint(
            "source_type IN ('CGV_FETCH', 'PRICING_REFRESH')",
            name="ck_pricing_snapshots_source_type",
        ),
        Index(
            "ix_pricing_snapshots_source_latest",
            "source_snapshot_id",
            "pricing_calculated_at",
            "created_at",
        ),
        Index(
            "ix_pricing_snapshots_source_version",
            "source_snapshot_id",
            "pricing_version",
        ),
        Index("ix_pricing_snapshots_pricing_version", "pricing_version"),
    )
