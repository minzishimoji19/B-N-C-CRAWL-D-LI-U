"""Repository for persisted snapshot room resolution contexts (SnapshotRoomContextRecord)."""

from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.clock import get_db_clock_timestamp
from app.db.models.room import SnapshotRoomContextRecord
from app.services.rooms.models import (
    FrozenJsonDict,
    RoomResolutionStatus,
    SnapshotRoomContext,
)


def _to_domain(record: SnapshotRoomContextRecord) -> SnapshotRoomContext:
    return SnapshotRoomContext(
        id=record.id,
        source_snapshot_id=record.source_snapshot_id,
        cinema_id=record.cinema_id,
        session_id=record.session_id,
        show_date=record.show_date,
        cgv_room_label=record.cgv_room_label,
        resolved_room_id=record.resolved_room_id,
        resolved_model_version_id=record.resolved_model_version_id,
        publication_id=record.publication_id,
        resolution_status=RoomResolutionStatus(record.resolution_status),
        metadata=FrozenJsonDict(record.metadata_json or {}),
        created_at=record.created_at,
    )


class SnapshotRoomContextRepository:
    """Data-access layer for SnapshotRoomContextRecord."""

    async def create_context(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        cinema_id: str,
        session_id: str,
        show_date: str,
        resolution_status: RoomResolutionStatus,
        cgv_room_label: str | None = None,
        resolved_room_id: UUID | None = None,
        resolved_model_version_id: UUID | None = None,
        publication_id: UUID | None = None,
        metadata: dict[str, Any] | None = None,
        created_at: datetime | None = None,
        context_id: UUID | None = None,
    ) -> SnapshotRoomContext:
        """Persist an immutable snapshot room resolution context."""
        binding_ts = (
            created_at
            if created_at is not None
            else await get_db_clock_timestamp(session)
        )
        record = SnapshotRoomContextRecord(
            id=context_id or uuid4(),
            source_snapshot_id=source_snapshot_id,
            cinema_id=cinema_id,
            session_id=session_id,
            show_date=show_date,
            cgv_room_label=cgv_room_label,
            resolved_room_id=resolved_room_id,
            resolved_model_version_id=resolved_model_version_id,
            publication_id=publication_id,
            resolution_status=resolution_status.value,
            metadata_json=dict(metadata) if metadata is not None else {},
            created_at=binding_ts,
        )
        session.add(record)
        await session.flush()
        return _to_domain(record)

    async def get_by_source_snapshot_id(
        self, session: AsyncSession, source_snapshot_id: UUID
    ) -> SnapshotRoomContext | None:
        """Retrieve the room resolution context for a given source snapshot."""
        stmt = select(SnapshotRoomContextRecord).where(
            SnapshotRoomContextRecord.source_snapshot_id == source_snapshot_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def get_by_id(
        self, session: AsyncSession, context_id: UUID
    ) -> SnapshotRoomContext | None:
        """Retrieve a snapshot room context by its UUID."""
        stmt = select(SnapshotRoomContextRecord).where(
            SnapshotRoomContextRecord.id == context_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def list_by_resolved_room(
        self, session: AsyncSession, resolved_room_id: UUID, *, limit: int = 100
    ) -> list[SnapshotRoomContext]:
        """List historical snapshot contexts resolved to a specific physical room."""
        stmt = (
            select(SnapshotRoomContextRecord)
            .where(SnapshotRoomContextRecord.resolved_room_id == resolved_room_id)
            .order_by(desc(SnapshotRoomContextRecord.created_at))
            .limit(limit)
        )
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]
