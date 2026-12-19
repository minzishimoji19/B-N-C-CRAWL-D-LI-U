"""Transactional repository for the global pricing configuration."""

from datetime import datetime, timezone

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.pricing import PricingConfigRecord
from app.services.pricing.models import PricingConfig, PricingModel


def _record_to_config(record: PricingConfigRecord) -> PricingConfig:
    """Convert an ORM PricingConfigRecord into an immutable PricingConfig snapshot."""
    return PricingConfig(
        pricing_version=record.pricing_version,
        pricing_model=PricingModel(record.pricing_model),
        currency=record.currency,
        standard_delta_vnd=record.standard_delta_vnd,
        vip_delta_vnd=record.vip_delta_vnd,
        sweet_box_delta_vnd=record.sweet_box_delta_vnd,
        effective_at=record.effective_at,
        is_active=record.is_active,
        description=record.description,
    )


class PricingConfigRepository:
    """Manages persistence of global pricing configuration versions."""

    async def get_active_config(self, session: AsyncSession) -> PricingConfig | None:
        """Return the single active global PricingConfig snapshot, or None if unseeded."""
        stmt = select(PricingConfigRecord).where(
            PricingConfigRecord.is_active.is_(True)
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _record_to_config(record) if record is not None else None

    async def get_config_by_version(
        self, session: AsyncSession, pricing_version: int
    ) -> PricingConfig | None:
        """Retrieve a specific historical or active PricingConfig version."""
        if (
            isinstance(pricing_version, bool)
            or not isinstance(pricing_version, int)
            or pricing_version < 1
        ):
            raise ValueError(
                f"pricing_version must be a positive integer >= 1 (got {pricing_version!r})."
            )
        stmt = select(PricingConfigRecord).where(
            PricingConfigRecord.pricing_version == pricing_version
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _record_to_config(record) if record is not None else None

    async def set_active_config(
        self,
        session: AsyncSession,
        *,
        standard_delta_vnd: int,
        vip_delta_vnd: int,
        sweet_box_delta_vnd: int,
        description: str | None = None,
        effective_at: datetime | None = None,
    ) -> PricingConfig:
        """Atomically deactivate the previous config and insert a new active global version."""
        now = effective_at or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        # Pre-validate delta types and constraints via PricingConfig before DB mutation
        _ = PricingConfig(
            pricing_version=1,
            standard_delta_vnd=standard_delta_vnd,
            vip_delta_vnd=vip_delta_vnd,
            sweet_box_delta_vnd=sweet_box_delta_vnd,
            effective_at=now,
            is_active=True,
            description=description,
        )

        # Lock active configuration row (if any) to serialize concurrent updates
        lock_stmt = (
            select(PricingConfigRecord)
            .where(PricingConfigRecord.is_active.is_(True))
            .with_for_update()
        )
        await session.execute(lock_stmt)

        # Deactivate existing active row(s) and flush before inserting the new active row
        await session.execute(
            update(PricingConfigRecord)
            .where(PricingConfigRecord.is_active.is_(True))
            .values(is_active=False)
        )
        await session.flush()

        max_ver_result = await session.execute(
            select(func.max(PricingConfigRecord.pricing_version))
        )
        current_max = max_ver_result.scalar_one_or_none() or 0
        next_version = int(current_max) + 1

        new_record = PricingConfigRecord(
            pricing_version=next_version,
            pricing_model=PricingModel.DELTA.value,
            currency="VND",
            standard_delta_vnd=standard_delta_vnd,
            vip_delta_vnd=vip_delta_vnd,
            sweet_box_delta_vnd=sweet_box_delta_vnd,
            is_active=True,
            description=description,
            effective_at=now,
            created_at=now,
        )
        session.add(new_record)
        await session.flush()

        return _record_to_config(new_record)
