"""Conservative, cinema-scoped CGV physical room resolution service.

CRITICAL INVARIANTS:
- Strictly scoped by cinema_id; a mapping in Cinema A can NEVER resolve Cinema B.
- Never calls CGV APIs or performs external network I/O.
- Never creates or commits database sessions (caller-owned transactions only).
- Never mutates mappings or historical snapshot contexts.
- Prefers UNRESOLVED or AMBIGUOUS over misassigning a physical room.
- A normalized-key match alone is NEVER sufficient to resolve a room automatically.
- SYSTEM_MIGRATED provenance is always preserved and never silently upgraded to verified.
"""

from __future__ import annotations

from enum import Enum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.repositories.room_mapping_repository import RoomMappingRepository
from app.repositories.room_repository import RoomRepository
from app.services.rooms.models import (
    CGVRoomMapping,
    CinemaRoom,
    RoomMappingStatus,
    RoomMappingType,
)
from app.services.rooms.normalization import normalize_cgv_room_label

# Confidence ceilings by provenance and match method (never exceed stored confidence_score).
CONFIDENCE_MANUAL_VERIFIED_EXACT_RAW: float = 1.0
CONFIDENCE_VERIFIED_ALIAS_EXACT_RAW: float = 0.95
CONFIDENCE_MANUAL_VERIFIED_NORMALIZED: float = 0.95
CONFIDENCE_VERIFIED_ALIAS_NORMALIZED: float = 0.90
CONFIDENCE_EXACT_AUTO_RAW: float = 0.90
CONFIDENCE_SYSTEM_MIGRATED_RAW: float = 0.75
CONFIDENCE_UNVERIFIED_ALIAS_RAW: float = 0.70
CONFIDENCE_UNRESOLVED: float = 0.0


class RoomLabelResolutionOutcome(str, Enum):
    """Explicit outcome of attempting to resolve a CGV room label in a cinema."""

    RESOLVED = "RESOLVED"
    UNRESOLVED = "UNRESOLVED"
    AMBIGUOUS = "AMBIGUOUS"
    CONFLICT = "CONFLICT"


class RoomResolutionMatchMethod(str, Enum):
    """Mechanism by which a resolution outcome or candidate set was produced."""

    EXACT_RAW = "EXACT_RAW"
    VERIFIED_ALIAS = "VERIFIED_ALIAS"
    NORMALIZED_CANDIDATE = "NORMALIZED_CANDIDATE"
    NONE = "NONE"


class CGVRoomResolutionResult(BaseModel):
    """Immutable domain result returned by CGVRoomResolutionService."""

    model_config = ConfigDict(frozen=True)

    outcome: RoomLabelResolutionOutcome
    cinema_id: str
    raw_cgv_room_label: str
    normalized_key: str
    resolved_room_id: UUID | None = None
    matched_mapping_id: UUID | None = None
    mapping_type: RoomMappingType | None = None
    match_method: RoomResolutionMatchMethod = RoomResolutionMatchMethod.NONE
    confidence_score: float = 0.0
    candidate_room_ids: tuple[UUID, ...] = Field(default_factory=tuple)
    warnings: tuple[str, ...] = Field(default_factory=tuple)
    reason: str


def _is_explicitly_verified_mapping(mapping: CGVRoomMapping) -> bool:
    """Return True if a mapping was explicitly established and verified for Level 2 resolution.

    - MANUAL_VERIFIED: explicitly verified manual mapping.
    - ALIAS: must carry explicit verification provenance (verified_by and verified_at).
    - EXACT_AUTO and SYSTEM_MIGRATED are NOT considered manually verified aliases.
    """
    if mapping.mapping_type == RoomMappingType.MANUAL_VERIFIED:
        return True
    if (
        mapping.mapping_type == RoomMappingType.ALIAS
        and mapping.verified_by is not None
        and mapping.verified_at is not None
    ):
        return True
    return False


def _ordered_distinct_room_ids(room_ids: list[UUID]) -> tuple[UUID, ...]:
    """Return deterministically sorted distinct room UUIDs."""
    return tuple(sorted(set(room_ids), key=lambda uid: str(uid)))


def _dedupe_warnings(warnings: list[str]) -> tuple[str, ...]:
    """Preserve order while removing duplicate warning codes."""
    return tuple(dict.fromkeys(warnings))


