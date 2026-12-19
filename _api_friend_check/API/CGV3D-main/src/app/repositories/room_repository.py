"""Repository for physical cinema rooms (CinemaRoomRecord)."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.room import CinemaRoomRecord
from app.services.rooms.models import CinemaRoom, FrozenJsonDict, ScreenType


def _to_domain(record: CinemaRoomRecord) -> CinemaRoom:
    return CinemaRoom(
        id=record.id,
        cinema_id=record.cinema_id,
        room_code=record.room_code,
        display_name=record.display_name,
        cgv_room_label=record.cgv_room_label,
        screen_type=ScreenType(record.screen_type),
        total_physical_seats=record.total_physical_seats,
        is_active=record.is_active,
        metadata=FrozenJsonDict(record.metadata_json or {}),
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


class RoomRepository:
    """Data-access layer for physical cinema rooms."""

    async def create_room(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        room_code: str,
        display_name: str,
        cgv_room_label: str,
        screen_type: ScreenType = ScreenType.STANDARD,
        total_physical_seats: int | None = None,
        is_active: bool = True,
        metadata: dict[str, Any] | None = None,
        room_id: UUID | None = None,
    ) -> CinemaRoom:
        """Persist a new cinema room record."""
        now = datetime.now(timezone.utc)
        record = CinemaRoomRecord(
            id=room_id or uuid4(),
            cinema_id=cinema_id,
            room_code=room_code,
            display_name=display_name,
            cgv_room_label=cgv_room_label,
            screen_type=screen_type.value,
            total_physical_seats=total_physical_seats,
            is_active=is_active,
            metadata_json=dict(metadata) if metadata else {},
            created_at=now,
            updated_at=now,
        )
        session.add(record)
        await session.flush()
        return _to_domain(record)

    async def get_by_id(
        self, session: AsyncSession, room_id: UUID
    ) -> CinemaRoom | None:
        """Retrieve a cinema room by its UUID."""
        stmt = select(CinemaRoomRecord).where(CinemaRoomRecord.id == room_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def get_by_cinema_and_room_code(
        self, session: AsyncSession, *, cinema_id: str, room_code: str
    ) -> CinemaRoom | None:
        """Retrieve a cinema room by its stable (cinema_id, room_code) identity."""
        stmt = select(CinemaRoomRecord).where(
            CinemaRoomRecord.cinema_id == cinema_id,
            CinemaRoomRecord.room_code == room_code,
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def list_by_cinema(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        active_only: bool = False,
    ) -> list[CinemaRoom]:
        """List all rooms belonging to a cinema."""
        stmt = select(CinemaRoomRecord).where(CinemaRoomRecord.cinema_id == cinema_id)
        if active_only:
            stmt = stmt.where(CinemaRoomRecord.is_active.is_(True))
        stmt = stmt.order_by(CinemaRoomRecord.room_code.asc())
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def exists(self, session: AsyncSession, room_id: UUID) -> bool:
        """Check whether a cinema room exists."""
        stmt = select(CinemaRoomRecord.id).where(CinemaRoomRecord.id == room_id)
        result = await session.execute(stmt)
        return result.scalar_one_or_none() is not None

    async def update_room(
        self,
        session: AsyncSession,
        room_id: UUID,
        *,
        display_name: str | None = None,
        cgv_room_label: str | None = None,
        screen_type: ScreenType | None = None,
        total_physical_seats: int | None = None,
        is_active: bool | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> CinemaRoom | None:
        """Update permitted metadata fields on an existing cinema room."""
        stmt = select(CinemaRoomRecord).where(CinemaRoomRecord.id == room_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        if display_name is not None:
            record.display_name = display_name
        if cgv_room_label is not None:
            record.cgv_room_label = cgv_room_label
        if screen_type is not None:
            record.screen_type = screen_type.value
        if total_physical_seats is not None:
            record.total_physical_seats = total_physical_seats
        if is_active is not None:
            record.is_active = is_active
        if metadata is not None:
            record.metadata_json = dict(metadata)
        record.updated_at = datetime.now(timezone.utc)

        await session.flush()
        return _to_domain(record)

    async def lock_for_update(
        self, session: AsyncSession, room_id: UUID
    ) -> CinemaRoom | None:
        """Acquire a pessimistic row lock (SELECT ... FOR UPDATE) on a cinema room."""
        stmt = (
            select(CinemaRoomRecord)
            .where(CinemaRoomRecord.id == room_id)
            .with_for_update()
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def lock_for_share(
        self, session: AsyncSession, room_id: UUID
    ) -> CinemaRoom | None:
        """Acquire a shared row lock (SELECT ... FOR SHARE) on a cinema room."""
        stmt = (
            select(CinemaRoomRecord)
            .where(CinemaRoomRecord.id == room_id)
            .with_for_update(read=True)
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None
