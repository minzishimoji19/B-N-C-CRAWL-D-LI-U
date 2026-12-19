"""Read-only ViewerService assembling historical 3D viewer & 2D fallback descriptors."""

from datetime import datetime, timedelta, timezone
import logging
import math
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.capability_token import CapabilityTokenConfigError
from app.assets.delivery import (
    AssetDeliveryError,
    issue_historical_snapshot_asset_token,
)
from app.core.config import Settings
from app.repositories.publication_repository import PublicationRepository
from app.repositories.room_model_repository import RoomModelRepository
from app.repositories.room_repository import RoomRepository
from app.repositories.seat_anchor_repository import SeatAnchorRepository
from app.repositories.seat_mapping_repository import SeatMappingRepository
from app.repositories.snapshot_room_context_repository import (
    SnapshotRoomContextRepository,
)
from app.schemas.seatmap_snapshots import SeatMapSnapshotData
from app.schemas.viewer import (
    VIEWER_SCHEMA_VERSION,
    QuaternionSchema,
    SeatMappingCompleteness,
    SeatmapSourceStatus,
    Vec3Schema,
    ViewerCoordinateSystemSchema,
    ViewerData,
    ViewerFallbackReason,
    ViewerFallbackSchema,
    ViewerModelSchema,
    ViewerRenderMode,
    ViewerRoomContextSchema,
    ViewerSeatMappingStatus,
    ViewerSeatSchema,
    ViewerSnapshotSchema,
    ViewerSweetBoxPairSchema,
)
from app.services.rooms.models import (
    CinemaRoom,
    ModelVersionStatus,
    RoomModelPublication,
    RoomModelVersion,
    RoomResolutionStatus,
    RoomSeatAnchor,
    RoomSeatMapping,
    SnapshotRoomContext,
)
from app.services.snapshots.exceptions import (
    SnapshotNotFoundError,
    SnapshotPersistenceError,
)
from app.services.snapshots.models import SnapshotBundle
from app.services.snapshots.repository import SnapshotRepository
from app.storage.base import AssetStorageProvider, PermanentKey
from app.storage.exceptions import AssetNotFoundError, StorageIOError

logger = logging.getLogger("app.services.viewer")


def _is_valid_transform(
    px: float, py: float, pz: float,
    qx: float, qy: float, qz: float, qw: float,
) -> bool:
    """Validate that coordinates are finite and unit quaternion is normalized within 2% tolerance."""
    if not (math.isfinite(px) and math.isfinite(py) and math.isfinite(pz)):
        return False
    if not (math.isfinite(qx) and math.isfinite(qy) and math.isfinite(qz) and math.isfinite(qw)):
        return False
    norm_sq = qx * qx + qy * qy + qz * qz + qw * qw
    return 0.98 <= norm_sq <= 1.02


def _extract_safe_resolution_warning(context: SnapshotRoomContext | None) -> str | None:
    """Derive a sanitized, non-administrative resolution warning code if applicable."""
    if context is None:
        return "ROOM_CONTEXT_MISSING"
    if context.resolution_status != RoomResolutionStatus.RESOLVED:
        return f"ROOM_{context.resolution_status.value}"
    res_meta = context.metadata.get("resolution") if isinstance(context.metadata, dict) else None
    if isinstance(res_meta, dict) and res_meta.get("mapping_type") == "SYSTEM_MIGRATED":
        return "SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE"
    return None


def _build_coordinate_system(version: RoomModelVersion | None) -> ViewerCoordinateSystemSchema:
    """Build the canonical coordinate system descriptor without silently transforming anchor data."""
    if version is None:
        return ViewerCoordinateSystemSchema()
    stored = dict(version.coordinate_system)
    origin = str(stored.get("origin") or "SCREEN_BOTTOM_CENTER")
    return ViewerCoordinateSystemSchema(
        origin_convention=origin,
        stored_metadata=stored,
    )


