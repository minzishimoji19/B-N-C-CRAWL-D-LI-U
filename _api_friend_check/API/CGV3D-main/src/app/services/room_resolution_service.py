"""RoomResolutionService for deterministic label matching, snapshot context creation, and historical lookups."""

import logging
import re
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.exceptions.room_exceptions import (
    RoomPersistenceError,
    SnapshotRoomContextConflictError,
)
from app.repositories.publication_repository import PublicationRepository
from app.repositories.room_model_repository import RoomModelRepository
from app.repositories.room_repository import RoomRepository
from app.repositories.seat_anchor_repository import SeatAnchorRepository
from app.repositories.seat_mapping_repository import SeatMappingRepository
from app.repositories.snapshot_room_context_repository import (
    SnapshotRoomContextRepository,
)
from app.services.rooms.models import (
    CinemaRoom,
    RoomModelPublication,
    RoomModelVersion,
    RoomResolutionResult,
    RoomResolutionStatus,
    SnapshotRoomContext,
)
from app.services.rooms.resolution import (
    CGVRoomResolutionResult,
    RoomLabelResolutionOutcome,
)

logger = logging.getLogger("app.services.room_resolution")

_WHITESPACE_RE = re.compile(r"\s+")
PROVENANCE_SCHEMA_VERSION: int = 1


def build_resolution_provenance_metadata(
    resolution_result: CGVRoomResolutionResult | None,
    *,
    extra_warnings: tuple[str, ...] = (),
    override_reason: str | None = None,
) -> dict[str, Any]:
    """Serialize CGVRoomResolutionResult into a deterministic versioned JSONB provenance payload.

    CRITICAL INVARIANTS:
    - Never fabricates verified provenance when absent.
    - Preserves SYSTEM_MIGRATED vs MANUAL_VERIFIED vs EXACT_AUTO vs ALIAS distinction.
    - Captures UNRESOLVED, AMBIGUOUS, and CONFLICT outcomes including candidate room IDs.
    - Contains no credentials, tokens, or personal data.
    """
    if resolution_result is None:
        return {
            "schema_version": PROVENANCE_SCHEMA_VERSION,
            "resolution": {
                "normalized_key": "",
                "matched_mapping_id": None,
                "mapping_type": None,
                "match_method": "NONE",
                "confidence_score": 0.0,
                "candidate_room_ids": [],
                "warnings": list(dict.fromkeys(extra_warnings)),
                "reason": override_reason or "No room resolution result provided.",
            },
        }

    merged_warnings = list(dict.fromkeys((*resolution_result.warnings, *extra_warnings)))
    return {
        "schema_version": PROVENANCE_SCHEMA_VERSION,
        "resolution": {
            "normalized_key": resolution_result.normalized_key,
            "matched_mapping_id": (
                str(resolution_result.matched_mapping_id)
                if resolution_result.matched_mapping_id is not None
                else None
            ),
            "mapping_type": (
                resolution_result.mapping_type.value
                if resolution_result.mapping_type is not None
                else None
            ),
            "match_method": resolution_result.match_method.value,
            "confidence_score": float(resolution_result.confidence_score),
            "candidate_room_ids": [str(uid) for uid in resolution_result.candidate_room_ids],
            "warnings": merged_warnings,
            "reason": override_reason if override_reason is not None else resolution_result.reason,
        },
    }


def normalize_room_label(label: str | None) -> str:
    """Deterministically normalize a CGV room label for case-insensitive matching.

    1. Strip leading/trailing whitespace.
    2. Collapse repeated internal whitespace (spaces, tabs, NBSP) to single space.
    3. Apply Unicode case-folding.
    """
    if not label:
        return ""
    collapsed = _WHITESPACE_RE.sub(" ", label.strip())
    return collapsed.casefold()


