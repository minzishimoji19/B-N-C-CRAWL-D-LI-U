"""RoomAssetService coordinating staging, GLB validation, promotion, and reconciliation."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from datetime import datetime, timezone
import logging
import re
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.exceptions import (
    AssetCommitAmbiguousError,
    AssetPromotionError,
    AssetValidationFailedError,
)
from app.assets.schemas import (
    AssetMetadataInspection,
    AssetUploadResult,
    ReconciliationAction,
    ReconciliationItem,
    ReconciliationReport,
)
from app.db.models.room import (
    RoomModelPublicationRecord,
    RoomModelVersionRecord,
    SnapshotRoomContextRecord,
)
from app.exceptions.room_exceptions import (
    ModelVersionNotFoundError,
    RoomModelNotFoundError,
    RoomNotFoundError,
    RoomPersistenceError,
)
from app.repositories.publication_repository import PublicationRepository
from app.repositories.room_model_repository import RoomModelRepository
from app.repositories.room_repository import RoomRepository
from app.repositories.snapshot_room_context_repository import (
    SnapshotRoomContextRepository,
)
from app.services.rooms.models import AssetFormat, ModelVersionStatus, RoomModelVersion
from app.storage.base import (
    AssetScope,
    AssetStorageProvider,
    PermanentKey,
    StagingKey,
    build_permanent_key,
    build_staging_key,
)
from app.storage.exceptions import (
    AssetAlreadyExistsError,
    AssetNotFoundError,
    AssetStorageError,
)
from app.validation.glb_validator import GLBValidator
from app.validation.schemas import GLBValidationResult

logger = logging.getLogger(__name__)

_PERMANENT_KEY_PARSE_RE = re.compile(
    r"^models/(?P<cinema_id>[A-Za-z0-9_-]{1,32})/(?P<room_code>[A-Za-z0-9_-]{1,32})/v(?P<version>[1-9][0-9]{0,5})/model\.glb$"
)


class RoomAssetService:
    """Application service coordinating 3D room model asset lifecycle and reconciliation.

    Authoritative concurrency control uses PostgreSQL pessimistic row locks on
    `cinema_rooms.id` (`SELECT ... FOR UPDATE`), acquired before permanent asset
    promotion and held through database commit/rollback or reconciliation quarantine.
    """

    def __init__(
        self,
        *,
        storage_provider: AssetStorageProvider,
        glb_validator: GLBValidator | None = None,
        room_repo: RoomRepository | None = None,
        model_repo: RoomModelRepository | None = None,
        publication_repo: PublicationRepository | None = None,
        snapshot_context_repo: SnapshotRoomContextRepository | None = None,
        staging_ttl_seconds: int = 7200,
        permanent_orphan_grace_seconds: int = 3600,
    ) -> None:
        if staging_ttl_seconds < 0:
            raise ValueError("staging_ttl_seconds must be >= 0.")
        if permanent_orphan_grace_seconds < 0:
            raise ValueError("permanent_orphan_grace_seconds must be >= 0.")
        self._storage = storage_provider
        self._validator = glb_validator or GLBValidator()
        self._room_repo = room_repo or RoomRepository()
        self._model_repo = model_repo or RoomModelRepository()
        self._publication_repo = publication_repo or PublicationRepository()
        self._snapshot_context_repo = (
            snapshot_context_repo or SnapshotRoomContextRepository()
        )
        self._staging_ttl_seconds = staging_ttl_seconds
        self._permanent_orphan_grace_seconds = permanent_orphan_grace_seconds

    async def validate_staged_asset(
        self, staging_key: StagingKey
    ) -> GLBValidationResult:
        """Run two-tier GLB validation against a staged asset without modifying bytes."""
        return await self._validator.validate_stored_asset(self._storage, staging_key)

    async def upload_room_model_asset(
        self,
        session: AsyncSession,
        *,
        room_model_id: UUID,
        stream: AsyncIterator[bytes],
        coordinate_system: dict[str, Any],
        geometry_metadata: dict[str, Any] | None = None,
        verify_session_factory: Callable[
            [], AbstractAsyncContextManager[AsyncSession]
        ]
        | None = None,
    ) -> AssetUploadResult:
        """Stage, validate, promote, and register a new DRAFT RoomModelVersion.

        Transaction & Lock Order:
        1. Pass 1 (outside DB tx): Stream & SHA-256 hash into exclusive staging key.
        2. Pass 2 (outside DB tx): Run Tier 1 & Tier 2 GLB validation on staged file.
        3. Phase 3 (DB tx):
           - Verify RoomModel exists.
           - Acquire authoritative row lock on parent `cinema_rooms.id`.
           - Allocate next sequential `version_number`.
           - Derive server-side immutable `PermanentKey`.
           - Promote staged file to `PermanentKey` while holding room lock.
           - Persist DRAFT `RoomModelVersion` row.
           - Commit transaction (preserving asset if commit outcome is ambiguous).
           - Best-effort discard of staged file after confirmed commit.
        """
        upload_id = uuid4().hex
        staging_key = build_staging_key(upload_id)
        warnings: list[str] = []

        # Pass 1: Stage & hash outside DB transaction
        staged_meta = await self._storage.stage_stream(staging_key, stream)

        # Pass 2: Validate GLB outside DB transaction
        try:
            validation = await self._validator.validate_stored_asset(
                self._storage, staging_key
            )
        except BaseException:
            await self._safe_discard_staged(staging_key)
            raise

        if not validation.valid:
            await self._safe_discard_staged(staging_key)
            raise AssetValidationFailedError(validation)

        merged_geometry_meta: dict[str, Any] = dict(geometry_metadata or {})
        merged_geometry_meta["glb_validation"] = {
            "validation_level": validation.validation_level.value,
            "detected_glb_version": validation.detected_glb_version,
            "json_chunk_size_bytes": validation.json_chunk_size_bytes,
            "bin_chunk_size_bytes": validation.bin_chunk_size_bytes,
            "asset_version": validation.asset_version,
            "asset_min_version": validation.asset_min_version,
            "generator": validation.generator,
        }

        # Phase 3: Authoritative lock -> promote -> persist
        manages_tx = not session.in_transaction()
        promoted_key: PermanentKey | None = None
        locked_room_id: UUID | None = None
        allocated_version_number: int | None = None
        created_version: RoomModelVersion | None = None

        if manages_tx:
            await session.begin()

        try:
            if not manages_tx:
                savepoint = await session.begin_nested()
            else:
                savepoint = None

            try:
                model = await self._model_repo.get_model_by_id(session, room_model_id)
                if model is None:
                    raise RoomModelNotFoundError(
                        f"RoomModel {room_model_id} not found."
                    )

                # Authoritative parent room row lock (cinema_rooms.id)
                room = await self._room_repo.lock_for_update(session, model.room_id)
                if room is None:
                    raise RoomNotFoundError(
                        f"Cinema room {model.room_id} not found."
                    )
                locked_room_id = room.id

                next_version = await self._model_repo.get_next_version_number(
                    session, model.id
                )
                allocated_version_number = next_version
                permanent_key = build_permanent_key(
                    room.cinema_id, room.room_code, next_version
                )

                try:
                    stored_meta = await self._storage.promote(
                        staging_key, permanent_key
                    )
                except AssetAlreadyExistsError:
                    raise
                except AssetStorageError as exc:
                    raise AssetPromotionError(
                        f"Failed to promote staged asset to {permanent_key}: {exc}"
                    ) from exc

                promoted_key = permanent_key

                if stored_meta.sha256_hash != staged_meta.sha256_hash:
                    raise AssetPromotionError(
                        "Promoted asset SHA-256 diverged from staged asset SHA-256."
                    )

                created_version = await self._model_repo.create_version(
                    session,
                    room_model_id=model.id,
                    room_id=room.id,
                    version_number=next_version,
                    asset_uri=str(permanent_key),
                    asset_file_size_bytes=stored_meta.file_size_bytes,
                    asset_sha256=stored_meta.sha256_hash,
                    coordinate_system=coordinate_system,
                    geometry_metadata=merged_geometry_meta,
                    asset_format=AssetFormat.GLB,
                    status=ModelVersionStatus.DRAFT,
                )

                if savepoint is not None:
                    await savepoint.commit()
            except BaseException as exc:
                # Confirmed pre-commit failure: roll back DB and safely quarantine promoted file
                if savepoint is not None:
                    await savepoint.rollback()
                elif manages_tx:
                    await session.rollback()

                if promoted_key is not None:
                    await self._safe_quarantine(
                        promoted_key, reason="confirmed_pre_commit_rollback"
                    )
                await self._safe_discard_staged(staging_key)

                if isinstance(
                    exc,
                    (
                        RoomModelNotFoundError,
                        RoomNotFoundError,
                        AssetAlreadyExistsError,
                        AssetPromotionError,
                    ),
                ):
                    raise
                if isinstance(exc, IntegrityError):
                    raise RoomPersistenceError(
                        "Database integrity constraint failed during model version creation."
                    ) from exc
                if isinstance(exc, SQLAlchemyError):
                    raise RoomPersistenceError(
                        "Database persistence error during model version creation."
                    ) from exc
                raise

            if manages_tx:
                try:
                    await session.commit()
                except Exception as commit_exc:
                    # AMBIGUOUS COMMIT OUTCOME: NEVER delete or quarantine promoted_key!
                    assert promoted_key is not None
                    assert locked_room_id is not None
                    assert allocated_version_number is not None

                    recovered = await self._verify_ambiguous_commit(
                        verify_session_factory=verify_session_factory,
                        room_model_id=room_model_id,
                        version_number=allocated_version_number,
                        expected_asset_uri=str(promoted_key),
                    )
                    if recovered is not None:
                        staging_cleaned = await self._safe_discard_staged(staging_key)
                        if not staging_cleaned:
                            warnings.append(
                                "Staged asset cleanup failed after recovered commit; reconciler will clean up."
                            )
                        return AssetUploadResult(
                            version=recovered,
                            validation=validation,
                            permanent_key=str(promoted_key),
                            staging_cleaned=staging_cleaned,
                            warnings=tuple(warnings),
                        )

                    logger.error(
                        "Ambiguous DB commit after promoting %s; preserving asset for reconciliation.",
                        promoted_key,
                    )
                    raise AssetCommitAmbiguousError(
                        f"Database commit outcome uncertain after promoting {promoted_key}; asset preserved.",
                        permanent_key=str(promoted_key),
                        room_id=locked_room_id,
                        version_number=allocated_version_number,
                    ) from commit_exc
        except BaseException:
            raise

        assert created_version is not None
        assert promoted_key is not None

        # Best-effort staging cleanup after confirmed DB commit
        staging_cleaned = await self._safe_discard_staged(staging_key)
        if not staging_cleaned:
            warnings.append(
                "Staged asset cleanup failed after commit; reconciler will clean up expired staging file."
            )

        return AssetUploadResult(
            version=created_version,
            validation=validation,
            permanent_key=str(promoted_key),
            staging_cleaned=staging_cleaned,
            warnings=tuple(warnings),
        )

    async def inspect_version_asset(
        self, session: AsyncSession, version_id: UUID
    ) -> AssetMetadataInspection:
        """Inspect persisted version asset metadata against physical storage."""
        version = await self._model_repo.get_version_by_id(session, version_id)
        if version is None:
            raise ModelVersionNotFoundError(
                f"RoomModelVersion {version_id} not found."
            )

        permanent_key = PermanentKey(version.asset_uri)
        exists = await self._storage.exists(permanent_key)
        if not exists:
            return AssetMetadataInspection(
                version_id=version.id,
                room_id=version.room_id,
                permanent_key=version.asset_uri,
                exists_in_storage=False,
                db_file_size_bytes=version.asset_file_size_bytes,
                db_sha256=version.asset_sha256,
                storage_file_size_bytes=None,
                storage_sha256=None,
                integrity_matches=False,
            )

        storage_meta = await self._storage.get_metadata(permanent_key)
        integrity_ok = (
            storage_meta.file_size_bytes == version.asset_file_size_bytes
            and storage_meta.sha256_hash == version.asset_sha256
        )
        return AssetMetadataInspection(
            version_id=version.id,
            room_id=version.room_id,
            permanent_key=version.asset_uri,
            exists_in_storage=True,
            db_file_size_bytes=version.asset_file_size_bytes,
            db_sha256=version.asset_sha256,
            storage_file_size_bytes=storage_meta.file_size_bytes,
            storage_sha256=storage_meta.sha256_hash,
            integrity_matches=integrity_ok,
        )

    async def reconcile_room_assets(
        self,
        session: AsyncSession,
        *,
        room_id: UUID | None = None,
        now: datetime | None = None,
    ) -> ReconciliationReport:
        """Run an idempotent, room-lock-synchronized reconciliation pass.

        Synchronizes with concurrent uploaders by acquiring the authoritative
        PostgreSQL row lock on `cinema_rooms.id` before checking DB references
        or quarantining unreferenced permanent assets. Fails closed if PostgreSQL
        is unavailable.
        """
        started_at = now or datetime.now(timezone.utc)
        items: list[ReconciliationItem] = []

        # Step 1: Scan and clean up expired staging assets
        staged_entries = await self._storage.list_keys(AssetScope.STAGED)
        for staged_key, mtime in staged_entries:
            age_seconds = (started_at - mtime).total_seconds()
            if age_seconds >= self._staging_ttl_seconds:
                removed = await self._safe_discard_staged(StagingKey(str(staged_key)))
                if removed:
                    items.append(
                        ReconciliationItem(
                            key=str(staged_key),
                            action=ReconciliationAction.DISCARDED_EXPIRED_STAGING,
                            detail=f"Expired staging asset (age={int(age_seconds)}s >= ttl={self._staging_ttl_seconds}s) discarded.",
                        )
                    )
            else:
                items.append(
                    ReconciliationItem(
                        key=str(staged_key),
                        action=ReconciliationAction.PRESERVED_ACTIVE_STAGING,
                        detail=f"Active staging asset within TTL (age={int(age_seconds)}s).",
                    )
                )

        # Step 2: Scan permanent assets grouped by (cinema_id, room_code)
        permanent_entries = await self._storage.list_keys(AssetScope.PERMANENT)
        grouped: dict[tuple[str, str], list[tuple[PermanentKey, datetime]]] = {}
        for perm_key, mtime in permanent_entries:
            match = _PERMANENT_KEY_PARSE_RE.match(str(perm_key))
            if match is None:
                continue
            group_id = (match.group("cinema_id"), match.group("room_code"))
            grouped.setdefault(group_id, []).append(
                (PermanentKey(str(perm_key)), mtime)
            )

        db_versions_checked = 0
        target_room_filter_code: tuple[str, str] | None = None
        if room_id is not None:
            try:
                target_room = await self._room_repo.get_by_id(session, room_id)
                if target_room is not None:
                    target_room_filter_code = (
                        target_room.cinema_id,
                        target_room.room_code,
                    )
            except SQLAlchemyError as exc:
                logger.warning("Reconciliation failed closed (DB unavailable): %s", exc)
                items.append(
                    ReconciliationItem(
                        key=str(room_id),
                        action=ReconciliationAction.SKIPPED_DB_UNAVAILABLE,
                        detail="Database unavailable; failing closed and preserving all assets.",
                    )
                )
                return ReconciliationReport(
                    started_at=started_at,
                    completed_at=datetime.now(timezone.utc),
                    staging_scanned=len(staged_entries),
                    permanent_scanned=len(permanent_entries),
                    db_versions_checked=0,
                    items=tuple(items),
                )

        for (cinema_id, room_code), entries in grouped.items():
            if (
                target_room_filter_code is not None
                and (cinema_id, room_code) != target_room_filter_code
            ):
                continue

            try:
                manages_tx = not session.in_transaction()
                if manages_tx:
                    await session.begin()

                try:
                    room = await self._room_repo.get_by_cinema_and_room_code(
                        session, cinema_id=cinema_id, room_code=room_code
                    )
                    if room is not None:
                        # Authoritative lock on canonical cinema_rooms.id
                        await self._room_repo.lock_for_update(session, room.id)

                    referenced_uris = await self._collect_referenced_uris(
                        session, room_id=room.id if room is not None else None
                    )

                    for perm_key, mtime in entries:
                        if str(perm_key) in referenced_uris:
                            items.append(
                                ReconciliationItem(
                                    key=str(perm_key),
                                    action=ReconciliationAction.PRESERVED_REFERENCED_PERMANENT,
                                    detail="Referenced by database model version, publication, or snapshot context.",
                                )
                            )
                            continue

                        age_seconds = (started_at - mtime).total_seconds()
                        if age_seconds < self._permanent_orphan_grace_seconds:
                            items.append(
                                ReconciliationItem(
                                    key=str(perm_key),
                                    action=ReconciliationAction.PRESERVED_WITHIN_GRACE_PERIOD,
                                    detail=f"Unreferenced asset within grace period (age={int(age_seconds)}s < {self._permanent_orphan_grace_seconds}s).",
                                )
                            )
                            continue

                        # Quarantine while still holding the authoritative parent room row lock
                        q_res = await self._storage.quarantine_asset(
                            perm_key, reason="reconciler_unreferenced_orphan"
                        )
                        if q_res.quarantined:
                            items.append(
                                ReconciliationItem(
                                    key=str(perm_key),
                                    action=ReconciliationAction.QUARANTINED_ORPHAN_PERMANENT,
                                    detail="Unreferenced permanent asset moved to quarantine under room lock.",
                                )
                            )

                    if manages_tx:
                        await session.commit()
                except BaseException:
                    if manages_tx and session.in_transaction():
                        await session.rollback()
                    raise
            except SQLAlchemyError as exc:
                logger.warning(
                    "DB unavailable while reconciling (%s, %s); failing closed: %s",
                    cinema_id,
                    room_code,
                    exc,
                )
                for perm_key, _ in entries:
                    items.append(
                        ReconciliationItem(
                            key=str(perm_key),
                            action=ReconciliationAction.SKIPPED_DB_UNAVAILABLE,
                            detail="Database unavailable; failing closed and preserving asset.",
                        )
                    )
                continue

        # Step 3: Database-to-storage integrity audit (detect missing or mismatched permanent assets)
        try:
            stmt = select(RoomModelVersionRecord)
            if room_id is not None:
                stmt = stmt.where(RoomModelVersionRecord.room_id == room_id)
            result = await session.execute(stmt)
            versions = result.scalars().all()
            db_versions_checked = len(versions)

            for ver in versions:
                perm_key = PermanentKey(ver.asset_uri)
                exists = await self._storage.exists(perm_key)
                if not exists:
                    items.append(
                        ReconciliationItem(
                            key=ver.asset_uri,
                            action=ReconciliationAction.DETECTED_MISSING_PERMANENT_ASSET,
                            detail=f"DB version {ver.id} (status={ver.status}) references missing storage asset.",
                        )
                    )
                    continue
                try:
                    meta = await self._storage.get_metadata(perm_key)
                except AssetNotFoundError:
                    items.append(
                        ReconciliationItem(
                            key=ver.asset_uri,
                            action=ReconciliationAction.DETECTED_MISSING_PERMANENT_ASSET,
                            detail=f"DB version {ver.id} asset disappeared during inspection.",
                        )
                    )
                    continue

                if (
                    meta.file_size_bytes != ver.asset_file_size_bytes
                    or meta.sha256_hash != ver.asset_sha256
                ):
                    items.append(
                        ReconciliationItem(
                            key=ver.asset_uri,
                            action=ReconciliationAction.DETECTED_HASH_OR_SIZE_MISMATCH,
                            detail=f"DB version {ver.id} metadata mismatch against physical storage.",
                        )
                    )
        except SQLAlchemyError as exc:
            logger.warning("DB unavailable during integrity audit; failing closed: %s", exc)
            items.append(
                ReconciliationItem(
                    key="db_integrity_audit",
                    action=ReconciliationAction.SKIPPED_DB_UNAVAILABLE,
                    detail="Database unavailable during DB-to-storage audit.",
                )
            )

        return ReconciliationReport(
            started_at=started_at,
            completed_at=datetime.now(timezone.utc),
            staging_scanned=len(staged_entries),
            permanent_scanned=len(permanent_entries),
            db_versions_checked=db_versions_checked,
            items=tuple(items),
        )

    async def _collect_referenced_uris(
        self, session: AsyncSession, *, room_id: UUID | None
    ) -> set[str]:
        """Collect all asset_uris referenced by versions, publications, or snapshot contexts."""
        referenced: set[str] = set()

        ver_stmt = select(RoomModelVersionRecord.asset_uri)
        if room_id is not None:
            ver_stmt = ver_stmt.where(RoomModelVersionRecord.room_id == room_id)
        ver_rows = (await session.execute(ver_stmt)).scalars().all()
        referenced.update(ver_rows)

        pub_stmt = (
            select(RoomModelVersionRecord.asset_uri)
            .join(
                RoomModelPublicationRecord,
                RoomModelPublicationRecord.model_version_id == RoomModelVersionRecord.id,
            )
        )
        if room_id is not None:
            pub_stmt = pub_stmt.where(RoomModelPublicationRecord.room_id == room_id)
        referenced.update((await session.execute(pub_stmt)).scalars().all())

        snap_stmt = (
            select(RoomModelVersionRecord.asset_uri)
            .join(
                SnapshotRoomContextRecord,
                SnapshotRoomContextRecord.resolved_model_version_id
                == RoomModelVersionRecord.id,
            )
        )
        if room_id is not None:
            snap_stmt = snap_stmt.where(
                SnapshotRoomContextRecord.resolved_room_id == room_id
            )
        referenced.update((await session.execute(snap_stmt)).scalars().all())

        return referenced

    async def _verify_ambiguous_commit(
        self,
        *,
        verify_session_factory: Callable[
            [], AbstractAsyncContextManager[AsyncSession]
        ]
        | None,
        room_model_id: UUID,
        version_number: int,
        expected_asset_uri: str,
    ) -> RoomModelVersion | None:
        """Open a fresh session to verify whether an ambiguous commit actually succeeded."""
        if verify_session_factory is None:
            return None
        try:
            async with verify_session_factory() as fresh_session:
                versions = await self._model_repo.list_versions_by_model(
                    fresh_session, room_model_id
                )
                for ver in versions:
                    if (
                        ver.version_number == version_number
                        and ver.asset_uri == expected_asset_uri
                    ):
                        return ver
        except Exception as exc:
            logger.warning("Fresh-session verification after ambiguous commit failed: %s", exc)
        return None

    async def _safe_discard_staged(self, staging_key: StagingKey) -> bool:
        """Best-effort staging discard that logs rather than crashing committed operations."""
        try:
            await self._storage.discard_staged(staging_key)
            return True
        except Exception as exc:
            logger.warning("Failed to discard staged asset %s: %s", staging_key, exc)
            return False

    async def _safe_quarantine(
        self, permanent_key: PermanentKey, *, reason: str
    ) -> None:
        """Best-effort quarantine after confirmed pre-commit rollback."""
        try:
            await self._storage.quarantine_asset(permanent_key, reason=reason)
        except Exception as exc:
            logger.error(
                "Failed to quarantine rolled-back asset %s: %s", permanent_key, exc
            )