class ViewerService:
    """Strictly read-only service producing 3D viewer and 2D fallback payloads.

    CRITICAL INVARIANTS:
    - Never calls external CGV APIs.
    - Never mutates database state or creates/publishes models.
    - Never re-runs room resolution against current mappings.
    - Never substitutes latest snapshot or current publication for historical records.
    - Performs O(1) batched database queries (zero N+1 per-seat queries).
    - Never logs capability tokens or exposes internal filesystem paths.
    """

    def __init__(
        self,
        *,
        settings: Settings,
        storage_provider: AssetStorageProvider,
        snapshot_repo: SnapshotRepository | None = None,
        context_repo: SnapshotRoomContextRepository | None = None,
        room_repo: RoomRepository | None = None,
        model_repo: RoomModelRepository | None = None,
        publication_repo: PublicationRepository | None = None,
        anchor_repo: SeatAnchorRepository | None = None,
        seat_mapping_repo: SeatMappingRepository | None = None,
    ) -> None:
        self._settings = settings
        self._storage_provider = storage_provider
        self._snapshot_repo = snapshot_repo or SnapshotRepository()
        self._context_repo = context_repo or SnapshotRoomContextRepository()
        self._room_repo = room_repo or RoomRepository()
        self._model_repo = model_repo or RoomModelRepository()
        self._pub_repo = publication_repo or PublicationRepository()
        self._anchor_repo = anchor_repo or SeatAnchorRepository()
        self._seat_mapping_repo = seat_mapping_repo or SeatMappingRepository()

    async def get_viewer_descriptor(
        self,
        session: AsyncSession,
        *,
        source_snapshot_id: UUID,
        now: datetime | None = None,
    ) -> ViewerData:
        """Assemble the complete 3D viewer & 2D fallback descriptor for a persisted snapshot."""
        try:
            source_snapshot = await self._snapshot_repo.get_source_snapshot(
                session, source_snapshot_id
            )
            if source_snapshot is None:
                raise SnapshotNotFoundError(
                    f"CGV source snapshot {source_snapshot_id} not found."
                )

            pricing_snapshot = await self._snapshot_repo.get_latest_pricing_snapshot(
                session, source_snapshot_id
            )
            if pricing_snapshot is None:
                raise SnapshotNotFoundError(
                    f"No pricing snapshot found for source_snapshot_id={source_snapshot_id}."
                )

            context = await self._context_repo.get_by_source_snapshot_id(
                session, source_snapshot_id
            )

            room: CinemaRoom | None = None
            publication: RoomModelPublication | None = None
            version: RoomModelVersion | None = None
            model_available = False
            asset_url: str | None = None
            asset_token_expires_at: datetime | None = None
            fallback_reason = ViewerFallbackReason.NONE

            if context is None or context.resolution_status in (
                RoomResolutionStatus.UNRESOLVED,
                RoomResolutionStatus.UNREGISTERED,
            ):
                fallback_reason = ViewerFallbackReason.ROOM_UNRESOLVED
            elif context.resolution_status == RoomResolutionStatus.AMBIGUOUS:
                fallback_reason = ViewerFallbackReason.ROOM_AMBIGUOUS
            elif context.resolution_status == RoomResolutionStatus.CONFLICT:
                fallback_reason = ViewerFallbackReason.ROOM_CONFLICT
            elif context.resolved_room_id is None:
                fallback_reason = ViewerFallbackReason.ROOM_UNRESOLVED
            else:
                room = await self._room_repo.get_by_id(session, context.resolved_room_id)
                if room is None or room.cinema_id != source_snapshot.cinema_id:
                    room = None
                    fallback_reason = ViewerFallbackReason.MODEL_NOT_FOUND
                elif (
                    context.publication_id is None
                    or context.resolved_model_version_id is None
                ):
                    fallback_reason = ViewerFallbackReason.MODEL_NOT_PUBLISHED
                else:
                    publication = await self._pub_repo.get_by_id(
                        session, context.publication_id
                    )
                    version = await self._model_repo.get_version_by_id(
                        session, context.resolved_model_version_id
                    )
                    if publication is None or version is None:
                        fallback_reason = ViewerFallbackReason.MODEL_NOT_FOUND
                    elif version.status not in (
                        ModelVersionStatus.VALIDATED,
                        ModelVersionStatus.DEPRECATED,
                    ):
                        fallback_reason = ViewerFallbackReason.MODEL_NOT_VALIDATED
                    elif (
                        context.resolved_room_id != version.room_id
                        or publication.room_id != version.room_id
                        or publication.model_version_id != version.id
                        or context.created_at is None
                        or publication.effective_from > context.created_at
                        or (
                            publication.effective_to is not None
                            and context.created_at >= publication.effective_to
                        )
                    ):
                        fallback_reason = ViewerFallbackReason.PUBLICATION_NOT_EFFECTIVE
                    else:
                        # Verify physical storage existence & integrity before minting capability URL
                        asset_ok = await self._verify_asset_in_storage(version)
                        if not asset_ok:
                            fallback_reason = ViewerFallbackReason.ASSET_UNAVAILABLE
                        else:
                            issued_at = now or datetime.now(timezone.utc)
                            try:
                                _ver_id, token = (
                                    await issue_historical_snapshot_asset_token(
                                        session,
                                        snapshot_id=source_snapshot_id,
                                        secret=self._settings.ASSET_CAPABILITY_SECRET,
                                        ttl_seconds=self._settings.ASSET_CAPABILITY_TTL_SECONDS,
                                        now=issued_at,
                                    )
                                )
                            except (
                                CapabilityTokenConfigError,
                                AssetDeliveryError,
                            ):
                                fallback_reason = ViewerFallbackReason.ASSET_UNAVAILABLE
                            else:
                                model_available = True
                                asset_url = (
                                    f"{self._settings.API_V1_PREFIX}"
                                    f"/assets/room-model-versions/{version.id}?token={token}"
                                )
                                asset_token_expires_at = issued_at + timedelta(
                                    seconds=self._settings.ASSET_CAPABILITY_TTL_SECONDS
                                )

            # Batched O(1) loading of active anchors & seat mappings only when model is authorized
            anchors_by_id: dict[UUID, RoomSeatAnchor] = {}
            mappings_by_areacode: dict[str, RoomSeatMapping] = {}
            if model_available and version is not None:
                anchors = await self._anchor_repo.list_by_model_version(
                    session, version.id, active_only=True
                )
                mappings = await self._seat_mapping_repo.list_by_model_version(
                    session, version.id
                )
                anchors_by_id = {
                    a.id: a
                    for a in anchors
                    if a.model_version_id == version.id and a.is_active
                }
                mappings_by_areacode = {
                    m.cgv_areacode: m
                    for m in mappings
                    if m.model_version_id == version.id
                }
        except SnapshotNotFoundError:
            raise
        except SQLAlchemyError as exc:
            logger.error(
                "Database error while building 3D viewer descriptor (source_snapshot_id=%s).",
                source_snapshot_id,
            )
            raise SnapshotPersistenceError(
                f"Failed to retrieve viewer descriptor for snapshot {source_snapshot_id}."
            ) from exc

        # Match actual CGV seats (never layout placeholders) strictly by areacode within exact version
        viewer_seats: list[ViewerSeatSchema] = []
        used_anchor_ids: set[UUID] = set()
        mapped_seat_ids: set[str] = set()
        seen_area_codes: set[str] = set()
        mapped_count = 0

        for seat in pricing_snapshot.pricing_result.seats:
            anchor_id: UUID | None = None
            anchor_key: str | None = None
            position: Vec3Schema | None = None
            rotation: QuaternionSchema | None = None
            mapping_confidence = None

            if not seat.area_code or not seat.area_code.strip():
                mapping_status = ViewerSeatMappingStatus.INVALID_IDENTITY
            elif seat.area_code in seen_area_codes:
                # Ambiguous duplicate area_code in snapshot: subsequent occurrences cannot be mapped in 3D
                mapping_status = ViewerSeatMappingStatus.UNMAPPED
            elif model_available and version is not None:
                seen_area_codes.add(seat.area_code)
                seat_map = mappings_by_areacode.get(seat.area_code)
                anchor = (
                    anchors_by_id.get(seat_map.anchor_id)
                    if seat_map is not None
                    else None
                )
                if (
                    seat_map is not None
                    and anchor is not None
                    and seat_map.model_version_id == version.id
                    and anchor.model_version_id == version.id
                    and anchor.is_active
                    and anchor.id not in used_anchor_ids
                    and _is_valid_transform(
                        anchor.position_x,
                        anchor.position_y,
                        anchor.position_z,
                        anchor.rotation_quaternion_x,
                        anchor.rotation_quaternion_y,
                        anchor.rotation_quaternion_z,
                        anchor.rotation_quaternion_w,
                    )
                ):
                    used_anchor_ids.add(anchor.id)
                    anchor_id = anchor.id
                    anchor_key = anchor.anchor_key
                    position = Vec3Schema(
                        x=anchor.position_x,
                        y=anchor.position_y,
                        z=anchor.position_z,
                    )
                    rotation = QuaternionSchema(
                        x=anchor.rotation_quaternion_x,
                        y=anchor.rotation_quaternion_y,
                        z=anchor.rotation_quaternion_z,
                        w=anchor.rotation_quaternion_w,
                    )
                    mapping_confidence = seat_map.mapping_confidence
                    mapping_status = ViewerSeatMappingStatus.MAPPED
                    mapped_count += 1
                    if seat.seat_id is not None:
                        mapped_seat_ids.add(seat.seat_id)
                else:
                    mapping_status = ViewerSeatMappingStatus.UNMAPPED
            else:
                if seat.area_code:
                    seen_area_codes.add(seat.area_code)
                mapping_status = ViewerSeatMappingStatus.UNMAPPED

            seat_number = str(seat.column)
            if seat.source_seat_id and seat.source_seat_id.strip():
                seat_number = seat.source_seat_id.strip()

            viewer_seats.append(
                ViewerSeatSchema(
                    seat_identity=seat.seat_id,
                    identity_source=seat.identity_source,
                    cgv_seat_id=seat.source_seat_id,
                    area_code=seat.area_code,
                    row_label=seat.row,
                    seat_number=seat_number,
                    column=seat.column,
                    source_order=seat.source_order,
                    seat_type=seat.seat_type,
                    availability_status=seat.seat_status,
                    is_priced=seat.is_priced,
                    is_selectable=seat.is_selectable,
                    original_price=seat.original_price,
                    applicable_delta=seat.applicable_delta,
                    selling_price=seat.selling_price,
                    currency=seat.currency,
                    couple_code=seat.couple_code,
                    color_hex=seat.color_hex,
                    mapping_status=mapping_status,
                    mapping_confidence=mapping_confidence,
                    anchor_id=anchor_id,
                    anchor_key=anchor_key,
                    position=position,
                    rotation=rotation,
                )
            )

        # Deterministic ordering of seats by source order, row label, and column
        viewer_seats.sort(key=lambda s: (s.source_order, s.row_label, s.column))

        total_real_seats = len(viewer_seats)
        unmapped_count = total_real_seats - mapped_count

        if not model_available:
            render_mode = ViewerRenderMode.TWO_D_FALLBACK
            mapping_completeness = SeatMappingCompleteness.NOT_APPLICABLE
        elif total_real_seats == 0 or mapped_count == total_real_seats:
            render_mode = ViewerRenderMode.THREE_D
            mapping_completeness = SeatMappingCompleteness.COMPLETE
            fallback_reason = ViewerFallbackReason.NONE
        elif mapped_count > 0:
            render_mode = ViewerRenderMode.THREE_D_PARTIAL
            mapping_completeness = SeatMappingCompleteness.PARTIAL
            fallback_reason = ViewerFallbackReason.SEAT_MAPPING_INCOMPLETE
        else:
            render_mode = ViewerRenderMode.THREE_D_PARTIAL
            mapping_completeness = SeatMappingCompleteness.EMPTY
            fallback_reason = ViewerFallbackReason.SEAT_MAPPING_INCOMPLETE

        # Sweet Box pairs preserving exact pricing from PricingSnapshot
        sweet_box_pairs_out = [
            ViewerSweetBoxPairSchema(
                couple_code=pair.couple_code,
                seat_ids=pair.seat_ids,
                seat_identities=pair.seat_ids,
                original_pair_price=pair.original_pair_price,
                pair_delta=pair.pair_delta,
                selling_pair_price=pair.selling_pair_price,
                currency=pair.currency,
                mapped_seat_count=sum(
                    1 for sid in pair.seat_ids if sid in mapped_seat_ids
                ),
                all_seats_mapped=all(
                    sid in mapped_seat_ids for sid in pair.seat_ids
                ),
            )
            for pair in pricing_snapshot.pricing_result.sweet_box_pairs
        ]
        sweet_box_pairs_out.sort(key=lambda p: (p.couple_code, p.seat_identities))

        # Build 2D fallback row grid reusing existing SnapshotBundle -> SeatMapSnapshotData logic
        bundle = SnapshotBundle(
            source_snapshot=source_snapshot,
            pricing_snapshot=pricing_snapshot,
            room_context=context,
        )
        rows_2d = SeatMapSnapshotData.from_bundle(bundle).rows

        source_status = (
            SeatmapSourceStatus.PARTIAL_WARNINGS
            if source_snapshot.diagnostics.warnings
            else SeatmapSourceStatus.OK
        )

        snapshot_schema = ViewerSnapshotSchema(
            snapshot_id=source_snapshot.snapshot_id,
            pricing_snapshot_id=pricing_snapshot.pricing_snapshot_id,
            cinema_id=source_snapshot.cinema_id,
            session_id=source_snapshot.session_id,
            show_date=source_snapshot.show_date,
            captured_at=source_snapshot.retrieved_at,
            pricing_calculated_at=pricing_snapshot.pricing_calculated_at,
            pricing_version=pricing_snapshot.pricing_version,
            pricing_model=pricing_snapshot.pricing_model,
            currency=pricing_snapshot.currency,
            seatmap_source_status=source_status,
        )

        room_context_schema = ViewerRoomContextSchema(
            resolution_status=(
                context.resolution_status
                if context is not None
                else RoomResolutionStatus.UNRESOLVED
            ),
            resolved_room_id=room.id if room is not None else None,
            room_display_name=room.display_name if room is not None else None,
            room_label=context.cgv_room_label if context is not None else None,
            screen_type=room.screen_type if room is not None else None,
            resolution_warning=_extract_safe_resolution_warning(context),
        )

        model_schema = (
            ViewerModelSchema(
                model_available=True,
                room_model_id=version.room_model_id,
                model_version_id=version.id,
                publication_id=publication.id,
                model_status=version.status,
                model_version_number=version.version_number,
                asset_url=asset_url,
                asset_token_expires_at=asset_token_expires_at,
                asset_sha256=version.asset_sha256,
                asset_size_bytes=version.asset_file_size_bytes,
                asset_format=version.asset_format,
            )
            if (model_available and version is not None and publication is not None)
            else ViewerModelSchema(model_available=False)
        )

        return ViewerData(
            schema_version=VIEWER_SCHEMA_VERSION,
            snapshot=snapshot_schema,
            room_context=room_context_schema,
            model=model_schema,
            coordinate_system=_build_coordinate_system(
                version if model_available else None
            ),
            fallback=ViewerFallbackSchema(
                render_mode=render_mode,
                fallback_reason=fallback_reason,
                mapping_completeness=mapping_completeness,
                total_real_seats=total_real_seats,
                mapped_seat_count=mapped_count,
                unmapped_seat_count=unmapped_count,
            ),
            seats=viewer_seats,
            sweet_box_pairs=sweet_box_pairs_out,
            rows=rows_2d,
        )

    async def _verify_asset_in_storage(self, version: RoomModelVersion) -> bool:
        """Verify physical GLB existence, byte size, and SHA-256 checksum without leaking paths."""
        try:
            key = PermanentKey(version.asset_uri)
            if not await self._storage_provider.exists(key):
                return False
            meta = await self._storage_provider.get_metadata(key)
        except (ValueError, AssetNotFoundError, StorageIOError):
            return False

        return (
            meta.sha256_hash.lower() == version.asset_sha256.lower()
            and meta.file_size_bytes == version.asset_file_size_bytes
        )
