"""Repository for spatial 3D seat anchors (RoomSeatAnchorRecord)."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.room import RoomSeatAnchorRecord
from app.services.rooms.models import FrozenJsonDict, RoomSeatAnchor, SeatTypeHint


def _to_domain(record: RoomSeatAnchorRecord) -> RoomSeatAnchor:
    return RoomSeatAnchor(
        id=record.id,
        model_version_id=record.model_version_id,
        anchor_key=record.anchor_key,
        row_label=record.row_label,
        seat_label=record.seat_label,
        position_x=record.position_x,
        position_y=record.position_y,
        position_z=record.position_z,
        rotation_quaternion_x=record.rotation_quaternion_x,
        rotation_quaternion_y=record.rotation_quaternion_y,
        rotation_quaternion_z=record.rotation_quaternion_z,
        rotation_quaternion_w=record.rotation_quaternion_w,
        seat_type_hint=SeatTypeHint(record.seat_type_hint),
        is_active=record.is_active,
        metadata=FrozenJsonDict(record.metadata_json) if record.metadata_json is not None else None,
        created_at=record.created_at,
    )


class SeatAnchorRepository:
    """Data-access layer for RoomSeatAnchorRecord."""

    async def create_anchor(
        self,
        session: AsyncSession,
        *,
        model_version_id: UUID,
        anchor_key: str,
        row_label: str,
        seat_label: str,
        position_x: float,
        position_y: float,
        position_z: float,
        rotation_quaternion_x: float = 0.0,
        rotation_quaternion_y: float = 0.0,
        rotation_quaternion_z: float = 0.0,
        rotation_quaternion_w: float = 1.0,
        seat_type_hint: SeatTypeHint = SeatTypeHint.STANDARD,
        is_active: bool = True,
        metadata: dict[str, Any] | None = None,
        anchor_id: UUID | None = None,
    ) -> RoomSeatAnchor:
        """Persist a single 3D seat anchor."""
        record = RoomSeatAnchorRecord(
            id=anchor_id or uuid4(),
            model_version_id=model_version_id,
            anchor_key=anchor_key,
            row_label=row_label,
            seat_label=seat_label,
            position_x=position_x,
            position_y=position_y,
            position_z=position_z,
            rotation_quaternion_x=rotation_quaternion_x,
            rotation_quaternion_y=rotation_quaternion_y,
            rotation_quaternion_z=rotation_quaternion_z,
            rotation_quaternion_w=rotation_quaternion_w,
            seat_type_hint=seat_type_hint.value,
            is_active=is_active,
            metadata_json=dict(metadata) if metadata is not None else None,
            created_at=datetime.now(timezone.utc),
        )
        session.add(record)
        await session.flush()
        return _to_domain(record)

    async def get_by_id(
        self, session: AsyncSession, anchor_id: UUID
    ) -> RoomSeatAnchor | None:
        """Retrieve a seat anchor by its UUID."""
        stmt = select(RoomSeatAnchorRecord).where(RoomSeatAnchorRecord.id == anchor_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def list_by_model_version(
        self,
        session: AsyncSession,
        model_version_id: UUID,
        *,
        active_only: bool = False,
    ) -> list[RoomSeatAnchor]:
        """List all seat anchors for a given model version."""
        stmt = select(RoomSeatAnchorRecord).where(
            RoomSeatAnchorRecord.model_version_id == model_version_id
        )
        if active_only:
            stmt = stmt.where(RoomSeatAnchorRecord.is_active.is_(True))
        stmt = stmt.order_by(
            RoomSeatAnchorRecord.row_label.asc(),
            RoomSeatAnchorRecord.seat_label.asc(),
        )
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def update_anchor(
        self,
        session: AsyncSession,
        anchor_id: UUID,
        *,
        position_x: float | None = None,
        position_y: float | None = None,
        position_z: float | None = None,
        rotation_quaternion_x: float | None = None,
        rotation_quaternion_y: float | None = None,
        rotation_quaternion_z: float | None = None,
        rotation_quaternion_w: float | None = None,
        seat_type_hint: SeatTypeHint | None = None,
        is_active: bool | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> RoomSeatAnchor | None:
        """Update spatial transform or metadata on an anchor."""
        stmt = select(RoomSeatAnchorRecord).where(RoomSeatAnchorRecord.id == anchor_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        if position_x is not None:
            record.position_x = position_x
        if position_y is not None:
            record.position_y = position_y
        if position_z is not None:
            record.position_z = position_z
        if rotation_quaternion_x is not None:
            record.rotation_quaternion_x = rotation_quaternion_x
        if rotation_quaternion_y is not None:
            record.rotation_quaternion_y = rotation_quaternion_y
        if rotation_quaternion_z is not None:
            record.rotation_quaternion_z = rotation_quaternion_z
        if rotation_quaternion_w is not None:
            record.rotation_quaternion_w = rotation_quaternion_w
        if seat_type_hint is not None:
            record.seat_type_hint = seat_type_hint.value
        if is_active is not None:
            record.is_active = is_active
        if metadata is not None:
            record.metadata_json = dict(metadata)

        await session.flush()
        return _to_domain(record)

    async def delete_anchor(self, session: AsyncSession, anchor_id: UUID) -> bool:
        """Delete a seat anchor by its UUID. Returns True if a row was deleted."""
        stmt = delete(RoomSeatAnchorRecord).where(RoomSeatAnchorRecord.id == anchor_id)
        result = await session.execute(stmt)
        await session.flush()
        return result.rowcount > 0
