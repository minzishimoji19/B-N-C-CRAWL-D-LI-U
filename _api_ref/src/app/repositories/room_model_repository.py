"""Repository for logical room models and immutable model versions."""

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models.room import RoomModelRecord, RoomModelVersionRecord
from app.services.rooms.models import (
    AssetFormat,
    FrozenJsonDict,
    ModelVersionStatus,
    RoomModel,
    RoomModelVersion,
)


def _model_to_domain(record: RoomModelRecord) -> RoomModel:
    return RoomModel(
        id=record.id,
        room_id=record.room_id,
        name=record.name,
        description=record.description,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _version_to_domain(record: RoomModelVersionRecord) -> RoomModelVersion:
    return RoomModelVersion(
        id=record.id,
        room_model_id=record.room_model_id,
        room_id=record.room_id,
        version_number=record.version_number,
        status=ModelVersionStatus(record.status),
        asset_uri=record.asset_uri,
        asset_format=AssetFormat(record.asset_format),
        asset_file_size_bytes=record.asset_file_size_bytes,
        asset_sha256=record.asset_sha256,
        coordinate_system=FrozenJsonDict(record.coordinate_system),
        geometry_metadata=FrozenJsonDict(record.geometry_metadata_json or {}),
        created_at=record.created_at,
        validated_at=record.validated_at,
    )


class RoomModelRepository:
    """Data-access layer for RoomModelRecord and RoomModelVersionRecord."""

    async def create_model(
        self,
        session: AsyncSession,
        *,
        room_id: UUID,
        name: str,
        description: str | None = None,
        model_id: UUID | None = None,
    ) -> RoomModel:
        """Persist a new logical RoomModel for a physical room."""
        now = datetime.now(timezone.utc)
        record = RoomModelRecord(
            id=model_id or uuid4(),
            room_id=room_id,
            name=name,
            description=description,
            created_at=now,
            updated_at=now,
        )
        session.add(record)
        await session.flush()
        return _model_to_domain(record)

    async def get_model_by_id(
        self, session: AsyncSession, model_id: UUID
    ) -> RoomModel | None:
        """Retrieve a RoomModel by its UUID."""
        stmt = select(RoomModelRecord).where(RoomModelRecord.id == model_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _model_to_domain(record) if record is not None else None

    async def get_model_by_room_id(
        self, session: AsyncSession, room_id: UUID
    ) -> RoomModel | None:
        """Retrieve the logical RoomModel belonging to a physical room."""
        stmt = select(RoomModelRecord).where(RoomModelRecord.room_id == room_id)
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _model_to_domain(record) if record is not None else None

    async def create_version(
        self,
        session: AsyncSession,
        *,
        room_model_id: UUID,
        room_id: UUID,
        version_number: int,
        asset_uri: str,
        asset_file_size_bytes: int,
        asset_sha256: str,
        coordinate_system: dict[str, Any],
        geometry_metadata: dict[str, Any] | None = None,
        asset_format: AssetFormat = AssetFormat.GLB,
        status: ModelVersionStatus = ModelVersionStatus.DRAFT,
        validated_at: datetime | None = None,
        version_id: UUID | None = None,
    ) -> RoomModelVersion:
        """Persist a new RoomModelVersion."""
        now = datetime.now(timezone.utc)
        record = RoomModelVersionRecord(
            id=version_id or uuid4(),
            room_model_id=room_model_id,
            room_id=room_id,
            version_number=version_number,
            status=status.value,
            asset_uri=asset_uri,
            asset_format=asset_format.value,
            asset_file_size_bytes=asset_file_size_bytes,
            asset_sha256=asset_sha256,
            coordinate_system=dict(coordinate_system),
            geometry_metadata_json=dict(geometry_metadata) if geometry_metadata else {},
            created_at=now,
            validated_at=validated_at,
        )
        session.add(record)
        await session.flush()
        return _version_to_domain(record)

    async def get_version_by_id(
        self, session: AsyncSession, version_id: UUID
    ) -> RoomModelVersion | None:
        """Retrieve a RoomModelVersion by its UUID."""
        stmt = select(RoomModelVersionRecord).where(
            RoomModelVersionRecord.id == version_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _version_to_domain(record) if record is not None else None

    async def list_versions_by_model(
        self, session: AsyncSession, room_model_id: UUID
    ) -> list[RoomModelVersion]:
        """List all versions for a logical RoomModel ordered by version_number ascending."""
        stmt = (
            select(RoomModelVersionRecord)
            .where(RoomModelVersionRecord.room_model_id == room_model_id)
            .order_by(RoomModelVersionRecord.version_number.asc())
        )
        result = await session.execute(stmt)
        return [_version_to_domain(r) for r in result.scalars().all()]

    async def get_latest_version_by_model(
        self, session: AsyncSession, room_model_id: UUID
    ) -> RoomModelVersion | None:
        """Retrieve the highest version_number for a RoomModel."""
        stmt = (
            select(RoomModelVersionRecord)
            .where(RoomModelVersionRecord.room_model_id == room_model_id)
            .order_by(RoomModelVersionRecord.version_number.desc())
            .limit(1)
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _version_to_domain(record) if record is not None else None

    async def get_next_version_number(
        self, session: AsyncSession, room_model_id: UUID
    ) -> int:
        """Compute the next sequential version number for a RoomModel."""
        stmt = select(func.max(RoomModelVersionRecord.version_number)).where(
            RoomModelVersionRecord.room_model_id == room_model_id
        )
        result = await session.execute(stmt)
        current_max = result.scalar_one_or_none() or 0
        return int(current_max) + 1

    async def lock_version_for_update(
        self, session: AsyncSession, version_id: UUID
    ) -> RoomModelVersion | None:
        """Acquire a pessimistic row lock (SELECT ... FOR UPDATE) on a RoomModelVersion."""
        stmt = (
            select(RoomModelVersionRecord)
            .where(RoomModelVersionRecord.id == version_id)
            .with_for_update()
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        return _version_to_domain(record) if record is not None else None

    async def update_draft_version(
        self,
        session: AsyncSession,
        version_id: UUID,
        *,
        asset_uri: str | None = None,
        asset_file_size_bytes: int | None = None,
        asset_sha256: str | None = None,
        coordinate_system: dict[str, Any] | None = None,
        geometry_metadata: dict[str, Any] | None = None,
    ) -> RoomModelVersion | None:
        """Update mutable attributes on an existing version row (caller enforces DRAFT status)."""
        stmt = select(RoomModelVersionRecord).where(
            RoomModelVersionRecord.id == version_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        if asset_uri is not None:
            record.asset_uri = asset_uri
        if asset_file_size_bytes is not None:
            record.asset_file_size_bytes = asset_file_size_bytes
        if asset_sha256 is not None:
            record.asset_sha256 = asset_sha256
        if coordinate_system is not None:
            record.coordinate_system = dict(coordinate_system)
        if geometry_metadata is not None:
            record.geometry_metadata_json = dict(geometry_metadata)

        await session.flush()
        return _version_to_domain(record)

    async def update_version_status(
        self,
        session: AsyncSession,
        version_id: UUID,
        *,
        status: ModelVersionStatus,
        validated_at: datetime | None = None,
    ) -> RoomModelVersion | None:
        """Update lifecycle status (and optionally validated_at) on a RoomModelVersion."""
        stmt = select(RoomModelVersionRecord).where(
            RoomModelVersionRecord.id == version_id
        )
        result = await session.execute(stmt)
        record = result.scalar_one_or_none()
        if record is None:
            return None

        record.status = status.value
        if validated_at is not None:
            record.validated_at = validated_at

        await session.flush()
        return _version_to_domain(record)
