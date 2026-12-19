"""SnapshotService orchestrating read-only CGV retrieval, normalization, pricing, and persistence."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timezone
import logging
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.integrations.cgv.exceptions import CGVIntegrationError
from app.integrations.cgv.normalizer import CGVNormalizer
from app.integrations.cgv.session import CGVSessionManager
from app.services.pricing.repository import PricingConfigRepository
from app.services.pricing.service import PricingService
from app.services.room_resolution_service import RoomResolutionService
from app.services.rooms.resolution import (
    CGVRoomResolutionResult,
    CGVRoomResolutionService,
    RoomLabelResolutionOutcome,
    RoomResolutionMatchMethod,
)
from app.services.rooms.schedule_bridge import (
    CGVScheduleBridge,
    ScheduleRoomLookupStatus,
)
from app.services.snapshots.exceptions import (
    PricingConfigNotFoundError,
    SnapshotError,
    SnapshotNormalizationError,
    SnapshotNotFoundError,
    SnapshotPersistenceError,
    SnapshotPricingError,
)
from app.services.snapshots.models import (
    PricingSnapshot,
    SnapshotBundle,
    SnapshotSourceType,
)
from app.services.snapshots.repository import SnapshotRepository

logger = logging.getLogger("app.services.snapshots")


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


@asynccontextmanager
async def _atomic_transaction(session: AsyncSession) -> AsyncIterator[None]:
    """Run DB operations atomically via begin() or a SAVEPOINT if already in a transaction."""
    if session.in_transaction():
        async with session.begin_nested():
            yield
    else:
        async with session.begin():
            yield


class SnapshotService:
    """Orchestrates immutable CGV source snapshots and derived pricing snapshots.

    Responsibilities:
    - Fetch read-only seat maps through CGVSessionManager (never purchase/order APIs).
    - Normalize upstream responses via CGVNormalizer.
    - Calculate prices via PricingService using a single consistent PricingConfig snapshot.
    - Persist immutable CGVSourceSnapshot and PricingSnapshot records atomically.
    - Refresh pricing on existing source snapshots without re-fetching CGV data.
    """

    def __init__(
        self,
        *,
        session_manager: CGVSessionManager,
        normalizer: CGVNormalizer,
        pricing_service: PricingService,
        pricing_config_repo: PricingConfigRepository,
        snapshot_repo: SnapshotRepository,
        room_resolution_service: RoomResolutionService | None = None,
        schedule_bridge: CGVScheduleBridge | None = None,
        cgv_room_resolution_service: CGVRoomResolutionService | None = None,
    ) -> None:
        self._session_manager = session_manager
        self._normalizer = normalizer
        self._pricing_service = pricing_service
        self._pricing_config_repo = pricing_config_repo
        self._snapshot_repo = snapshot_repo
        self._room_resolution_service = room_resolution_service
        self._schedule_bridge = schedule_bridge
        self._cgv_room_resolution_service = cgv_room_resolution_service

    async def fetch_and_create_snapshot(
        self,
        session: AsyncSession,
        *,
        cinema_id: str | int,
        session_id: str | int,
        show_date: str,
        cgv_room_label: str | None = None,
        retrieved_at: datetime | None = None,
        pricing_calculated_at: datetime | None = None,
    ) -> SnapshotBundle:
        """Fetch a fresh CGV seat map, normalize it, calculate prices, and persist both snapshots.

        Upstream CGV retrieval (schedule lookup + seatmap fetch) and normalization occur
        strictly outside the database transaction so network latency never holds DB locks
        and DB failures never cause duplicate CGV fetches.
        Source snapshot, pricing snapshot, and room context are persisted atomically together.
        """
        cinema_id_str = str(cinema_id)
        session_id_str = str(session_id)

        # 1a. Authoritative server-side schedule lookup (outside DB transaction)
        schedule_lookup = None
        diagnostic_warnings: list[str] = []
        authoritative_room_label: str | None = None
        client_hint = (
            cgv_room_label.strip()
            if isinstance(cgv_room_label, str) and cgv_room_label.strip()
            else None
        )

        if self._schedule_bridge is not None:
            schedule_lookup = await self._schedule_bridge.lookup_session_room(
                cinema_id=cinema_id_str,
                session_id=session_id_str,
                show_date=show_date,
            )
            if schedule_lookup.status == ScheduleRoomLookupStatus.FOUND:
                authoritative_room_label = schedule_lookup.raw_cgv_room_label
                if (
                    client_hint is not None
                    and authoritative_room_label is not None
                    and client_hint != authoritative_room_label.strip()
                ):
                    logger.warning(
                        "Client-supplied room label %r disagrees with authoritative schedule label %r "
                        "(cinema_id=%s, session_id=%s); using server-derived label.",
                        client_hint,
                        authoritative_room_label,
                        cinema_id_str,
                        session_id_str,
                    )
                    diagnostic_warnings.append("CLIENT_ROOM_LABEL_MISMATCH")
            else:
                diagnostic_warnings.extend(schedule_lookup.warnings)
                if client_hint is not None:
                    logger.warning(
                        "Ignoring client-supplied room label %r because authoritative schedule lookup "
                        "did not return a room label (status=%s, cinema_id=%s, session_id=%s).",
                        client_hint,
                        schedule_lookup.status.value,
                        cinema_id_str,
                        session_id_str,
                    )
                    diagnostic_warnings.append("CLIENT_ROOM_LABEL_IGNORED_UNTRUSTED")

        # 1b. Upstream read-only seatmap retrieval (outside DB transaction)
        try:
            raw_seatmap = await self._session_manager.get_seatmap_with_session(
                cinema_id=cinema_id_str,
                date=show_date,
                session_id=session_id_str,
            )
        except CGVIntegrationError:
            logger.warning(
                "CGV upstream seat-map retrieval failed (cinema_id=%s, session_id=%s, show_date=%s).",
                cinema_id_str,
                session_id_str,
                show_date,
            )
            raise

        retrieved_ts = _ensure_utc(retrieved_at or datetime.now(timezone.utc))

        # 2. Pure deterministic normalization (outside DB transaction)
        try:
            normalized_seatmap = self._normalizer.normalize_seatmap(
                raw_seatmap,
                cinema_id=cinema_id_str,
                session_id=session_id_str,
                show_date=show_date,
            )
        except Exception as exc:
            logger.error(
                "Seat-map normalization failed (cinema_id=%s, session_id=%s, show_date=%s).",
                cinema_id_str,
                session_id_str,
                show_date,
            )
            raise SnapshotNormalizationError(
                f"Failed to normalize CGV seat map for cinema_id={cinema_id_str}, session_id={session_id_str}."
            ) from exc

        # 3. Atomic DB transaction: read active pricing config once, calculate, persist snapshots + room context
        room_resolution: CGVRoomResolutionResult | None = None
        try:
            async with _atomic_transaction(session):
                pricing_config = await self._pricing_config_repo.get_active_config(
                    session
                )
                calc_ts = _ensure_utc(
                    pricing_calculated_at or datetime.now(timezone.utc)
                )
                if pricing_config is not None:
                    try:
                        pricing_result = self._pricing_service.calculate_seatmap(
                            normalized_seatmap,
                            pricing_config,
                            pricing_calculated_at=calc_ts,
                        )
                    except Exception as exc:
                        raise SnapshotPricingError(
                            f"Pricing calculation failed for pricing_version={pricing_config.pricing_version}."
                        ) from exc
                else:
                    pricing_result = self._pricing_service.create_baseline_result(
                        normalized_seatmap,
                        pricing_calculated_at=calc_ts,
                    )

                source_snapshot = await self._snapshot_repo.create_source_snapshot(
                    session,
                    cinema_id=cinema_id_str,
                    session_id=session_id_str,
                    show_date=show_date,
                    retrieved_at=retrieved_ts,
                    seatmap=normalized_seatmap,
                )
                pricing_snapshot = await self._snapshot_repo.create_pricing_snapshot(
                    session,
                    source_snapshot_id=source_snapshot.snapshot_id,
                    pricing_result=pricing_result,
                    source_type=SnapshotSourceType.CGV_FETCH,
                )
                room_context = None
                if self._room_resolution_service is not None:
                    if (
                        self._schedule_bridge is not None
                        and self._cgv_room_resolution_service is not None
                    ):
                        if authoritative_room_label is not None:
                            cgv_res = await self._cgv_room_resolution_service.resolve_room_label(
                                session,
                                cinema_id=cinema_id_str,
                                raw_cgv_room_label=authoritative_room_label,
                            )
                            if diagnostic_warnings:
                                merged = tuple(
                                    dict.fromkeys(
                                        (*cgv_res.warnings, *diagnostic_warnings)
                                    )
                                )
                                cgv_res = cgv_res.model_copy(
                                    update={"warnings": merged}
                                )
                        else:
                            merged = tuple(dict.fromkeys(diagnostic_warnings))
                            reason = (
                                schedule_lookup.reason
                                if schedule_lookup is not None
                                else "No authoritative room label available from CGV schedule."
                            )
                            cgv_res = CGVRoomResolutionResult(
                                outcome=RoomLabelResolutionOutcome.UNRESOLVED,
                                cinema_id=cinema_id_str,
                                raw_cgv_room_label="",
                                normalized_key="",
                                match_method=RoomResolutionMatchMethod.NONE,
                                confidence_score=0.0,
                                warnings=merged,
                                reason=reason,
                            )
                        room_resolution = cgv_res
                        resolution = await self._room_resolution_service.persist_snapshot_room_context(
                            session,
                            source_snapshot_id=source_snapshot.snapshot_id,
                            cinema_id=cinema_id_str,
                            session_id=session_id_str,
                            show_date=show_date,
                            resolution_result=cgv_res,
                            cgv_room_label=authoritative_room_label,
                        )
                        room_context = resolution.context
                    else:
                        resolution = await self._room_resolution_service.create_snapshot_room_context(
                            session,
                            source_snapshot_id=source_snapshot.snapshot_id,
                            cinema_id=cinema_id_str,
                            session_id=session_id_str,
                            show_date=show_date,
                            cgv_room_label=cgv_room_label,
                        )
                        room_context = resolution.context
        except SnapshotError:
            raise
        except SQLAlchemyError as exc:
            logger.error(
                "Database persistence failed during snapshot creation (cinema_id=%s, session_id=%s).",
                cinema_id_str,
                session_id_str,
            )
            raise SnapshotPersistenceError(
                "Failed to persist CGV source and pricing snapshots atomically."
            ) from exc

        logger.info(
            "Created snapshot bundle (cinema_id=%s, session_id=%s, source_snapshot_id=%s, "
            "pricing_snapshot_id=%s, pricing_version=%s, source_type=%s).",
            cinema_id_str,
            session_id_str,
            source_snapshot.snapshot_id,
            pricing_snapshot.pricing_snapshot_id,
            pricing_snapshot.pricing_version,
            pricing_snapshot.source_type.value,
        )
        return SnapshotBundle(
            source_snapshot=source_snapshot,
            pricing_snapshot=pricing_snapshot,
            room_context=room_context,
            room_resolution=room_resolution,
        )

    async def refresh_pricing(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        pricing_calculated_at: datetime | None = None,
    ) -> SnapshotBundle:
        """Recalculate and persist a new pricing snapshot for an existing CGV source snapshot.

        Never calls CGV APIs. Preserves the existing CGV source snapshot, its original
        retrieved_at timestamp, and all previously persisted historical pricing snapshots.
        """
        try:
            async with _atomic_transaction(session):
                source_snapshot = await self._snapshot_repo.get_source_snapshot(
                    session, source_snapshot_id
                )
                if source_snapshot is None:
                    raise SnapshotNotFoundError(
                        f"CGV source snapshot {source_snapshot_id} not found."
                    )

                pricing_config = await self._pricing_config_repo.get_active_config(
                    session
                )
                calc_ts = _ensure_utc(
                    pricing_calculated_at or datetime.now(timezone.utc)
                )
                if pricing_config is not None:
                    try:
                        pricing_result = self._pricing_service.calculate_seatmap(
                            source_snapshot.seatmap,
                            pricing_config,
                            pricing_calculated_at=calc_ts,
                        )
                    except Exception as exc:
                        raise SnapshotPricingError(
                            f"Pricing refresh calculation failed for pricing_version={pricing_config.pricing_version}."
                        ) from exc
                else:
                    pricing_result = self._pricing_service.create_baseline_result(
                        source_snapshot.seatmap,
                        pricing_calculated_at=calc_ts,
                    )

                pricing_snapshot = await self._snapshot_repo.create_pricing_snapshot(
                    session,
                    source_snapshot_id=source_snapshot.snapshot_id,
                    pricing_result=pricing_result,
                    source_type=SnapshotSourceType.PRICING_REFRESH,
                )
                room_context = None
                if self._room_resolution_service is not None:
                    resolution = await self._room_resolution_service.get_resolution_for_snapshot(
                        session, source_snapshot_id=source_snapshot.snapshot_id
                    )
                    room_context = resolution.context if resolution is not None else None
        except SnapshotError:
            raise
        except SQLAlchemyError as exc:
            logger.error(
                "Database persistence failed during pricing refresh (source_snapshot_id=%s).",
                source_snapshot_id,
            )
            raise SnapshotPersistenceError(
                f"Failed to persist refreshed pricing snapshot for source_snapshot_id={source_snapshot_id}."
            ) from exc

        logger.info(
            "Refreshed pricing snapshot (cinema_id=%s, session_id=%s, source_snapshot_id=%s, "
            "pricing_snapshot_id=%s, pricing_version=%s, source_type=%s).",
            source_snapshot.cinema_id,
            source_snapshot.session_id,
            source_snapshot.snapshot_id,
            pricing_snapshot.pricing_snapshot_id,
            pricing_snapshot.pricing_version,
            pricing_snapshot.source_type.value,
        )
        return SnapshotBundle(
            source_snapshot=source_snapshot,
            pricing_snapshot=pricing_snapshot,
            room_context=room_context,
        )

    async def get_snapshot(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        pricing_version: int | None = None,
    ) -> SnapshotBundle:
        """Retrieve a CGV source snapshot paired with its latest applicable pricing snapshot.

        When multiple pricing snapshots exist for the source snapshot, selects the latest
        ordered by (pricing_calculated_at DESC, created_at DESC, id DESC). If pricing_version
        is provided, selects the latest pricing snapshot for that exact version.
        """
        try:
            source_snapshot = await self._snapshot_repo.get_source_snapshot(
                session, source_snapshot_id
            )
            if source_snapshot is None:
                raise SnapshotNotFoundError(
                    f"CGV source snapshot {source_snapshot_id} not found."
                )

            pricing_snapshot = await self._snapshot_repo.get_latest_pricing_snapshot(
                session, source_snapshot_id, pricing_version=pricing_version
            )
            if pricing_snapshot is None:
                if pricing_version is not None:
                    raise SnapshotNotFoundError(
                        f"No pricing snapshot found for source_snapshot_id={source_snapshot_id} "
                        f"with pricing_version={pricing_version}."
                    )
                raise SnapshotNotFoundError(
                    f"No pricing snapshot found for source_snapshot_id={source_snapshot_id}."
                )
            room_context = await self._load_persisted_room_context(
                session, source_snapshot.snapshot_id
            )
        except SnapshotError:
            raise
        except SQLAlchemyError as exc:
            raise SnapshotPersistenceError(
                f"Failed to retrieve snapshot {source_snapshot_id}."
            ) from exc

        return SnapshotBundle(
            source_snapshot=source_snapshot,
            pricing_snapshot=pricing_snapshot,
            room_context=room_context,
        )

    async def _load_persisted_room_context(
        self, session: AsyncSession, source_snapshot_id: UUID
    ):
        """Load persisted SnapshotRoomContext purely from DB (never calls CGV)."""
        if self._room_resolution_service is None:
            return None
        resolution = await self._room_resolution_service.get_resolution_for_snapshot(
            session, source_snapshot_id=source_snapshot_id
        )
        return resolution.context if resolution is not None else None

    async def get_pricing_snapshot(
        self,
        session: AsyncSession,
        *,
        pricing_snapshot_id: UUID,
    ) -> SnapshotBundle:
        """Retrieve an exact historical pricing snapshot paired with its parent source snapshot."""
        try:
            pricing_snapshot = await self._snapshot_repo.get_pricing_snapshot(
                session, pricing_snapshot_id
            )
            if pricing_snapshot is None:
                raise SnapshotNotFoundError(
                    f"Pricing snapshot {pricing_snapshot_id} not found."
                )

            source_snapshot = await self._snapshot_repo.get_source_snapshot(
                session, pricing_snapshot.source_snapshot_id
            )
            if source_snapshot is None:
                raise SnapshotNotFoundError(
                    f"Parent CGV source snapshot {pricing_snapshot.source_snapshot_id} not found."
                )
            room_context = await self._load_persisted_room_context(
                session, source_snapshot.snapshot_id
            )
        except SnapshotError:
            raise
        except SQLAlchemyError as exc:
            raise SnapshotPersistenceError(
                f"Failed to retrieve pricing snapshot {pricing_snapshot_id}."
            ) from exc

        return SnapshotBundle(
            source_snapshot=source_snapshot,
            pricing_snapshot=pricing_snapshot,
            room_context=room_context,
        )

    async def list_pricing_snapshots(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
    ) -> tuple[PricingSnapshot, ...]:
        """List all immutable pricing snapshots for a source snapshot, newest first."""
        try:
            source_snapshot = await self._snapshot_repo.get_source_snapshot(
                session, source_snapshot_id
            )
            if source_snapshot is None:
                raise SnapshotNotFoundError(
                    f"CGV source snapshot {source_snapshot_id} not found."
                )
            return await self._snapshot_repo.list_pricing_snapshots(
                session, source_snapshot_id
            )
        except SnapshotError:
            raise
        except SQLAlchemyError as exc:
            raise SnapshotPersistenceError(
                f"Failed to list pricing snapshots for source_snapshot_id={source_snapshot_id}."
            ) from exc

    async def get_latest_snapshot_for_showtime(
        self,
        session: AsyncSession,
        *,
        cinema_id: str | int,
        session_id: str | int,
        show_date: str,
    ) -> SnapshotBundle | None:
        """Retrieve the latest source snapshot and its latest pricing snapshot for a showtime."""
        try:
            source_snapshot = (
                await self._snapshot_repo.get_latest_source_snapshot_for_showtime(
                    session,
                    cinema_id=str(cinema_id),
                    session_id=str(session_id),
                    show_date=show_date,
                )
            )
            if source_snapshot is None:
                return None

            pricing_snapshot = await self._snapshot_repo.get_latest_pricing_snapshot(
                session, source_snapshot.snapshot_id
            )
            if pricing_snapshot is None:
                raise SnapshotNotFoundError(
                    f"Latest source snapshot {source_snapshot.snapshot_id} has no pricing snapshot."
                )
            room_context = await self._load_persisted_room_context(
                session, source_snapshot.snapshot_id
            )
        except SnapshotError:
            raise
        except SQLAlchemyError as exc:
            raise SnapshotPersistenceError(
                f"Failed to retrieve latest snapshot for cinema_id={cinema_id}, session_id={session_id}."
            ) from exc

        return SnapshotBundle(
            source_snapshot=source_snapshot,
            pricing_snapshot=pricing_snapshot,
            room_context=room_context,
        )
