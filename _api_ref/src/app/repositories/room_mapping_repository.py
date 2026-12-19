"""Repository for upstream CGV room label mappings (CGVRoomMappingRecord)."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.room import CGVRoomMappingRecord
from app.services.rooms.models import (
    CGVRoomMapping,
    FrozenJsonDict,
    RoomMappingStatus,
    RoomMappingType,
)


def _to_domain(record: CGVRoomMappingRecord) -> CGVRoomMapping:
    return CGVRoomMapping(
        id=record.id,
        cinema_id=record.cinema_id,
        raw_cgv_room_label=record.raw_cgv_room_label,
        normalized_cgv_room_label=record.normalized_cgv_room_label,
        room_id=record.room_id,
        mapping_type=RoomMappingType(record.mapping_type),
        status=RoomMappingStatus(record.status),
        confidence_score=record.confidence_score,
        verified_by=record.verified_by,
        verified_at=record.verified_at,
        notes=record.notes,
        metadata=FrozenJsonDict(record.metadata_json or {}),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class RoomMappingRepository:
    """Data-access layer for upstream CGV room label mappings.

    CRITICAL INVARIANTS:
    - Never commits transactions.
    - Never independently creates database sessions.
    - Never calls external CGV APIs.
    - All queries are cinema-scoped where applicable.
    """

    async def create_mapping(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        raw_cgv_room_label: str,
        normalized_cgv_room_label: str,
        room_id: UUID,
        mapping_type: RoomMappingType = RoomMappingType.EXACT_AUTO,
        status: RoomMappingStatus = RoomMappingStatus.ACTIVE,
        confidence_score: float = 1.0,
        verified_by: str | None = None,
        verified_at: datetime | None = None,
        notes: str | None = None,
        metadata: dict[str, Any] | None = None,
        mapping_id: UUID | None = None,
    ) -> CGVRoomMapping:
        """Persist a new CGV room label mapping."""
        now = datetime.now(timezone.utc)
        record = CGVRoomMappingRecord(
            id=mapping_id or uuid4(),
            cinema_id=cinema_id,
            raw_cgv_room_label=raw_cgv_room_label,
            normalized_cgv_room_label=normalized_cgv_room_label,
            room_id=room_id,
            mapping_type=mapping_type.value,
            status=status.value,
            confidence_score=confidence_score,
            verified_by=verified_by,
            verified_at=verified_at,
            notes=notes,
            metadata_json=dict(metadata) if metadata else {},
            created_at=now,
            updated_at=now,
        )
        session.add(record)
        await session.flush()
        return _to_domain(record)

    async def get_by_id(
        self, session: AsyncSession, mapping_id: UUID
    ) -> CGVRoomMapping | None:
        """Retrieve a mapping by its UUID."""
        stmt = select(CGVRoomMappingRecord).where(
            CGVRoomMappingRecord.id == mapping_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def list_by_cinema(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        status: RoomMappingStatus | None = None,
        mapping_type: RoomMappingType | None = None,
        raw_label_search: str | None = None,
    ) -> list[CGVRoomMapping]:
        """List all mappings belonging to a cinema, with optional status, type, and raw-label filters."""
        stmt = select(CGVRoomMappingRecord).where(
            CGVRoomMappingRecord.cinema_id == cinema_id
        )
        if status is not None:
            stmt = stmt.where(CGVRoomMappingRecord.status == status.value)
        if mapping_type is not None:
            stmt = stmt.where(CGVRoomMappingRecord.mapping_type == mapping_type.value)
        if raw_label_search is not None and raw_label_search.strip():
            escaped = (
                raw_label_search.strip()
                .replace("\\", "\\\\")
                .replace("%", "\\%")
                .replace("_", "\\_")
            )
            stmt = stmt.where(
                CGVRoomMappingRecord.raw_cgv_room_label.ilike(
                    f"%{escaped}%", escape="\\"
                )
            )
        stmt = stmt.order_by(
            CGVRoomMappingRecord.normalized_cgv_room_label.asc(),
            CGVRoomMappingRecord.created_at.asc(),
        )
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def lock_for_update(
        self, session: AsyncSession, mapping_id: UUID
    ) -> CGVRoomMapping | None:
        """Acquire a pessimistic row lock (SELECT ... FOR UPDATE) on a room mapping."""
        stmt = (
            select(CGVRoomMappingRecord)
            .where(CGVRoomMappingRecord.id == mapping_id)
            .with_for_update()
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def find_by_raw_label(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        raw_label: str,
        status: RoomMappingStatus | None = None,
    ) -> list[CGVRoomMapping]:
        """Find mappings matching an exact raw CGV room label within a specific cinema."""
        stmt = select(CGVRoomMappingRecord).where(
            CGVRoomMappingRecord.cinema_id == cinema_id,
            CGVRoomMappingRecord.raw_cgv_room_label == raw_label,
        )
        if status is not None:
            stmt = stmt.where(CGVRoomMappingRecord.status == status.value)
        stmt = stmt.order_by(CGVRoomMappingRecord.created_at.asc())
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def find_by_normalized_label(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        normalized_label: str,
        status: RoomMappingStatus | None = None,
    ) -> list[CGVRoomMapping]:
        """Find mappings matching a normalized room label within a specific cinema."""
        stmt = select(CGVRoomMappingRecord).where(
            CGVRoomMappingRecord.cinema_id == cinema_id,
            CGVRoomMappingRecord.normalized_cgv_room_label == normalized_label,
        )
        if status is not None:
            stmt = stmt.where(CGVRoomMappingRecord.status == status.value)
        stmt = stmt.order_by(CGVRoomMappingRecord.created_at.asc())
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def find_active_by_normalized_label(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        normalized_label: str,
    ) -> list[CGVRoomMapping]:
        """Find active mappings matching a normalized room label in a specific cinema.

        Because the partial unique index uq_cgv_room_mappings_active_label enforces at most
        one ACTIVE row per (cinema_id, normalized_cgv_room_label), this list contains
        at most 1 element under normal database integrity.
        """
        stmt = (
            select(CGVRoomMappingRecord)
            .where(
                CGVRoomMappingRecord.cinema_id == cinema_id,
                CGVRoomMappingRecord.normalized_cgv_room_label == normalized_label,
                CGVRoomMappingRecord.status == RoomMappingStatus.ACTIVE.value,
            )
            .order_by(CGVRoomMappingRecord.created_at.asc())
        )
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def get_active_by_normalized_label(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        normalized_label: str,
    ) -> CGVRoomMapping | None:
        """Retrieve the single active mapping for a normalized label in a cinema, if one exists."""
        stmt = select(CGVRoomMappingRecord).where(
            CGVRoomMappingRecord.cinema_id == cinema_id,
            CGVRoomMappingRecord.normalized_cgv_room_label == normalized_label,
            CGVRoomMappingRecord.status == RoomMappingStatus.ACTIVE.value,
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def find_by_room_id(
        self, session: AsyncSession, *, room_id: UUID
    ) -> list[CGVRoomMapping]:
        """Find all mappings pointing to a specific physical room ID."""
        stmt = (
            select(CGVRoomMappingRecord)
            .where(CGVRoomMappingRecord.room_id == room_id)
            .order_by(CGVRoomMappingRecord.created_at.asc())
        )
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def deprecate_mapping(
        self,
        session: AsyncSession,
        *,
        mapping_id: UUID,
        notes: str | None = None,
    ) -> CGVRoomMapping | None:
        """Deprecate an active or conflicting mapping. Does not mutate snapshots."""
        stmt = select(CGVRoomMappingRecord).where(
            CGVRoomMappingRecord.id == mapping_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        record.status = RoomMappingStatus.DEPRECATED.value
        if notes is not None:
            record.notes = notes
        record.updated_at = datetime.now(timezone.utc)
        await session.flush()
        return _to_domain(record)

    async def update_status(
        self,
        session: AsyncSession,
        *,
        mapping_id: UUID,
        status: RoomMappingStatus,
        room_id: UUID | None = None,
        mapping_type: RoomMappingType | None = None,
        confidence_score: float | None = None,
        notes: str | None = None,
        verified_by: str | None = None,
        verified_at: datetime | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CGVRoomMapping | None:
        """Update operational status, room binding, type, and audit details of an existing mapping."""
        stmt = select(CGVRoomMappingRecord).where(
            CGVRoomMappingRecord.id == mapping_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        record.status = status.value
        if room_id is not None:
            record.room_id = room_id
        if mapping_type is not None:
            record.mapping_type = mapping_type.value
        if confidence_score is not None:
            record.confidence_score = confidence_score
        if notes is not None:
            record.notes = notes
        if verified_by is not None:
            record.verified_by = verified_by
        if verified_at is not None:
            record.verified_at = verified_at
        if metadata is not None:
            record.metadata_json = dict(metadata)
        record.updated_at = datetime.now(timezone.utc)
        await session.flush()
        return _to_domain(record)
