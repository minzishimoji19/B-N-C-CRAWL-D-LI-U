"""Append-only repository for immutable CGV source snapshots and derived pricing snapshots."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.snapshot import CGVSourceSnapshotRecord, PricingSnapshotRecord
from app.integrations.cgv.normalized_models import (
    NormalizedSeatMap,
    SeatMapDiagnostics,
)
from app.services.pricing.models import (
    FrozenDict,
    PricingDiagnostics,
    PricingModel,
    PricingResult,
)
from app.services.snapshots.models import (
    CGVSourceSnapshot,
    PricingSnapshot,
    SnapshotSourceType,
)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _source_record_to_model(record: CGVSourceSnapshotRecord) -> CGVSourceSnapshot:
    """Convert a CGVSourceSnapshotRecord ORM row into an immutable CGVSourceSnapshot."""
    seatmap = NormalizedSeatMap.model_validate(record.source_payload_json)
    diagnostics = SeatMapDiagnostics.model_validate(record.diagnostics_json)
    return CGVSourceSnapshot(
        snapshot_id=record.id,
        cinema_id=record.cinema_id,
        session_id=record.session_id,
        show_date=record.show_date,
        retrieved_at=_ensure_utc(record.retrieved_at),
        created_at=_ensure_utc(record.created_at),
        seatmap=seatmap,
        diagnostics=diagnostics,
    )


def _pricing_record_to_model(record: PricingSnapshotRecord) -> PricingSnapshot:
    """Convert a PricingSnapshotRecord ORM row into an immutable PricingSnapshot."""
    pricing_result = PricingResult.model_validate(record.pricing_result_json)
    diagnostics = PricingDiagnostics.model_validate(record.diagnostics_json)
    return PricingSnapshot(
        pricing_snapshot_id=record.id,
        source_snapshot_id=record.source_snapshot_id,
        pricing_version=record.pricing_version,
        pricing_model=PricingModel(record.pricing_model),
        currency=record.currency,
        source_type=SnapshotSourceType(record.source_type),
        applied_deltas=FrozenDict(record.applied_deltas_json),
        pricing_calculated_at=_ensure_utc(record.pricing_calculated_at),
        created_at=_ensure_utc(record.created_at),
        pricing_result=pricing_result,
        diagnostics=diagnostics,
    )


class SnapshotRepository:
    """Append-only persistence layer for immutable source and pricing snapshots.

    By design, this repository exposes no update or delete operations: persisted
    snapshots are immutable historical records.
    """

    async def create_source_snapshot(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        session_id: str,
        show_date: str,
        retrieved_at: datetime,
        seatmap: NormalizedSeatMap,
        snapshot_id: UUID | None = None,
        created_at: datetime | None = None,
    ) -> CGVSourceSnapshot:
        """Persist a new immutable CGV source snapshot."""
        now = _ensure_utc(created_at or datetime.now(timezone.utc))
        retrieved_utc = _ensure_utc(retrieved_at)
        record = CGVSourceSnapshotRecord(
            id=snapshot_id or uuid4(),
            cinema_id=str(cinema_id),
            session_id=str(session_id),
            show_date=show_date,
            retrieved_at=retrieved_utc,
            source_payload_json=seatmap.model_dump(mode="json"),
            diagnostics_json=seatmap.diagnostics.model_dump(mode="json"),
            created_at=now,
        )
        session.add(record)
        await session.flush()
        return _source_record_to_model(record)

    async def create_pricing_snapshot(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        pricing_result: PricingResult,
        source_type: SnapshotSourceType,
        pricing_snapshot_id: UUID | None = None,
        created_at: datetime | None = None,
    ) -> PricingSnapshot:
        """Persist a new immutable pricing snapshot derived from a CGV source snapshot."""
        now = _ensure_utc(created_at or datetime.now(timezone.utc))
        record = PricingSnapshotRecord(
            id=pricing_snapshot_id or uuid4(),
            source_snapshot_id=source_snapshot_id,
            pricing_version=pricing_result.pricing_version,
            pricing_model=pricing_result.pricing_model.value,
            currency=pricing_result.currency,
            source_type=source_type.value,
            applied_deltas_json=dict(pricing_result.applied_deltas),
            pricing_result_json=pricing_result.model_dump(mode="json"),
            diagnostics_json=pricing_result.diagnostics.model_dump(mode="json"),
            pricing_calculated_at=_ensure_utc(pricing_result.pricing_calculated_at),
            created_at=now,
        )
        session.add(record)
        await session.flush()
        return _pricing_record_to_model(record)

    async def get_source_snapshot(
        self, session: AsyncSession, source_snapshot_id: UUID
    ) -> CGVSourceSnapshot | None:
        """Retrieve an immutable CGV source snapshot by its UUID."""
        stmt = select(CGVSourceSnapshotRecord).where(
            CGVSourceSnapshotRecord.id == source_snapshot_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _source_record_to_model(record) if record is not None else None

    async def get_latest_source_snapshot_for_showtime(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        session_id: str,
        show_date: str,
    ) -> CGVSourceSnapshot | None:
        """Retrieve the most recently retrieved CGV source snapshot for a showtime."""
        stmt = (
            select(CGVSourceSnapshotRecord)
            .where(
                CGVSourceSnapshotRecord.cinema_id == str(cinema_id),
                CGVSourceSnapshotRecord.session_id == str(session_id),
                CGVSourceSnapshotRecord.show_date == show_date,
            )
            .order_by(
                desc(CGVSourceSnapshotRecord.retrieved_at),
                desc(CGVSourceSnapshotRecord.created_at),
                desc(CGVSourceSnapshotRecord.id),
            )
            .limit(1)
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _source_record_to_model(record) if record is not None else None

    async def get_pricing_snapshot(
        self, session: AsyncSession, pricing_snapshot_id: UUID
    ) -> PricingSnapshot | None:
        """Retrieve a specific immutable pricing snapshot by its UUID."""
        stmt = select(PricingSnapshotRecord).where(
            PricingSnapshotRecord.id == pricing_snapshot_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _pricing_record_to_model(record) if record is not None else None

    async def get_latest_pricing_snapshot(
        self,
        session: AsyncSession,
        source_snapshot_id: UUID,
        *,
        pricing_version: int | None = None,
    ) -> PricingSnapshot | None:
        """Retrieve the latest pricing snapshot for a source snapshot (optionally filtered by version).

        Selection policy when multiple pricing snapshots exist for a source snapshot:
        ordered deterministically by (pricing_calculated_at DESC, created_at DESC, id DESC).
        """
        if pricing_version is not None and (
            isinstance(pricing_version, bool)
            or not isinstance(pricing_version, int)
            or pricing_version < 1
        ):
            raise ValueError(
                f"pricing_version must be a strict positive integer >= 1 (got {pricing_version!r})."
            )

        stmt = select(PricingSnapshotRecord).where(
            PricingSnapshotRecord.source_snapshot_id == source_snapshot_id
        )
        if pricing_version is not None:
            stmt = stmt.where(PricingSnapshotRecord.pricing_version == pricing_version)

        stmt = stmt.order_by(
            desc(PricingSnapshotRecord.pricing_calculated_at),
            desc(PricingSnapshotRecord.created_at),
            desc(PricingSnapshotRecord.id),
        ).limit(1)

        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _pricing_record_to_model(record) if record is not None else None

    async def list_pricing_snapshots(
        self, session: AsyncSession, source_snapshot_id: UUID
    ) -> tuple[PricingSnapshot, ...]:
        """List all historical pricing snapshots for a source snapshot, newest first."""
        stmt = (
            select(PricingSnapshotRecord)
            .where(PricingSnapshotRecord.source_snapshot_id == source_snapshot_id)
            .order_by(
                desc(PricingSnapshotRecord.pricing_calculated_at),
                desc(PricingSnapshotRecord.created_at),
                desc(PricingSnapshotRecord.id),
            )
        )
        result = await session.execute(stmt)
        records = result.scalars().all()
        return tuple(_pricing_record_to_model(rec) for rec in records)