class RoomResolutionService:
    """Database-only room resolution and historical snapshot context binding.

    CRITICAL INVARIANT: This service NEVER makes external CGV network calls.
    """

    def __init__(
        self,
        *,
        room_repo: RoomRepository | None = None,
        model_repo: RoomModelRepository | None = None,
        anchor_repo: SeatAnchorRepository | None = None,
        mapping_repo: SeatMappingRepository | None = None,
        publication_repo: PublicationRepository | None = None,
        context_repo: SnapshotRoomContextRepository | None = None,
    ) -> None:
        self._room_repo = room_repo or RoomRepository()
        self._model_repo = model_repo or RoomModelRepository()
        self._anchor_repo = anchor_repo or SeatAnchorRepository()
        self._mapping_repo = mapping_repo or SeatMappingRepository()
        self._pub_repo = publication_repo or PublicationRepository()
        self._context_repo = context_repo or SnapshotRoomContextRepository()

    async def resolve_room_by_label(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        room_label: str | None,
    ) -> tuple[CinemaRoom | None, RoomResolutionStatus]:
        """Match a room label deterministically against active registered rooms in a cinema.

        - 0 matches or empty label -> (None, UNRESOLVED)
        - >1 matches -> (None, AMBIGUOUS) without silently choosing one
        - 1 match -> (CinemaRoom, RESOLVED)
        """
        normalized_target = normalize_room_label(room_label)
        if not normalized_target:
            return None, RoomResolutionStatus.UNRESOLVED

        rooms = await self._room_repo.list_by_cinema(
            session, cinema_id=str(cinema_id), active_only=True
        )
        matches = [
            room
            for room in rooms
            if normalize_room_label(room.cgv_room_label) == normalized_target
        ]

        if len(matches) == 0:
            return None, RoomResolutionStatus.UNRESOLVED
        if len(matches) > 1:
            logger.warning(
                "Ambiguous room label resolution for cinema_id=%s, room_label=%r (%d matches); "
                "falling back to AMBIGUOUS.",
                cinema_id,
                room_label,
                len(matches),
            )
            return None, RoomResolutionStatus.AMBIGUOUS

        return matches[0], RoomResolutionStatus.RESOLVED

    async def create_snapshot_room_context(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        cinema_id: str,
        session_id: str,
        show_date: str,
        cgv_room_label: str | None = None,
    ) -> RoomResolutionResult:
        """Resolve and persist historical room/model/publication context inside an open DB tx.

        Must be called inside the caller's atomic transaction.
        Never calls CGV. Never fabricates a room or publication if absent.
        """
        clean_label = cgv_room_label.strip() if cgv_room_label and cgv_room_label.strip() else None
        room, status = await self.resolve_room_by_label(
            session, cinema_id=cinema_id, room_label=clean_label
        )

        resolved_room_id: UUID | None = None
        resolved_model_version_id: UUID | None = None
        publication_id: UUID | None = None
        model_version: RoomModelVersion | None = None
        publication: RoomModelPublication | None = None
        anchors = ()
        mappings = ()

        if status == RoomResolutionStatus.RESOLVED and room is not None:
            # Acquire shared lock on physical room to serialize against concurrent publications
            locked_room = await self._room_repo.lock_for_share(session, room.id)
            if locked_room is not None:
                resolved_room_id = locked_room.id
                publication = await self._pub_repo.get_current_for_room(
                    session, locked_room.id
                )
                if publication is not None:
                    publication_id = publication.id
                    resolved_model_version_id = publication.model_version_id
                    model_version = await self._model_repo.get_version_by_id(
                        session, resolved_model_version_id
                    )
                    if model_version is not None:
                        anchors = tuple(
                            await self._anchor_repo.list_by_model_version(
                                session, model_version.id, active_only=True
                            )
                        )
                        mappings = tuple(
                            await self._mapping_repo.list_by_model_version(
                                session, model_version.id
                            )
                        )

        try:
            context = await self._context_repo.create_context(
                session,
                source_snapshot_id=source_snapshot_id,
                cinema_id=str(cinema_id),
                session_id=str(session_id),
                show_date=show_date,
                cgv_room_label=clean_label,
                resolved_room_id=resolved_room_id,
                resolved_model_version_id=resolved_model_version_id,
                publication_id=publication_id,
                resolution_status=status,
            )
        except IntegrityError as exc:
            raise SnapshotRoomContextConflictError(
                f"Room context conflict for source_snapshot_id={source_snapshot_id}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError(
                f"Failed to persist room context for source_snapshot_id={source_snapshot_id}."
            ) from exc

        return RoomResolutionResult(
            context=context,
            room=room,
            model_version=model_version,
            publication=publication,
            anchors=anchors,
            mappings=mappings,
        )

    async def persist_snapshot_room_context(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        cinema_id: str,
        session_id: str,
        show_date: str,
        resolution_result: CGVRoomResolutionResult | None,
        cgv_room_label: str | None = None,
    ) -> RoomResolutionResult:
        """Persist historical room/model/publication context from a CGVRoomResolutionResult.

        Must be called inside the caller's atomic database transaction.
        Never calls CGV. Never creates rooms, mappings, models, or publications.
        Supports resolved rooms without a published 3D model (null publication/model fields).
        """
        raw_label = (
            cgv_room_label
            if cgv_room_label is not None
            else (
                resolution_result.raw_cgv_room_label
                if resolution_result is not None
                else None
            )
        )
        clean_label = raw_label.strip() if raw_label and raw_label.strip() else None

        outcome_to_status = {
            RoomLabelResolutionOutcome.RESOLVED: RoomResolutionStatus.RESOLVED,
            RoomLabelResolutionOutcome.UNRESOLVED: RoomResolutionStatus.UNRESOLVED,
            RoomLabelResolutionOutcome.AMBIGUOUS: RoomResolutionStatus.AMBIGUOUS,
            RoomLabelResolutionOutcome.CONFLICT: RoomResolutionStatus.CONFLICT,
        }
        status = (
            outcome_to_status[resolution_result.outcome]
            if resolution_result is not None
            else RoomResolutionStatus.UNRESOLVED
        )

        room: CinemaRoom | None = None
        resolved_room_id: UUID | None = None
        resolved_model_version_id: UUID | None = None
        publication_id: UUID | None = None
        model_version: RoomModelVersion | None = None
        publication: RoomModelPublication | None = None
        anchors = ()
        mappings = ()

        extra_warnings: tuple[str, ...] = ()
        override_reason: str | None = None

        if (
            status == RoomResolutionStatus.RESOLVED
            and resolution_result is not None
            and resolution_result.resolved_room_id is not None
            and clean_label is not None
        ):
            # Acquire shared lock on physical room to serialize against concurrent publications
            room = await self._room_repo.lock_for_share(
                session, resolution_result.resolved_room_id
            )
            if room is not None and room.cinema_id == str(cinema_id):
                resolved_room_id = room.id
                publication = await self._pub_repo.get_current_for_room(
                    session, room.id
                )
                if publication is not None:
                    publication_id = publication.id
                    resolved_model_version_id = publication.model_version_id
                    model_version = await self._model_repo.get_version_by_id(
                        session, resolved_model_version_id
                    )
                    if model_version is not None:
                        anchors = tuple(
                            await self._anchor_repo.list_by_model_version(
                                session, model_version.id, active_only=True
                            )
                        )
                        mappings = tuple(
                            await self._mapping_repo.list_by_model_version(
                                session, model_version.id
                            )
                        )
            else:
                status = RoomResolutionStatus.CONFLICT
                room = None
                extra_warnings = ("ROOM_OWNERSHIP_CONFLICT",)
                override_reason = (
                    f"Resolved room {resolution_result.resolved_room_id} does not exist "
                    f"or does not belong to cinema '{cinema_id}'."
                )

        provenance_metadata = build_resolution_provenance_metadata(
            resolution_result,
            extra_warnings=extra_warnings,
            override_reason=override_reason,
        )

        try:
            context = await self._context_repo.create_context(
                session,
                source_snapshot_id=source_snapshot_id,
                cinema_id=str(cinema_id),
                session_id=str(session_id),
                show_date=show_date,
                cgv_room_label=clean_label,
                resolved_room_id=resolved_room_id,
                resolved_model_version_id=resolved_model_version_id,
                publication_id=publication_id,
                resolution_status=status,
                metadata=provenance_metadata,
            )
        except IntegrityError as exc:
            raise SnapshotRoomContextConflictError(
                f"Room context conflict for source_snapshot_id={source_snapshot_id}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError(
                f"Failed to persist room context for source_snapshot_id={source_snapshot_id}."
            ) from exc

        return RoomResolutionResult(
            context=context,
            room=room,
            model_version=model_version,
            publication=publication,
            anchors=anchors,
            mappings=mappings,
        )

    async def get_resolution_for_snapshot(
        self, session: AsyncSession, *, source_snapshot_id: UUID
    ) -> RoomResolutionResult | None:
        """Retrieve persisted historical room resolution for a source snapshot (DB-only).

        NEVER queries current publications. Uses the exact historical
        resolved_model_version_id and publication_id stored at snapshot creation time.
        """
        context: SnapshotRoomContext | None = (
            await self._context_repo.get_by_source_snapshot_id(
                session, source_snapshot_id
            )
        )
        if context is None:
            return None

        if (
            context.resolution_status != RoomResolutionStatus.RESOLVED
            or context.resolved_room_id is None
        ):
            return RoomResolutionResult(context=context)

        room = await self._room_repo.get_by_id(session, context.resolved_room_id)

        model_version: RoomModelVersion | None = None
        publication: RoomModelPublication | None = None
        anchors = ()
        mappings = ()

        if context.publication_id is not None:
            publication = await self._pub_repo.get_by_id(
                session, context.publication_id
            )
        if context.resolved_model_version_id is not None:
            model_version = await self._model_repo.get_version_by_id(
                session, context.resolved_model_version_id
            )
            if model_version is not None:
                anchors = tuple(
                    await self._anchor_repo.list_by_model_version(
                        session, model_version.id, active_only=True
                    )
                )
                mappings = tuple(
                    await self._mapping_repo.list_by_model_version(
                        session, model_version.id
                    )
                )

        return RoomResolutionResult(
            context=context,
            room=room,
            model_version=model_version,
            publication=publication,
            anchors=anchors,
            mappings=mappings,
        )
