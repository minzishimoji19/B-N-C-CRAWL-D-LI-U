"""SQLAlchemy ORM model for global pricing configuration versions."""
# noqa: D100, D103
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class PricingConfigRecord(Base):
    """Persisted global pricing configuration version with single-active invariant."""

    __tablename__ = "pricing_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    pricing_version: Mapped[int] = mapped_column(Integer, nullable=False)
    pricing_model: Mapped[str] = mapped_column(
        String(32), nullable=False, default="DELTA"
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="VND")
    standard_delta_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    vip_delta_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    sweet_box_delta_vnd: Mapped[int] = mapped_column(Integer, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    effective_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        UniqueConstraint("pricing_version", name="uq_pricing_configs_pricing_version"),
        CheckConstraint(
            "pricing_version >= 1", name="ck_pricing_configs_version_positive"
        ),
        CheckConstraint(
            "pricing_model = 'DELTA'", name="ck_pricing_configs_model_delta"
        ),
        CheckConstraint("currency = 'VND'", name="ck_pricing_configs_currency_vnd"),
        Index(
            "ix_pricing_configs_single_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active = true"),
        ),
    )
