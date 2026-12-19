"""RoomService managing physical rooms, logical models, versions, anchors, mappings, and immutability."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import re
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.room_exceptions import (
    AnchorNotFoundError,
    AnchorValidationError,
    InvalidLifecycleTransitionError,
    MappingNotFoundError,
    MappingValidationError,
    ModelVersionNotFoundError,
    RoomAlreadyExistsError,
    RoomModelAlreadyExistsError,
    RoomModelNotFoundError,
    RoomNotFoundError,
    RoomPersistenceError,
    VersionImmutableError,
)
from app.repositories.room_model_repository import RoomModelRepository
from app.repositories.room_repository import RoomRepository
from app.repositories.seat_anchor_repository import SeatAnchorRepository
from app.repositories.seat_mapping_repository import SeatMappingRepository
from app.services.rooms.models import (
    AssetFormat,
    CinemaRoom,
    MappingConfidence,
    ModelVersionStatus,
    RoomModel,
    RoomModelVersion,
    RoomSeatAnchor,
    RoomSeatMapping,
    ScreenType,
    SeatTypeHint,
)

_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")


@asynccontextmanager
async def _atomic_transaction(session: AsyncSession) -> AsyncIterator[None]:
    """Run DB operations atomically via begin() or a SAVEPOINT if already in a transaction."""
    if session.in_transaction():
        async with session.begin_nested():
            yield
    else:
        async with session.begin():
            yield


def _validate_quaternion(qx: float, qy: float, qz: float, qw: float) -> None:
    """Validate that a quaternion is approximately unit-length (0.98 <= norm^2 <= 1.02)."""
    norm_sq = qx * qx + qy * qy + qz * qz + qw * qw
    if not (0.98 <= norm_sq <= 1.02):
        raise AnchorValidationError(
            f"Quaternion must be normalized (squared norm {norm_sq:.4f} not in [0.98, 1.02])."
        )


class RoomService:
    """Business service for Room Registry entities with strict TOCTOU-safe immutability."""

    def __init__(
        self,
        *,
        room_repo: RoomRepository | None = None,
        model_repo: RoomModelRepository | None = None,
        anchor_repo: SeatAnchorRepository | None = None,
        mapping_repo: SeatMappingRepository | None = None,
    ) -> None:
        self._room_repo = room_repo or RoomRepository()
        self._model_repo = model_repo or RoomModelRepository()
        self._anchor_repo = anchor_repo or SeatAnchorRepository()
        self._mapping_repo = mapping_repo or SeatMappingRepository()

    # ------------------------------------------------------------------
    # Cinema Room operations
    # ------------------------------------------------------------------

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
    ) -> CinemaRoom:
        """Create a new physical cinema room."""
        try:
            async with _atomic_transaction(session):
                return await self._room_repo.create_room(
                    session,
                    cinema_id=cinema_id.strip(),
                    room_code=room_code.strip(),
                    display_name=display_name.strip(),
                    cgv_room_label=cgv_room_label.strip(),
                    screen_type=screen_type,
                    total_physical_seats=total_physical_seats,
                    is_active=is_active,
                    metadata=metadata,
                )
        except IntegrityError as exc:
            raise RoomAlreadyExistsError(
                f"Cinema room with room_code={room_code!r} or cgv_room_label={cgv_room_label!r} "
                f"already exists in cinema_id={cinema_id!r}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to create cinema room.") from exc

    async def get_room(self, session: AsyncSession, room_id: UUID) -> CinemaRoom:
        """Retrieve a cinema room by ID or raise RoomNotFoundError."""
        room = await self._room_repo.get_by_id(session, room_id)
        if room is None:
            raise RoomNotFoundError(f"Cinema room {room_id} not found.")
        return room

    async def get_room_by_code(
        self, session: AsyncSession, *, cinema_id: str, room_code: str
    ) -> CinemaRoom:
        """Retrieve a cinema room by (cinema_id, room_code) or raise RoomNotFoundError."""
        room = await self._room_repo.get_by_cinema_and_room_code(
            session, cinema_id=cinema_id, room_code=room_code
        )
        if room is None:
            raise RoomNotFoundError(
                f"Cinema room {room_code!r} in cinema {cinema_id!r} not found."
            )
        return room

    async def list_rooms_by_cinema(
        self, session: AsyncSession, *, cinema_id: str, active_only: bool = False
    ) -> list[CinemaRoom]:
        """List all rooms belonging to a cinema."""
        return await self._room_repo.list_by_cinema(
            session, cinema_id=cinema_id, active_only=active_only
        )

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
    ) -> CinemaRoom:
        """Update permitted metadata on an existing cinema room."""
        try:
            async with _atomic_transaction(session):
                locked = await self._room_repo.lock_for_update(session, room_id)
                if locked is None:
                    raise RoomNotFoundError(f"Cinema room {room_id} not found.")
                updated = await self._room_repo.update_room(
                    session,
                    room_id,
                    display_name=display_name.strip() if display_name is not None else None,
                    cgv_room_label=cgv_room_label.strip() if cgv_room_label is not None else None,
                    screen_type=screen_type,
                    total_physical_seats=total_physical_seats,
                    is_active=is_active,
                    metadata=metadata,
                )
                assert updated is not None
                return updated
        except RoomNotFoundError:
            raise
        except IntegrityError as exc:
            raise RoomAlreadyExistsError(
                "Room update conflicts with an existing room_code or cgv_room_label."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to update cinema room.") from exc

    # ------------------------------------------------------------------
    # RoomModel & RoomModelVersion operations
    # ------------------------------------------------------------------

    async def create_room_model(
        self,
        session: AsyncSession,
        *,
        room_id: UUID,
        name: str,
        description: str | None = None,
    ) -> RoomModel:
        """Create the logical 3D RoomModel for an existing physical room."""
        try:
            async with _atomic_transaction(session):
                room = await self._room_repo.lock_for_update(session, room_id)
                if room is None:
                    raise RoomNotFoundError(f"Cinema room {room_id} not found.")
                return await self._model_repo.create_model(
                    session,
                    room_id=room_id,
                    name=name.strip(),
                    description=description,
                )
        except RoomNotFoundError:
            raise
        except IntegrityError as exc:
            raise RoomModelAlreadyExistsError(
                f"Room {room_id} already has a logical RoomModel."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to create room model.") from exc

    async def get_room_model(self, session: AsyncSession, model_id: UUID) -> RoomModel:
        """Retrieve a RoomModel by ID."""
        model = await self._model_repo.get_model_by_id(session, model_id)
        if model is None:
            raise RoomModelNotFoundError(f"RoomModel {model_id} not found.")
        return model

    async def get_room_model_by_room(
        self, session: AsyncSession, room_id: UUID
    ) -> RoomModel:
        """Retrieve the logical RoomModel for a physical room."""
        model = await self._model_repo.get_model_by_room_id(session, room_id)
        if model is None:
            raise RoomModelNotFoundError(f"No RoomModel found for room {room_id}.")
        return model

    async def create_model_version(
        self,
        session: AsyncSession,
        *,
        room_model_id: UUID,
        asset_uri: str,
        asset_file_size_bytes: int,
        asset_sha256: str,
        coordinate_system: dict[str, Any],
        geometry_metadata: dict[str, Any] | None = None,
        asset_format: AssetFormat = AssetFormat.GLB,
    ) -> RoomModelVersion:
        """Create a new DRAFT RoomModelVersion after valid GLB asset upload."""
        if asset_format != AssetFormat.GLB:
            raise ValueError("MVP supports GLB asset format only.")
        if asset_file_size_bytes <= 0:
            raise ValueError("asset_file_size_bytes must be > 0.")
        if not _SHA256_RE.match(asset_sha256):
            raise ValueError("asset_sha256 must be a valid 64-character hex digest.")
        if not asset_uri.strip():
            raise ValueError("asset_uri must not be empty.")

        try:
            async with _atomic_transaction(session):
                model = await self._model_repo.get_model_by_id(session, room_model_id)
                if model is None:
                    raise RoomModelNotFoundError(f"RoomModel {room_model_id} not found.")
                # Lock parent room to serialize version_number allocation
                await self._room_repo.lock_for_update(session, model.room_id)
                next_ver = await self._model_repo.get_next_version_number(
                    session, room_model_id
                )
                return await self._model_repo.create_version(
                    session,
                    room_model_id=model.id,
                    room_id=model.room_id,
                    version_number=next_ver,
                    asset_uri=asset_uri.strip(),
                    asset_file_size_bytes=asset_file_size_bytes,
                    asset_sha256=asset_sha256.lower(),
                    coordinate_system=coordinate_system,
                    geometry_metadata=geometry_metadata,
                    asset_format=asset_format,
                    status=ModelVersionStatus.DRAFT,
                )
        except RoomModelNotFoundError:
            raise
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to create model version.") from exc

    async def get_model_version(
        self, session: AsyncSession, version_id: UUID
    ) -> RoomModelVersion:
        """Retrieve a RoomModelVersion by ID."""
        ver = await self._model_repo.get_version_by_id(session, version_id)
        if ver is None:
            raise ModelVersionNotFoundError(f"RoomModelVersion {version_id} not found.")
        return ver

    async def list_model_versions(
        self, session: AsyncSession, room_model_id: UUID
    ) -> list[RoomModelVersion]:
        """List all versions for a RoomModel."""
        return await self._model_repo.list_versions_by_model(session, room_model_id)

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
    ) -> RoomModelVersion:
        """Update metadata on a DRAFT version. Rejects non-DRAFT versions under row lock."""
        if asset_file_size_bytes is not None and asset_file_size_bytes <= 0:
            raise ValueError("asset_file_size_bytes must be > 0.")
        if asset_sha256 is not None and not _SHA256_RE.match(asset_sha256):
            raise ValueError("asset_sha256 must be a valid 64-character hex digest.")

        try:
            async with _atomic_transaction(session):
                version = await self._model_repo.lock_version_for_update(
                    session, version_id
                )
                if version is None:
                    raise ModelVersionNotFoundError(
                        f"RoomModelVersion {version_id} not found."
                    )
                if version.status != ModelVersionStatus.DRAFT:
                    raise VersionImmutableError(
                        f"Cannot modify RoomModelVersion {version_id}: "
                        f"status is {version.status.value}, expected DRAFT."
                    )

                updated = await self._model_repo.update_draft_version(
                    session,
                    version_id,
                    asset_uri=asset_uri.strip() if asset_uri is not None else None,
                    asset_file_size_bytes=asset_file_size_bytes,
                    asset_sha256=asset_sha256.lower() if asset_sha256 is not None else None,
                    coordinate_system=coordinate_system,
                    geometry_metadata=geometry_metadata,
                )
                assert updated is not None
                return updated
        except (ModelVersionNotFoundError, VersionImmutableError):
            raise
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to update draft model version.") from exc

    # ------------------------------------------------------------------
    # Lifecycle transitions
    # ------------------------------------------------------------------

    async def validate_model_version(
        self, session: AsyncSession, version_id: UUID
    ) -> RoomModelVersion:
        """Transition a DRAFT version to VALIDATED, freezing geometry and anchors."""
        try:
            async with _atomic_transaction(session):
                version = await self._model_repo.lock_version_for_update(
                    session, version_id
                )
                if version is None:
                    raise ModelVersionNotFoundError(
                        f"RoomModelVersion {version_id} not found."
                    )
                if version.status != ModelVersionStatus.DRAFT:
                    raise InvalidLifecycleTransitionError(
                        f"Cannot validate RoomModelVersion {version_id} from status {version.status.value}."
                    )
                updated = await self._model_repo.update_version_status(
                    session,
                    version_id,
                    status=ModelVersionStatus.VALIDATED,
                    validated_at=datetime.now(timezone.utc),
                )
                assert updated is not None
                return updated
        except (ModelVersionNotFoundError, InvalidLifecycleTransitionError):
            raise
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to validate model version.") from exc

    async def reject_model_version(
        self, session: AsyncSession, version_id: UUID
    ) -> RoomModelVersion:
        """Transition a DRAFT version to REJECTED."""
        try:
            async with _atomic_transaction(session):
                version = await self._model_repo.lock_version_for_update(
                    session, version_id
                )
                if version is None:
                    raise ModelVersionNotFoundError(
                        f"RoomModelVersion {version_id} not found."
                    )
                if version.status != ModelVersionStatus.DRAFT:
                    raise InvalidLifecycleTransitionError(
                        f"Cannot reject RoomModelVersion {version_id} from status {version.status.value}."
                    )
                updated = await self._model_repo.update_version_status(
                    session,
                    version_id,
                    status=ModelVersionStatus.REJECTED,
                    validated_at=None,
                )
                assert updated is not None
                return updated
        except (ModelVersionNotFoundError, InvalidLifecycleTransitionError):
            raise
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to reject model version.") from exc

    async def deprecate_model_version(
        self, session: AsyncSession, version_id: UUID
    ) -> RoomModelVersion:
        """Transition a VALIDATED version to DEPRECATED. Blocks DRAFT -> DEPRECATED."""
        try:
            async with _atomic_transaction(session):
                version = await self._model_repo.lock_version_for_update(
                    session, version_id
                )
                if version is None:
                    raise ModelVersionNotFoundError(
                        f"RoomModelVersion {version_id} not found."
                    )
                if version.status != ModelVersionStatus.VALIDATED:
                    raise InvalidLifecycleTransitionError(
                        f"Cannot deprecate RoomModelVersion {version_id} from status {version.status.value}. "
                        "Only VALIDATED versions can be deprecated."
                    )
                updated = await self._model_repo.update_version_status(
                    session,
                    version_id,
                    status=ModelVersionStatus.DEPRECATED,
                )
                assert updated is not None
                return updated
        except (ModelVersionNotFoundError, InvalidLifecycleTransitionError):
            raise
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to deprecate model version.") from exc

    # ------------------------------------------------------------------
    # Seat Anchor operations (TOCTOU-safe immutability enforced)
    # ------------------------------------------------------------------

    async def add_seat_anchor(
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
    ) -> RoomSeatAnchor:
        """Add a seat anchor to a DRAFT model version under parent row lock."""
        _validate_quaternion(
            rotation_quaternion_x,
            rotation_quaternion_y,
            rotation_quaternion_z,
            rotation_quaternion_w,
        )
        try:
            async with _atomic_transaction(session):
                version = await self._model_repo.lock_version_for_update(
                    session, model_version_id
                )
                if version is None:
                    raise ModelVersionNotFoundError(
                        f"RoomModelVersion {model_version_id} not found."
                    )
                if version.status != ModelVersionStatus.DRAFT:
                    raise VersionImmutableError(
                        f"Cannot add anchor: RoomModelVersion {model_version_id} "
                        f"is {version.status.value} and immutable."
                    )
                return await self._anchor_repo.create_anchor(
                    session,
                    model_version_id=model_version_id,
                    anchor_key=anchor_key.strip(),
                    row_label=row_label.strip(),
                    seat_label=seat_label.strip(),
                    position_x=position_x,
                    position_y=position_y,
                    position_z=position_z,
                    rotation_quaternion_x=rotation_quaternion_x,
                    rotation_quaternion_y=rotation_quaternion_y,
                    rotation_quaternion_z=rotation_quaternion_z,
                    rotation_quaternion_w=rotation_quaternion_w,
                    seat_type_hint=seat_type_hint,
                    is_active=is_active,
                    metadata=metadata,
                )
        except (ModelVersionNotFoundError, VersionImmutableError, AnchorValidationError):
            raise
        except IntegrityError as exc:
            raise AnchorValidationError(
                f"Anchor {anchor_key!r} or ({row_label!r}, {seat_label!r}) conflicts in version {model_version_id}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to add seat anchor.") from exc

    async def update_seat_anchor(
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
    ) -> RoomSeatAnchor:
        """Update an anchor belonging to a DRAFT model version under parent row lock."""
        try:
            async with _atomic_transaction(session):
                existing = await self._anchor_repo.get_by_id(session, anchor_id)
                if existing is None:
                    raise AnchorNotFoundError(f"RoomSeatAnchor {anchor_id} not found.")
                version = await self._model_repo.lock_version_for_update(
                    session, existing.model_version_id
                )
                assert version is not None
                if version.status != ModelVersionStatus.DRAFT:
                    raise VersionImmutableError(
                        f"Cannot update anchor {anchor_id}: RoomModelVersion {version.id} "
                        f"is {version.status.value} and immutable."
                    )

                qx = rotation_quaternion_x if rotation_quaternion_x is not None else existing.rotation_quaternion_x
                qy = rotation_quaternion_y if rotation_quaternion_y is not None else existing.rotation_quaternion_y
                qz = rotation_quaternion_z if rotation_quaternion_z is not None else existing.rotation_quaternion_z
                qw = rotation_quaternion_w if rotation_quaternion_w is not None else existing.rotation_quaternion_w
                _validate_quaternion(qx, qy, qz, qw)

                updated = await self._anchor_repo.update_anchor(
                    session,
                    anchor_id,
                    position_x=position_x,
                    position_y=position_y,
                    position_z=position_z,
                    rotation_quaternion_x=rotation_quaternion_x,
                    rotation_quaternion_y=rotation_quaternion_y,
                    rotation_quaternion_z=rotation_quaternion_z,
                    rotation_quaternion_w=rotation_quaternion_w,
                    seat_type_hint=seat_type_hint,
                    is_active=is_active,
                    metadata=metadata,
                )
                assert updated is not None
                return updated
        except (AnchorNotFoundError, VersionImmutableError, AnchorValidationError):
            raise
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to update seat anchor.") from exc

    async def delete_seat_anchor(self, session: AsyncSession, anchor_id: UUID) -> None:
        """Delete an anchor belonging to a DRAFT model version under parent row lock."""
        try:
            async with _atomic_transaction(session):
                existing = await self._anchor_repo.get_by_id(session, anchor_id)
                if existing is None:
                    raise AnchorNotFoundError(f"RoomSeatAnchor {anchor_id} not found.")
                version = await self._model_repo.lock_version_for_update(
                    session, existing.model_version_id
                )
                assert version is not None
                if version.status != ModelVersionStatus.DRAFT:
                    raise VersionImmutableError(
                        f"Cannot delete anchor {anchor_id}: RoomModelVersion {version.id} "
                        f"is {version.status.value} and immutable."
                    )
                await self._anchor_repo.delete_anchor(session, anchor_id)
        except (AnchorNotFoundError, VersionImmutableError):
            raise
        except IntegrityError as exc:
            raise AnchorValidationError(
                f"Cannot delete anchor {anchor_id} because it is referenced by a seat mapping."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to delete seat anchor.") from exc

    async def list_seat_anchors(
        self, session: AsyncSession, model_version_id: UUID, *, active_only: bool = False
    ) -> list[RoomSeatAnchor]:
        """List all seat anchors for a model version."""
        return await self._anchor_repo.list_by_model_version(
            session, model_version_id, active_only=active_only
        )

    # ------------------------------------------------------------------
    # Seat Mapping operations (TOCTOU-safe immutability enforced)
    # ------------------------------------------------------------------

    async def add_seat_mapping(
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
    ) -> RoomSeatMapping:
        """Bind a CGV areacode to a 3D anchor in a DRAFT model version under parent row lock."""
        try:
            async with _atomic_transaction(session):
                version = await self._model_repo.lock_version_for_update(
                    session, model_version_id
                )
                if version is None:
                    raise ModelVersionNotFoundError(
                        f"RoomModelVersion {model_version_id} not found."
                    )
                if version.status != ModelVersionStatus.DRAFT:
                    raise VersionImmutableError(
                        f"Cannot add mapping: RoomModelVersion {model_version_id} "
                        f"is {version.status.value} and immutable."
                    )
                anchor = await self._anchor_repo.get_by_id(session, anchor_id)
                if anchor is None or anchor.model_version_id != model_version_id:
                    raise MappingValidationError(
                        f"Anchor {anchor_id} does not belong to model_version_id {model_version_id}."
                    )
                return await self._mapping_repo.create_mapping(
                    session,
                    model_version_id=model_version_id,
                    anchor_id=anchor_id,
                    cgv_areacode=cgv_areacode.strip(),
                    cgv_row_label=cgv_row_label.strip(),
                    cgv_seat_number=cgv_seat_number.strip(),
                    couple_code=couple_code.strip() if couple_code else None,
                    mapping_confidence=mapping_confidence,
                )
        except (ModelVersionNotFoundError, VersionImmutableError, MappingValidationError):
            raise
        except IntegrityError as exc:
            raise MappingValidationError(
                f"Seat mapping conflict for anchor {anchor_id} or areacode {cgv_areacode!r}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to add seat mapping.") from exc

    async def update_seat_mapping(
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
    ) -> RoomSeatMapping:
        """Update a seat mapping in a DRAFT model version under parent row lock."""
        try:
            async with _atomic_transaction(session):
                existing = await self._mapping_repo.get_by_id(session, mapping_id)
                if existing is None:
                    raise MappingNotFoundError(f"RoomSeatMapping {mapping_id} not found.")
                version = await self._model_repo.lock_version_for_update(
                    session, existing.model_version_id
                )
                assert version is not None
                if version.status != ModelVersionStatus.DRAFT:
                    raise VersionImmutableError(
                        f"Cannot update mapping {mapping_id}: RoomModelVersion {version.id} "
                        f"is {version.status.value} and immutable."
                    )
                if anchor_id is not None:
                    anchor = await self._anchor_repo.get_by_id(session, anchor_id)
                    if anchor is None or anchor.model_version_id != existing.model_version_id:
                        raise MappingValidationError(
                            f"Anchor {anchor_id} does not belong to model_version_id {existing.model_version_id}."
                        )

                updated = await self._mapping_repo.update_mapping(
                    session,
                    mapping_id,
                    anchor_id=anchor_id,
                    cgv_areacode=cgv_areacode.strip() if cgv_areacode is not None else None,
                    cgv_row_label=cgv_row_label.strip() if cgv_row_label is not None else None,
                    cgv_seat_number=cgv_seat_number.strip() if cgv_seat_number is not None else None,
                    couple_code=couple_code.strip() if couple_code is not None else None,
                    mapping_confidence=mapping_confidence,
                )
                assert updated is not None
                return updated
        except (MappingNotFoundError, VersionImmutableError, MappingValidationError):
            raise
        except IntegrityError as exc:
            raise MappingValidationError(
                "Seat mapping update violates uniqueness or composite foreign key constraints."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to update seat mapping.") from exc

    async def delete_seat_mapping(self, session: AsyncSession, mapping_id: UUID) -> None:
        """Delete a seat mapping in a DRAFT model version under parent row lock."""
        try:
            async with _atomic_transaction(session):
                existing = await self._mapping_repo.get_by_id(session, mapping_id)
                if existing is None:
                    raise MappingNotFoundError(f"RoomSeatMapping {mapping_id} not found.")
                version = await self._model_repo.lock_version_for_update(
                    session, existing.model_version_id
                )
                assert version is not None
                if version.status != ModelVersionStatus.DRAFT:
                    raise VersionImmutableError(
                        f"Cannot delete mapping {mapping_id}: RoomModelVersion {version.id} "
                        f"is {version.status.value} and immutable."
                    )
                await self._mapping_repo.delete_mapping(session, mapping_id)
        except (MappingNotFoundError, VersionImmutableError):
            raise
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to delete seat mapping.") from exc

    async def list_seat_mappings(
        self, session: AsyncSession, model_version_id: UUID
    ) -> list[RoomSeatMapping]:
        """List all seat mappings for a model version."""
        return await self._mapping_repo.list_by_model_version(session, model_version_id)