class CGVRoomResolutionService:
    """Conservative database-only service for resolving CGV room labels to internal physical rooms."""

    def __init__(
        self,
        *,
        mapping_repo: RoomMappingRepository | None = None,
        room_repo: RoomRepository | None = None,
    ) -> None:
        self._mapping_repo = mapping_repo or RoomMappingRepository()
        self._room_repo = room_repo or RoomRepository()

    async def resolve_room_label(
        self,
        session: AsyncSession,
        *,
        cinema_id: str | None,
        raw_cgv_room_label: str | None,
    ) -> CGVRoomResolutionResult:
        """Resolve a raw CGV room label within a specific cinema using conservative precedence.

        Precedence:
        0. Input validation & Unicode normalization.
        1. Conflict check across exact raw and normalized-key matches within cinema_id.
        2. Level 1 — Exact raw label match against ACTIVE mappings in cinema_id.
        3. Level 2 — Explicitly verified ACTIVE MANUAL_VERIFIED or verified ALIAS mapping.
        4. Level 3 — Normalized candidate lookup (suggestions only; NEVER auto-resolves).

        Unexpected database or infrastructure errors propagate to the caller.
        """
        clean_cinema_id = cinema_id.strip() if isinstance(cinema_id, str) else ""
        norm = normalize_cgv_room_label(raw_cgv_room_label)
        warnings: list[str] = list(norm.normalization_warnings)

        if not clean_cinema_id:
            warnings.append("EMPTY_CINEMA_ID")
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.UNRESOLVED,
                cinema_id="",
                raw_cgv_room_label=norm.raw_label,
                normalized_key=norm.normalized_key,
                match_method=RoomResolutionMatchMethod.NONE,
                confidence_score=CONFIDENCE_UNRESOLVED,
                warnings=_dedupe_warnings(warnings),
                reason="Missing or empty cinema_id; room resolution requires cinema scope.",
            )

        if not norm.is_valid:
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.UNRESOLVED,
                cinema_id=clean_cinema_id,
                raw_cgv_room_label=norm.raw_label,
                normalized_key="",
                match_method=RoomResolutionMatchMethod.NONE,
                confidence_score=CONFIDENCE_UNRESOLVED,
                warnings=_dedupe_warnings(warnings),
                reason="Empty or invalid CGV room label.",
            )

        # Cinema-scoped queries only. Never commit, never mutate.
        raw_matches = await self._mapping_repo.find_by_raw_label(
            session, cinema_id=clean_cinema_id, raw_label=norm.raw_label
        )
        norm_matches = await self._mapping_repo.find_by_normalized_label(
            session, cinema_id=clean_cinema_id, normalized_label=norm.normalized_key
        )
        all_cinema_mappings = await self._mapping_repo.list_by_cinema(
            session, cinema_id=clean_cinema_id
        )

        # Find any mappings in this cinema whose raw label normalizes to the same key under
        # the Unicode engine (covers legacy SYSTEM_MIGRATED rows with migration-0004 keys).
        engine_normalized_matches: list[CGVRoomMapping] = []
        seen_mapping_ids: set[UUID] = set()
        for m in [*norm_matches, *all_cinema_mappings]:
            if m.id in seen_mapping_ids:
                continue
            if (
                m.normalized_cgv_room_label == norm.normalized_key
                or normalize_cgv_room_label(m.raw_cgv_room_label).normalized_key
                == norm.normalized_key
            ):
                seen_mapping_ids.add(m.id)
                engine_normalized_matches.append(m)

        # ------------------------------------------------------------------
        # Step 1: Conflict check (highest safety priority)
        # ------------------------------------------------------------------
        conflict_mappings_by_id: dict[UUID, CGVRoomMapping] = {}
        for m in [*raw_matches, *engine_normalized_matches]:
            if m.status == RoomMappingStatus.CONFLICT:
                conflict_mappings_by_id[m.id] = m

        if conflict_mappings_by_id:
            conflicts = list(conflict_mappings_by_id.values())
            warnings.append("CONFLICTING_MAPPING")
            single_conflict = conflicts[0] if len(conflicts) == 1 else None
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.CONFLICT,
                cinema_id=clean_cinema_id,
                raw_cgv_room_label=norm.raw_label,
                normalized_key=norm.normalized_key,
                resolved_room_id=None,
                matched_mapping_id=single_conflict.id if single_conflict else None,
                mapping_type=single_conflict.mapping_type if single_conflict else None,
                match_method=RoomResolutionMatchMethod.NONE,
                confidence_score=CONFIDENCE_UNRESOLVED,
                candidate_room_ids=_ordered_distinct_room_ids(
                    [m.room_id for m in conflicts]
                ),
                warnings=_dedupe_warnings(warnings),
                reason=(
                    f"Conflicting mapping(s) detected ({len(conflicts)}) for room label "
                    f"in cinema '{clean_cinema_id}'; manual resolution required."
                ),
            )

        # Track ignored non-active statuses for diagnostics if resolution ultimately fails.
        ignored_statuses: set[RoomMappingStatus] = set()
        for m in [*raw_matches, *engine_normalized_matches]:
            if m.status in (RoomMappingStatus.SUSPENDED, RoomMappingStatus.DEPRECATED):
                ignored_statuses.add(m.status)

        # ------------------------------------------------------------------
        # Step 2: Level 1 — Exact raw label match (ACTIVE only)
        # ------------------------------------------------------------------
        active_raw = [m for m in raw_matches if m.status == RoomMappingStatus.ACTIVE]
        if len(active_raw) > 1:
            warnings.append("MULTIPLE_ACTIVE_RAW_MAPPINGS")
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.AMBIGUOUS,
                cinema_id=clean_cinema_id,
                raw_cgv_room_label=norm.raw_label,
                normalized_key=norm.normalized_key,
                match_method=RoomResolutionMatchMethod.EXACT_RAW,
                confidence_score=CONFIDENCE_UNRESOLVED,
                candidate_room_ids=_ordered_distinct_room_ids(
                    [m.room_id for m in active_raw]
                ),
                warnings=_dedupe_warnings(warnings),
                reason="Multiple ACTIVE mappings match the exact raw label in this cinema.",
            )

        if len(active_raw) == 1:
            mapping = active_raw[0]
            return await self._finalize_resolved_mapping(
                session,
                cinema_id=clean_cinema_id,
                raw_label=norm.raw_label,
                normalized_key=norm.normalized_key,
                mapping=mapping,
                match_method=RoomResolutionMatchMethod.EXACT_RAW,
                base_warnings=warnings,
            )

        # ------------------------------------------------------------------
        # Step 3: Level 2 — Explicitly verified mapping / verified alias (ACTIVE only)
        # ------------------------------------------------------------------
        active_verified = [
            m
            for m in norm_matches
            if m.status == RoomMappingStatus.ACTIVE
            and _is_explicitly_verified_mapping(m)
        ]
        if len(active_verified) > 1:
            warnings.append("MULTIPLE_VERIFIED_MAPPINGS")
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.AMBIGUOUS,
                cinema_id=clean_cinema_id,
                raw_cgv_room_label=norm.raw_label,
                normalized_key=norm.normalized_key,
                match_method=RoomResolutionMatchMethod.VERIFIED_ALIAS,
                confidence_score=CONFIDENCE_UNRESOLVED,
                candidate_room_ids=_ordered_distinct_room_ids(
                    [m.room_id for m in active_verified]
                ),
                warnings=_dedupe_warnings(warnings),
                reason="Multiple ACTIVE verified mappings match this normalized room key.",
            )

        if len(active_verified) == 1:
            mapping = active_verified[0]
            return await self._finalize_resolved_mapping(
                session,
                cinema_id=clean_cinema_id,
                raw_label=norm.raw_label,
                normalized_key=norm.normalized_key,
                mapping=mapping,
                match_method=RoomResolutionMatchMethod.VERIFIED_ALIAS,
                base_warnings=warnings,
            )

        # ------------------------------------------------------------------
        # Step 4: Level 3 — Normalized candidate lookup (NEVER auto-resolves)
        # ------------------------------------------------------------------
        active_norm_candidates = [
            m
            for m in engine_normalized_matches
            if m.status == RoomMappingStatus.ACTIVE
        ]
        candidate_room_ids_list: list[UUID] = [
            m.room_id for m in active_norm_candidates
        ]

        # Also inspect active registered rooms in this cinema as candidate suggestions
        # (never auto-resolves; preserves cinema scoping).
        active_rooms = await self._room_repo.list_by_cinema(
            session, cinema_id=clean_cinema_id, active_only=True
        )
        for room in active_rooms:
            if (
                normalize_cgv_room_label(room.cgv_room_label).normalized_key
                == norm.normalized_key
            ):
                candidate_room_ids_list.append(room.id)

        distinct_candidates = _ordered_distinct_room_ids(candidate_room_ids_list)

        if RoomMappingStatus.SUSPENDED in ignored_statuses:
            warnings.append("SUSPENDED_MAPPING_IGNORED")
        if RoomMappingStatus.DEPRECATED in ignored_statuses:
            warnings.append("DEPRECATED_MAPPING_IGNORED")

        if len(distinct_candidates) > 1:
            warnings.append("MULTIPLE_NORMALIZED_CANDIDATES")
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.AMBIGUOUS,
                cinema_id=clean_cinema_id,
                raw_cgv_room_label=norm.raw_label,
                normalized_key=norm.normalized_key,
                resolved_room_id=None,
                matched_mapping_id=None,
                mapping_type=None,
                match_method=RoomResolutionMatchMethod.NORMALIZED_CANDIDATE,
                confidence_score=CONFIDENCE_UNRESOLVED,
                candidate_room_ids=distinct_candidates,
                warnings=_dedupe_warnings(warnings),
                reason=(
                    f"Multiple candidate physical rooms ({len(distinct_candidates)}) match "
                    f"normalized key '{norm.normalized_key}' in cinema '{clean_cinema_id}'; "
                    "manual verification required."
                ),
            )

        if len(distinct_candidates) == 1:
            warnings.append("UNVERIFIED_NORMALIZED_CANDIDATE")
            single_mapping = (
                active_norm_candidates[0] if len(active_norm_candidates) == 1 else None
            )
            if (
                single_mapping is not None
                and single_mapping.mapping_type == RoomMappingType.SYSTEM_MIGRATED
            ):
                warnings.append("SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE")
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.UNRESOLVED,
                cinema_id=clean_cinema_id,
                raw_cgv_room_label=norm.raw_label,
                normalized_key=norm.normalized_key,
                resolved_room_id=None,
                matched_mapping_id=single_mapping.id if single_mapping else None,
                mapping_type=single_mapping.mapping_type if single_mapping else None,
                match_method=RoomResolutionMatchMethod.NORMALIZED_CANDIDATE,
                confidence_score=CONFIDENCE_UNRESOLVED,
                candidate_room_ids=distinct_candidates,
                warnings=_dedupe_warnings(warnings),
                reason=(
                    "Normalized candidate found but requires explicit verification; "
                    "normalized key similarity alone does not prove physical room identity."
                ),
            )

        return CGVRoomResolutionResult(
            outcome=RoomLabelResolutionOutcome.UNRESOLVED,
            cinema_id=clean_cinema_id,
            raw_cgv_room_label=norm.raw_label,
            normalized_key=norm.normalized_key,
            resolved_room_id=None,
            matched_mapping_id=None,
            mapping_type=None,
            match_method=RoomResolutionMatchMethod.NONE,
            confidence_score=CONFIDENCE_UNRESOLVED,
            candidate_room_ids=(),
            warnings=_dedupe_warnings(warnings),
            reason=f"No matching room mapping or candidate found in cinema '{clean_cinema_id}'.",
        )

    async def _finalize_resolved_mapping(
        self,
        session: AsyncSession,
        *,
        cinema_id: str,
        raw_label: str,
        normalized_key: str,
        mapping: CGVRoomMapping,
        match_method: RoomResolutionMatchMethod,
        base_warnings: list[str],
    ) -> CGVRoomResolutionResult:
        """Verify target room integrity & activity, compute provenance-aware confidence, and build result."""
        warnings = list(base_warnings)

        # Defensive cinema-scope check against mapping record itself
        if mapping.cinema_id != cinema_id:
            warnings.append("MAPPING_CINEMA_MISMATCH")
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.CONFLICT,
                cinema_id=cinema_id,
                raw_cgv_room_label=raw_label,
                normalized_key=normalized_key,
                resolved_room_id=None,
                matched_mapping_id=mapping.id,
                mapping_type=mapping.mapping_type,
                match_method=RoomResolutionMatchMethod.NONE,
                confidence_score=CONFIDENCE_UNRESOLVED,
                candidate_room_ids=(),
                warnings=_dedupe_warnings(warnings),
                reason="Mapping cinema_id does not match requested cinema_id.",
            )

        room: CinemaRoom | None = await self._room_repo.get_by_id(
            session, mapping.room_id
        )
        if room is None or room.cinema_id != cinema_id:
            warnings.append("MAPPING_ROOM_INTEGRITY_ERROR")
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.CONFLICT,
                cinema_id=cinema_id,
                raw_cgv_room_label=raw_label,
                normalized_key=normalized_key,
                resolved_room_id=None,
                matched_mapping_id=mapping.id,
                mapping_type=mapping.mapping_type,
                match_method=RoomResolutionMatchMethod.NONE,
                confidence_score=CONFIDENCE_UNRESOLVED,
                candidate_room_ids=(),
                warnings=_dedupe_warnings(warnings),
                reason="Mapped physical room is missing or belongs to a different cinema.",
            )

        if not room.is_active:
            warnings.append("TARGET_ROOM_INACTIVE")
            return CGVRoomResolutionResult(
                outcome=RoomLabelResolutionOutcome.UNRESOLVED,
                cinema_id=cinema_id,
                raw_cgv_room_label=raw_label,
                normalized_key=normalized_key,
                resolved_room_id=None,
                matched_mapping_id=mapping.id,
                mapping_type=mapping.mapping_type,
                match_method=RoomResolutionMatchMethod.NONE,
                confidence_score=CONFIDENCE_UNRESOLVED,
                candidate_room_ids=(room.id,),
                warnings=_dedupe_warnings(warnings),
                reason="Matched physical room is inactive and cannot be resolved.",
            )

        confidence, provenance_warnings, reason = self._compute_confidence_and_reason(
            mapping=mapping, match_method=match_method
        )
        warnings.extend(provenance_warnings)

        return CGVRoomResolutionResult(
            outcome=RoomLabelResolutionOutcome.RESOLVED,
            cinema_id=cinema_id,
            raw_cgv_room_label=raw_label,
            normalized_key=normalized_key,
            resolved_room_id=room.id,
            matched_mapping_id=mapping.id,
            mapping_type=mapping.mapping_type,
            match_method=match_method,
            confidence_score=confidence,
            candidate_room_ids=(room.id,),
            warnings=_dedupe_warnings(warnings),
            reason=reason,
        )

    @staticmethod
    def _compute_confidence_and_reason(
        *,
        mapping: CGVRoomMapping,
        match_method: RoomResolutionMatchMethod,
    ) -> tuple[float, list[str], str]:
        """Determine documented, provenance-respecting confidence score and explanation."""
        warnings: list[str] = []
        stored_conf = max(0.0, min(1.0, mapping.confidence_score))

        if match_method == RoomResolutionMatchMethod.EXACT_RAW:
            if mapping.mapping_type == RoomMappingType.MANUAL_VERIFIED:
                return (
                    min(stored_conf, CONFIDENCE_MANUAL_VERIFIED_EXACT_RAW),
                    warnings,
                    "Resolved via exact raw label match to ACTIVE MANUAL_VERIFIED mapping.",
                )
            if mapping.mapping_type == RoomMappingType.ALIAS:
                if mapping.verified_by is not None and mapping.verified_at is not None:
                    return (
                        min(stored_conf, CONFIDENCE_VERIFIED_ALIAS_EXACT_RAW),
                        warnings,
                        "Resolved via exact raw label match to ACTIVE verified ALIAS mapping.",
                    )
                warnings.append("UNVERIFIED_ALIAS_PROVENANCE")
                return (
                    min(stored_conf, CONFIDENCE_UNVERIFIED_ALIAS_RAW),
                    warnings,
                    "Resolved via exact raw label match to ACTIVE unverified ALIAS mapping.",
                )
            if mapping.mapping_type == RoomMappingType.EXACT_AUTO:
                return (
                    min(stored_conf, CONFIDENCE_EXACT_AUTO_RAW),
                    warnings,
                    "Resolved via exact raw label match to ACTIVE EXACT_AUTO mapping.",
                )
            # SYSTEM_MIGRATED — preserve provenance explicitly, never upgrade to verified
            warnings.append("SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE")
            return (
                min(stored_conf, CONFIDENCE_SYSTEM_MIGRATED_RAW),
                warnings,
                "Resolved via exact raw label match to ACTIVE SYSTEM_MIGRATED mapping (unverified legacy provenance).",
            )

        # Level 2: VERIFIED_ALIAS (only MANUAL_VERIFIED or verified ALIAS reach here)
        if mapping.mapping_type == RoomMappingType.MANUAL_VERIFIED:
            return (
                min(stored_conf, CONFIDENCE_MANUAL_VERIFIED_NORMALIZED),
                warnings,
                "Resolved via ACTIVE MANUAL_VERIFIED mapping.",
            )
        return (
            min(stored_conf, CONFIDENCE_VERIFIED_ALIAS_NORMALIZED),
            warnings,
            "Resolved via ACTIVE explicitly verified ALIAS mapping.",
        )
