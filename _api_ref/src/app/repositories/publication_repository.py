"""Repository for room model publication records (RoomModelPublicationRecord)."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import desc, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.room import RoomModelPublicationRecord
from app.services.rooms.models import FrozenJsonDict, RoomModelPublication


def _to_domain(record: RoomModelPublicationRecord) -> RoomModelPublication:
    return RoomModelPublication(
        id=record.id,
        room_id=record.room_id,
        model_version_id=record.model_version_id,
        is_current=record.is_current,
        published_by=record.published_by,
        publication_reason=record.publication_reason,
        validation_summary=FrozenJsonDict(record.validation_summary_json or {}),
        effective_from=record.effective_from,
        effective_to=record.effective_to,
        created_at=record.created_at,
    )


class PublicationRepository:
    """Data-access layer for RoomModelPublicationRecord."""

    async def create_publication(
        self,
        session: AsyncSession,
        *,
        room_id: UUID,
        model_version_id: UUID,
        published_by: str,
        publication_reason: str,
        validation_summary: dict[str, Any],
        effective_from: datetime | None = None,
        is_current: bool = True,
        effective_to: datetime | None = None,
        publication_id: UUID | None = None,
    ) -> RoomModelPublication:
        """Insert a new publication record."""
        now = datetime.now(timezone.utc)
        eff_from = effective_from or now
        record = RoomModelPublicationRecord(
            id=publication_id or uuid4(),
            room_id=room_id,
            model_version_id=model_version_id,
            is_current=is_current,
            published_by=published_by,
            publication_reason=publication_reason,
            validation_summary_json=dict(validation_summary),
            effective_from=eff_from,
            effective_to=effective_to,
            created_at=now,
        )
        session.add(record)
        await session.flush()
        return _to_domain(record)

    async def get_by_id(
        self, session: AsyncSession, publication_id: UUID
    ) -> RoomModelPublication | None:
        """Retrieve a publication record by its UUID."""
        stmt = select(RoomModelPublicationRecord).where(
            RoomModelPublicationRecord.id == publication_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def get_current_for_room(
        self, session: AsyncSession, room_id: UUID
    ) -> RoomModelPublication | None:
        """Retrieve the single currently active publication for a room, or None if 2D fallback."""
        stmt = select(RoomModelPublicationRecord).where(
            RoomModelPublicationRecord.room_id == room_id,
            RoomModelPublicationRecord.is_current.is_(True),
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def list_history_for_room(
        self, session: AsyncSession, room_id: UUID
    ) -> list[RoomModelPublication]:
        """List all publication records (current and historical) for a room, newest first."""
        stmt = (
            select(RoomModelPublicationRecord)
            .where(RoomModelPublicationRecord.room_id == room_id)
            .order_by(
                desc(RoomModelPublicationRecord.effective_from),
                desc(RoomModelPublicationRecord.created_at),
            )
        )
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def expire_current_for_room(
        self, session: AsyncSession, room_id: UUID, *, effective_to: datetime | None = None
    ) -> int:
        """Expire any currently active publication for a room. Returns rows updated."""
        ts = effective_to or datetime.now(timezone.utc)
        stmt = (
            update(RoomModelPublicationRecord)
            .where(
                RoomModelPublicationRecord.room_id == room_id,
                RoomModelPublicationRecord.is_current.is_(True),
            )
            .values(is_current=False, effective_to=ts)
        )
        result = await session.execute(stmt)
        await session.flush()
        return int(result.rowcount or 0)
