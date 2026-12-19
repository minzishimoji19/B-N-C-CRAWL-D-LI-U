"""RoomMappingService enforcing domain rules, locking, and audit trails for CGV room mappings."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.clock import get_db_clock_timestamp
from app.exceptions.room_exceptions import (
    InvalidRoomMappingTransitionError,
    RoomMappingConflictError,
    RoomMappingNotFoundError,
    RoomMappingValidationError,
    RoomNotFoundError,
    RoomPersistenceError,
)
from app.repositories.room_mapping_repository import RoomMappingRepository
from app.repositories.room_repository import RoomRepository
from app.schemas.room_mappings import ConflictResolutionAction
from app.services.rooms.models import (
    CGVRoomMapping,
    RoomMappingStatus,
    RoomMappingType,
)
from app.services.rooms.normalization import normalize_cgv_room_label
from app.services.rooms.resolution import (
    CONFIDENCE_MANUAL_VERIFIED_EXACT_RAW,
    CONFIDENCE_UNVERIFIED_ALIAS_RAW,
    CONFIDENCE_VERIFIED_ALIAS_EXACT_RAW,
)


@asynccontextmanager
async def _atomic_transaction(session: AsyncSession) -> AsyncIterator[None]:
    """Run DB operations atomically via begin() or a SAVEPOINT if already in a transaction."""
    if session.in_transaction():
        async with session.begin_nested():
            yield
    else:
        async with session.begin():
            yield


def _append_audit_entry(
    existing_metadata: dict[str, Any],
    *,
    entry: dict[str, Any],
    original_mapping_type: RoomMappingType | None = None,
) -> dict[str, Any]:
    """Build an updated metadata dict preserving original provenance and appending an audit event."""
    updated = dict(existing_metadata)
    if original_mapping_type is not None and "original_mapping_type" not in updated:
        updated["original_mapping_type"] = original_mapping_type.value
    trail = list(updated.get("audit_trail", []))
    trail.append(entry)
    updated["audit_trail"] = trail
    return updated


class RoomMappingService:
    """Administrative management service for CGV physical room label mappings.

    CRITICAL INVARIANTS:
    - Never commits caller-owned sessions independently (uses savepoint/atomic block).
    - Never creates independent database sessions.
    - Never calls external CGV APIs.
    - Never mutates historical snapshot_room_contexts records.
    - Follows strict lock order: cinema_rooms (FOR UPDATE, sorted by UUID) -> cgv_room_mappings (FOR UPDATE).
    - Database partial unique index uq_cgv_room_mappings_active_label is the final concurrency guard.
    """

    def __init__(
        self,
        *,
        room_repo: RoomRepository | None = None,
        mapping_repo: RoomMappingRepository | None = None,
    ) -> None:
        self._room_repo = room_repo or RoomRepository()
        self._mapping_repo = mapping_repo or RoomMappingRepository()

    async def list_mappings(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        status: RoomMappingStatus | None = None,
        mapping_type: RoomMappingType | None = None,
        raw_label_search: str | None = None,
    ) -> list[CGVRoomMapping]:
        """List CGV room mappings strictly scoped to cinema_id."""
        clean_cinema_id = cinema_id.strip()
        if not clean_cinema_id:
            raise RoomMappingValidationError("cinema_id must not be empty.")
        try:
            return await self._mapping_repo.list_by_cinema(
                session,
                cinema_id=clean_cinema_id,
                status=status,
                mapping_type=mapping_type,
                raw_label_search=raw_label_search,
            )
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to list room mappings.") from exc

    async def create_manual_mapping(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        room_id: UUID,
        raw_cgv_room_label: str,
        verify: bool = False,
        verified_by: str | None = None,
        notes: str | None = None,
    ) -> CGVRoomMapping:
        """Create a new CGV room label mapping for a cinema room.

        - Creates MANUAL_VERIFIED only when verify=True AND verified_by is explicitly provided.
        - Otherwise creates an unverified ALIAS (requires explicit verification via verify_mapping).
        - Enforces cinema ownership, active target room, label normalization, and active uniqueness.
        """
        clean_cinema_id = cinema_id.strip()
        if not clean_cinema_id:
            raise RoomMappingValidationError("cinema_id must not be empty.")

        norm = normalize_cgv_room_label(raw_cgv_room_label)
        if not norm.is_valid:
            raise RoomMappingValidationError(
                "raw_cgv_room_label is blank or cannot be normalized into a valid room label."
            )

        clean_verified_by = verified_by.strip() if verified_by and verified_by.strip() else None
        if verify and not clean_verified_by:
            raise RoomMappingValidationError(
                "verified_by is required when creating a mapping with verify=True."
            )
        if not verify and clean_verified_by is not None:
            raise RoomMappingValidationError(
                "verified_by must not be supplied unless verify=True."
            )

        clean_notes = notes.strip() if notes and notes.strip() else None

        try:
            async with _atomic_transaction(session):
                # 1. Lock parent cinema_rooms row first (canonical lock order)
                room = await self._room_repo.lock_for_update(session, room_id)
                if room is None:
                    raise RoomNotFoundError(f"Cinema room {room_id} not found.")
                if room.cinema_id != clean_cinema_id:
                    raise RoomMappingValidationError(
                        f"Room {room_id} belongs to cinema '{room.cinema_id}', "
                        f"not cinema '{clean_cinema_id}'."
                    )
                if not room.is_active:
                    raise RoomMappingValidationError(
                        f"Target room {room_id} is inactive and cannot accept new mappings."
                    )

                # 2. Check active uniqueness within cinema
                existing = await self._mapping_repo.get_active_by_normalized_label(
                    session,
                    cinema_id=clean_cinema_id,
                    normalized_label=norm.normalized_key,
                )
                if existing is not None:
                    raise RoomMappingConflictError(
                        f"An ACTIVE mapping already exists for normalized label "
                        f"'{norm.normalized_key}' in cinema '{clean_cinema_id}'."
                    )

                now = await get_db_clock_timestamp(session)
                if verify:
                    mapping_type = RoomMappingType.MANUAL_VERIFIED
                    confidence_score = CONFIDENCE_MANUAL_VERIFIED_EXACT_RAW
                    ver_by = clean_verified_by
                    ver_at = now
                    metadata = _append_audit_entry(
                        {},
                        original_mapping_type=RoomMappingType.MANUAL_VERIFIED,
                        entry={
                            "action": "CREATE_AND_VERIFY",
                            "actor": clean_verified_by,
                            "timestamp": now.isoformat(),
                            "notes": clean_notes,
                        },
                    )
                else:
                    mapping_type = RoomMappingType.ALIAS
                    confidence_score = CONFIDENCE_UNVERIFIED_ALIAS_RAW
                    ver_by = None
                    ver_at = None
                    metadata = _append_audit_entry(
                        {},
                        original_mapping_type=RoomMappingType.ALIAS,
                        entry={
                            "action": "CREATE_UNVERIFIED",
                            "actor": None,
                            "timestamp": now.isoformat(),
                            "notes": clean_notes,
                        },
                    )

                return await self._mapping_repo.create_mapping(
                    session,
                    cinema_id=clean_cinema_id,
                    raw_cgv_room_label=norm.raw_label,
                    normalized_cgv_room_label=norm.normalized_key,
                    room_id=room.id,
                    mapping_type=mapping_type,
                    status=RoomMappingStatus.ACTIVE,
                    confidence_score=confidence_score,
                    verified_by=ver_by,
                    verified_at=ver_at,
                    notes=clean_notes,
                    metadata=metadata,
                )
        except (
            RoomNotFoundError,
            RoomMappingValidationError,
            RoomMappingConflictError,
        ):
            raise
        except IntegrityError as exc:
            raise RoomMappingConflictError(
                f"Active mapping uniqueness conflict for label '{norm.normalized_key}' "
                f"in cinema '{clean_cinema_id}'."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to create room mapping.") from exc

    async def verify_mapping(
        self,
        session: AsyncSession,
        *,
        mapping_id: UUID,
        verified_by: str,
        notes: str | None = None,
    ) -> CGVRoomMapping:
        """Explicitly verify an existing ACTIVE room mapping and record audit provenance."""
        clean_actor = verified_by.strip()
        if not clean_actor:
            raise RoomMappingValidationError("verified_by must not be empty.")
        clean_notes = notes.strip() if notes and notes.strip() else None

        try:
            async with _atomic_transaction(session):
                # Read mapping to discover parent room_id for canonical lock ordering
                initial = await self._mapping_repo.get_by_id(session, mapping_id)
                if initial is None:
                    raise RoomMappingNotFoundError(f"Room mapping {mapping_id} not found.")

                # 1. Lock parent cinema_rooms row FIRST
                room = await self._room_repo.lock_for_update(session, initial.room_id)
                if room is None:
                    raise RoomNotFoundError(f"Cinema room {initial.room_id} not found.")
                if room.cinema_id != initial.cinema_id:
                    raise RoomMappingValidationError(
                        "Cross-cinema room assignment is forbidden."
                    )
                if not room.is_active:
                    raise RoomMappingValidationError(
                        f"Cannot verify mapping for inactive room {room.id}."
                    )

                # 2. Lock mapping row SECOND
                mapping = await self._mapping_repo.lock_for_update(session, mapping_id)
                if mapping is None:
                    raise RoomMappingNotFoundError(f"Room mapping {mapping_id} not found.")

                # Validate mapping state
                if mapping.status != RoomMappingStatus.ACTIVE:
                    raise InvalidRoomMappingTransitionError(
                        f"Mapping {mapping_id} has status '{mapping.status.value}'; "
                        "only ACTIVE mappings may be verified."
                    )

                # Re-check uniqueness within cinema
                active_matches = await self._mapping_repo.find_active_by_normalized_label(
                    session,
                    cinema_id=mapping.cinema_id,
                    normalized_label=mapping.normalized_cgv_room_label,
                )
                other_active = [m for m in active_matches if m.id != mapping.id]
                if other_active:
                    raise RoomMappingConflictError(
                        f"Another ACTIVE mapping already exists for normalized label "
                        f"'{mapping.normalized_cgv_room_label}' in cinema '{mapping.cinema_id}'."
                    )

                now = await get_db_clock_timestamp(session)

                # Preserve ALIAS classification when verifying an alias; promote other types to MANUAL_VERIFIED
                if mapping.mapping_type == RoomMappingType.ALIAS:
                    new_type = RoomMappingType.ALIAS
                    new_confidence = CONFIDENCE_VERIFIED_ALIAS_EXACT_RAW
                else:
                    new_type = RoomMappingType.MANUAL_VERIFIED
                    new_confidence = CONFIDENCE_MANUAL_VERIFIED_EXACT_RAW

                new_metadata = _append_audit_entry(
                    dict(mapping.metadata),
                    original_mapping_type=mapping.mapping_type,
                    entry={
                        "action": "VERIFY",
                        "actor": clean_actor,
                        "timestamp": now.isoformat(),
                        "previous_mapping_type": mapping.mapping_type.value,
                        "new_mapping_type": new_type.value,
                        "notes": clean_notes,
                    },
                )

                updated = await self._mapping_repo.update_status(
                    session,
                    mapping_id=mapping.id,
                    status=RoomMappingStatus.ACTIVE,
                    mapping_type=new_type,
                    confidence_score=new_confidence,
                    verified_by=clean_actor,
                    verified_at=now,
                    notes=clean_notes if clean_notes is not None else mapping.notes,
                    metadata=new_metadata,
                )
                assert updated is not None
                return updated
        except (
            RoomNotFoundError,
            RoomMappingNotFoundError,
            RoomMappingValidationError,
            RoomMappingConflictError,
            InvalidRoomMappingTransitionError,
        ):
            raise
        except IntegrityError as exc:
            raise RoomMappingConflictError(
                f"Concurrency uniqueness conflict while verifying mapping {mapping_id}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to verify room mapping.") from exc

    async def resolve_conflict(
        self,
        session: AsyncSession,
        *,
        mapping_id: UUID,
        action: ConflictResolutionAction,
        resolved_by: str,
        target_room_id: UUID | None = None,
        notes: str | None = None,
    ) -> CGVRoomMapping:
        """Resolve a CONFLICT room mapping via explicit administrative decision."""
        clean_actor = resolved_by.strip()
        if not clean_actor:
            raise RoomMappingValidationError("resolved_by must not be empty.")
        clean_notes = notes.strip() if notes and notes.strip() else None

        if action == ConflictResolutionAction.SELECT_ROOM and target_room_id is None:
            raise RoomMappingValidationError(
                "target_room_id is required when action is SELECT_ROOM."
            )
        if action != ConflictResolutionAction.SELECT_ROOM and target_room_id is not None:
            raise RoomMappingValidationError(
                f"target_room_id must not be provided when action is {action.value}."
            )

        try:
            async with _atomic_transaction(session):
                initial = await self._mapping_repo.get_by_id(session, mapping_id)
                if initial is None:
                    raise RoomMappingNotFoundError(f"Room mapping {mapping_id} not found.")

                # 1. Lock involved cinema_rooms rows in deterministic UUID order (prevents deadlocks)
                room_ids_to_lock = sorted(
                    {initial.room_id}
                    | ({target_room_id} if target_room_id is not None else set()),
                    key=str,
                )
                locked_rooms = {}
                for rid in room_ids_to_lock:
                    locked = await self._room_repo.lock_for_update(session, rid)
                    if locked is not None:
                        locked_rooms[rid] = locked

                # 2. Lock mapping row
                mapping = await self._mapping_repo.lock_for_update(session, mapping_id)
                if mapping is None:
                    raise RoomMappingNotFoundError(f"Room mapping {mapping_id} not found.")

                if mapping.status != RoomMappingStatus.CONFLICT:
                    raise InvalidRoomMappingTransitionError(
                        f"Mapping {mapping_id} has status '{mapping.status.value}'; "
                        "only CONFLICT mappings can be resolved via resolve-conflict."
                    )

                now = await get_db_clock_timestamp(session)

                if action == ConflictResolutionAction.SELECT_ROOM:
                    assert target_room_id is not None
                    target_room = locked_rooms.get(target_room_id)
                    if target_room is None:
                        raise RoomNotFoundError(f"Target cinema room {target_room_id} not found.")
                    if target_room.cinema_id != mapping.cinema_id:
                        raise RoomMappingValidationError(
                            f"Target room {target_room_id} belongs to cinema "
                            f"'{target_room.cinema_id}', not '{mapping.cinema_id}'."
                        )
                    if not target_room.is_active:
                        raise RoomMappingValidationError(
                            f"Target room {target_room_id} is inactive."
                        )

                    # Never silently overwrite another active mapping
                    active_matches = await self._mapping_repo.find_active_by_normalized_label(
                        session,
                        cinema_id=mapping.cinema_id,
                        normalized_label=mapping.normalized_cgv_room_label,
                    )
                    other_active = [m for m in active_matches if m.id != mapping.id]
                    if other_active:
                        raise RoomMappingConflictError(
                            f"Cannot activate resolved mapping: another ACTIVE mapping "
                            f"({other_active[0].id}) already exists for normalized label "
                            f"'{mapping.normalized_cgv_room_label}' in cinema '{mapping.cinema_id}'."
                        )

                    new_metadata = _append_audit_entry(
                        dict(mapping.metadata),
                        original_mapping_type=mapping.mapping_type,
                        entry={
                            "action": "RESOLVE_CONFLICT",
                            "decision": action.value,
                            "actor": clean_actor,
                            "timestamp": now.isoformat(),
                            "previous_room_id": str(mapping.room_id),
                            "new_room_id": str(target_room_id),
                            "previous_mapping_type": mapping.mapping_type.value,
                            "new_mapping_type": RoomMappingType.MANUAL_VERIFIED.value,
                            "notes": clean_notes,
                        },
                    )
                    updated = await self._mapping_repo.update_status(
                        session,
                        mapping_id=mapping.id,
                        status=RoomMappingStatus.ACTIVE,
                        room_id=target_room_id,
                        mapping_type=RoomMappingType.MANUAL_VERIFIED,
                        confidence_score=CONFIDENCE_MANUAL_VERIFIED_EXACT_RAW,
                        verified_by=clean_actor,
                        verified_at=now,
                        notes=clean_notes if clean_notes is not None else mapping.notes,
                        metadata=new_metadata,
                    )
                else:
                    target_status = (
                        RoomMappingStatus.DEPRECATED
                        if action == ConflictResolutionAction.DEPRECATE
                        else RoomMappingStatus.SUSPENDED
                    )
                    new_metadata = _append_audit_entry(
                        dict(mapping.metadata),
                        original_mapping_type=mapping.mapping_type,
                        entry={
                            "action": "RESOLVE_CONFLICT",
                            "decision": action.value,
                            "actor": clean_actor,
                            "timestamp": now.isoformat(),
                            "previous_status": mapping.status.value,
                            "new_status": target_status.value,
                            "notes": clean_notes,
                        },
                    )
                    updated = await self._mapping_repo.update_status(
                        session,
                        mapping_id=mapping.id,
                        status=target_status,
                        notes=clean_notes if clean_notes is not None else mapping.notes,
                        metadata=new_metadata,
                    )

                assert updated is not None
                return updated
        except (
            RoomNotFoundError,
            RoomMappingNotFoundError,
            RoomMappingValidationError,
            RoomMappingConflictError,
            InvalidRoomMappingTransitionError,
        ):
            raise
        except IntegrityError as exc:
            raise RoomMappingConflictError(
                f"Active mapping uniqueness conflict while resolving conflict on {mapping_id}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to resolve room mapping conflict.") from exc

    async def change_mapping_status(
        self,
        session: AsyncSession,
        *,
        mapping_id: UUID,
        target_status: RoomMappingStatus,
        changed_by: str,
        notes: str | None = None,
    ) -> CGVRoomMapping:
        """Transition a mapping's operational status (SUSPEND, DEPRECATE, or safe REACTIVATE)."""
        clean_actor = changed_by.strip()
        if not clean_actor:
            raise RoomMappingValidationError("changed_by must not be empty.")
        clean_notes = notes.strip() if notes and notes.strip() else None

        # Allowed state transition table
        allowed_transitions: dict[RoomMappingStatus, set[RoomMappingStatus]] = {
            RoomMappingStatus.ACTIVE: {
                RoomMappingStatus.SUSPENDED,
                RoomMappingStatus.DEPRECATED,
            },
            RoomMappingStatus.SUSPENDED: {
                RoomMappingStatus.ACTIVE,
                RoomMappingStatus.DEPRECATED,
            },
            RoomMappingStatus.CONFLICT: {
                RoomMappingStatus.SUSPENDED,
                RoomMappingStatus.DEPRECATED,
            },
            RoomMappingStatus.DEPRECATED: set(),  # Terminal state
        }

        try:
            async with _atomic_transaction(session):
                initial = await self._mapping_repo.get_by_id(session, mapping_id)
                if initial is None:
                    raise RoomMappingNotFoundError(f"Room mapping {mapping_id} not found.")

                # 1. Lock parent cinema_rooms row FIRST
                room = await self._room_repo.lock_for_update(session, initial.room_id)
                if room is None:
                    raise RoomNotFoundError(f"Cinema room {initial.room_id} not found.")

                # 2. Lock mapping row SECOND
                mapping = await self._mapping_repo.lock_for_update(session, mapping_id)
                if mapping is None:
                    raise RoomMappingNotFoundError(f"Room mapping {mapping_id} not found.")

                if target_status not in allowed_transitions.get(mapping.status, set()):
                    raise InvalidRoomMappingTransitionError(
                        f"Transition from '{mapping.status.value}' to '{target_status.value}' "
                        f"is not permitted for mapping {mapping_id}."
                    )

                if target_status == RoomMappingStatus.ACTIVE:
                    if not room.is_active:
                        raise RoomMappingValidationError(
                            f"Cannot reactivate mapping {mapping_id} because room {room.id} is inactive."
                        )
                    active_matches = await self._mapping_repo.find_active_by_normalized_label(
                        session,
                        cinema_id=mapping.cinema_id,
                        normalized_label=mapping.normalized_cgv_room_label,
                    )
                    other_active = [m for m in active_matches if m.id != mapping.id]
                    if other_active:
                        raise RoomMappingConflictError(
                            f"Cannot reactivate mapping {mapping_id}: another ACTIVE mapping "
                            f"({other_active[0].id}) already exists for normalized label "
                            f"'{mapping.normalized_cgv_room_label}' in cinema '{mapping.cinema_id}'."
                        )

                now = await get_db_clock_timestamp(session)
                new_metadata = _append_audit_entry(
                    dict(mapping.metadata),
                    original_mapping_type=mapping.mapping_type,
                    entry={
                        "action": "STATUS_CHANGE",
                        "actor": clean_actor,
                        "timestamp": now.isoformat(),
                        "previous_status": mapping.status.value,
                        "new_status": target_status.value,
                        "notes": clean_notes,
                    },
                )

                updated = await self._mapping_repo.update_status(
                    session,
                    mapping_id=mapping.id,
                    status=target_status,
                    notes=clean_notes if clean_notes is not None else mapping.notes,
                    metadata=new_metadata,
                )
                assert updated is not None
                return updated
        except (
            RoomNotFoundError,
            RoomMappingNotFoundError,
            RoomMappingValidationError,
            RoomMappingConflictError,
            InvalidRoomMappingTransitionError,
        ):
            raise
        except IntegrityError as exc:
            raise RoomMappingConflictError(
                f"Active mapping uniqueness conflict during status change on {mapping_id}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to update room mapping status.") from exc
