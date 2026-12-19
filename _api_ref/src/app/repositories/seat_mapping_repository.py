"""Repository for CGV-to-3D seat mappings (RoomSeatMappingRecord)."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.room import RoomSeatMappingRecord
from app.services.rooms.models import MappingConfidence, RoomSeatMapping


def _to_domain(record: RoomSeatMappingRecord) -> RoomSeatMapping:
    return RoomSeatMapping(
        id=record.id,
        model_version_id=record.model_version_id,
        anchor_id=record.anchor_id,
        cgv_areacode=record.cgv_areacode,
        cgv_row_label=record.cgv_row_label,
        cgv_seat_number=record.cgv_seat_number,
        couple_code=record.couple_code,
        mapping_confidence=MappingConfidence(record.mapping_confidence),
        created_at=record.created_at,
    )


class SeatMappingRepository:
    """Data-access layer for RoomSeatMappingRecord."""

    async def create_mapping(
        self,
        session: AsyncSession,
        *,
        model_version_id: UUID,
        anchor_id: UUID,
        cgv_areacode: str,
        cgv_row_label: str,
        cgv_seat_number: str,
        couple_code: str | None = None,
        mapping_confidence: MappingConfidence = MappingConfidence.VERIFIED,
        mapping_id: UUID | None = None,
    ) -> RoomSeatMapping:
        """Persist a CGV seat-to-anchor mapping."""
        record = RoomSeatMappingRecord(
            id=mapping_id or uuid4(),
            model_version_id=model_version_id,
            anchor_id=anchor_id,
            cgv_areacode=cgv_areacode,
            cgv_row_label=cgv_row_label,
            cgv_seat_number=cgv_seat_number,
            couple_code=couple_code,
            mapping_confidence=mapping_confidence.value,
            created_at=datetime.now(timezone.utc),
        )
        session.add(record)
        await session.flush()
        return _to_domain(record)

    async def get_by_id(
        self, session: AsyncSession, mapping_id: UUID
    ) -> RoomSeatMapping | None:
        """Retrieve a seat mapping by its UUID."""
        stmt = select(RoomSeatMappingRecord).where(
            RoomSeatMappingRecord.id == mapping_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def get_by_version_and_areacode(
        self, session: AsyncSession, *, model_version_id: UUID, cgv_areacode: str
    ) -> RoomSeatMapping | None:
        """Retrieve a seat mapping by (model_version_id, cgv_areacode)."""
        stmt = select(RoomSeatMappingRecord).where(
            RoomSeatMappingRecord.model_version_id == model_version_id,
            RoomSeatMappingRecord.cgv_areacode == cgv_areacode,
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _to_domain(record) if record is not None else None

    async def list_by_model_version(
        self, session: AsyncSession, model_version_id: UUID
    ) -> list[RoomSeatMapping]:
        """List all seat mappings for a model version."""
        stmt = (
            select(RoomSeatMappingRecord)
            .where(RoomSeatMappingRecord.model_version_id == model_version_id)
            .order_by(
                RoomSeatMappingRecord.cgv_row_label.asc(),
                RoomSeatMappingRecord.cgv_seat_number.asc(),
            )
        )
        result = await session.execute(stmt)
        return [_to_domain(r) for r in result.scalars().all()]

    async def update_mapping(
        self,
        session: AsyncSession,
        mapping_id: UUID,
        *,
        anchor_id: UUID | None = None,
        cgv_areacode: str | None = None,
        cgv_row_label: str | None = None,
        cgv_seat_number: str | None = None,
        couple_code: str | None = None,
        mapping_confidence: MappingConfidence | None = None,
    ) -> RoomSeatMapping | None:
        """Update fields on an existing seat mapping."""
        stmt = select(RoomSeatMappingRecord).where(
            RoomSeatMappingRecord.id == mapping_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        if anchor_id is not None:
            record.anchor_id = anchor_id
        if cgv_areacode is not None:
            record.cgv_areacode = cgv_areacode
        if cgv_row_label is not None:
            record.cgv_row_label = cgv_row_label
        if cgv_seat_number is not None:
            record.cgv_seat_number = cgv_seat_number
        if couple_code is not None:
            record.couple_code = couple_code
        if mapping_confidence is not None:
            record.mapping_confidence = mapping_confidence.value

        await session.flush()
        return _to_domain(record)

    async def delete_mapping(self, session: AsyncSession, mapping_id: UUID) -> bool:
        """Delete a seat mapping by its UUID."""
        stmt = delete(RoomSeatMappingRecord).where(
            RoomSeatMappingRecord.id == mapping_id
        )
        result = await session.execute(stmt)
        await session.flush()
        return result.rowcount > 0
