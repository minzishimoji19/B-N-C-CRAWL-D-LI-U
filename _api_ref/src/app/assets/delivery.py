"""Authorized published and historical snapshot asset delivery resolution."""

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.assets.capability_token import (
    CapabilityTokenClaims,
    sign_capability_token,
    verify_capability_token,
)
from app.db.models.room import (
    RoomModelPublicationRecord,
    RoomModelVersionRecord,
    SnapshotRoomContextRecord,
)
from app.db.models.snapshot import CGVSourceSnapshotRecord
from app.services.rooms.models import ModelVersionStatus, RoomResolutionStatus
from app.storage.base import AssetStorageProvider, PermanentKey
from app.storage.exceptions import AssetNotFoundError


class AssetDeliveryError(Exception):
    """Base error for unauthorized or unavailable asset delivery."""


class AssetDeliveryForbiddenError(AssetDeliveryError):
    """Raised when asset access is denied due to lifecycle, publication, or claim mismatch."""


class AssetDeliveryNotFoundError(AssetDeliveryError):
    """Raised when the requested version or its physical asset does not exist."""


class AssetDeliveryIntegrityError(AssetDeliveryError):
    """Raised when physical storage metadata contradicts persisted database metadata."""


@dataclass(frozen=True)
class AuthorizedAssetDelivery:
    """Verified asset delivery descriptor ready for streaming."""

    version_id: UUID
    room_id: UUID
    publication_id: UUID
    permanent_key: PermanentKey
    file_size_bytes: int
    sha256_hash: str
    content_type: str
    is_historical: bool


async def issue_published_asset_token(
    session: AsyncSession,
    *,
    room_id: UUID,
    secret: str,
    ttl_seconds: int = 3600,
    now: datetime | None = None,
) -> tuple[UUID, str]:
    """Mint a capability token for a room's currently active published VALIDATED model version."""
    stmt = (
        select(RoomModelPublicationRecord, RoomModelVersionRecord)
        .join(
            RoomModelVersionRecord,
            RoomModelPublicationRecord.model_version_id == RoomModelVersionRecord.id,
        )
        .where(
            RoomModelPublicationRecord.room_id == room_id,
            RoomModelPublicationRecord.is_current.is_(True),
            RoomModelVersionRecord.room_id == room_id,
            RoomModelVersionRecord.status == ModelVersionStatus.VALIDATED.value,
        )
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        raise AssetDeliveryNotFoundError(
            "No active published VALIDATED model version exists for this room."
        )
    publication, version = row
    token = sign_capability_token(
        secret=secret,
        version_id=version.id,
        room_id=room_id,
        publication_id=publication.id,
        asset_sha256=version.asset_sha256,
        snapshot_id=None,
        ttl_seconds=ttl_seconds,
        now=now,
    )
    return version.id, token


async def issue_historical_snapshot_asset_token(
    session: AsyncSession,
    *,
    snapshot_id: UUID,
    secret: str,
    ttl_seconds: int = 3600,
    now: datetime | None = None,
) -> tuple[UUID, str]:
    """Mint a capability token strictly bound to a historical snapshot's exact resolved publication/version."""
    stmt = (
        select(
            SnapshotRoomContextRecord,
            CGVSourceSnapshotRecord,
            RoomModelVersionRecord,
            RoomModelPublicationRecord,
        )
        .join(
            CGVSourceSnapshotRecord,
            SnapshotRoomContextRecord.source_snapshot_id == CGVSourceSnapshotRecord.id,
        )
        .join(
            RoomModelVersionRecord,
            SnapshotRoomContextRecord.resolved_model_version_id
            == RoomModelVersionRecord.id,
        )
        .join(
            RoomModelPublicationRecord,
            SnapshotRoomContextRecord.publication_id == RoomModelPublicationRecord.id,
        )
        .where(
            SnapshotRoomContextRecord.source_snapshot_id == snapshot_id,
            SnapshotRoomContextRecord.resolution_status
            == RoomResolutionStatus.RESOLVED.value,
        )
    )
    row = (await session.execute(stmt)).first()
    if row is None:
        raise AssetDeliveryNotFoundError(
            "Historical snapshot has no resolved published model context."
        )

    context, snapshot, version, publication = row
    if version.status not in (
        ModelVersionStatus.VALIDATED.value,
        ModelVersionStatus.DEPRECATED.value,
    ):
        raise AssetDeliveryForbiddenError(
            "Historical snapshot references a non-deliverable model version."
        )
    if (
        context.resolved_room_id != version.room_id
        or publication.room_id != version.room_id
        or publication.model_version_id != version.id
    ):
        raise AssetDeliveryForbiddenError(
            "Historical snapshot publication/room binding is inconsistent."
        )
    # Fail closed if the authoritative binding timestamp is missing.
    # NEVER silently fall back to snapshot.created_at.
    if context.created_at is None:
        raise AssetDeliveryForbiddenError(
            "Historical snapshot room context is missing its binding timestamp."
        )
    if publication.effective_from > context.created_at or (
        publication.effective_to is not None
        and context.created_at >= publication.effective_to
    ):
        raise AssetDeliveryForbiddenError(
            "Historical publication was not effective at snapshot creation time."
        )

    token = sign_capability_token(
        secret=secret,
        version_id=version.id,
        room_id=version.room_id,
        publication_id=publication.id,
        asset_sha256=version.asset_sha256,
        snapshot_id=snapshot_id,
        ttl_seconds=ttl_seconds,
        now=now,
    )
    return version.id, token


async def authorize_asset_delivery(
    session: AsyncSession,
    *,
    storage_provider: AssetStorageProvider,
    version_id: UUID,
    token: str,
    secret: str,
    max_token_length: int = 2048,
    now: datetime | None = None,
) -> AuthorizedAssetDelivery:
    """Verify capability token, relational publication/snapshot binding, and physical storage integrity."""
    claims: CapabilityTokenClaims = verify_capability_token(
        token,
        secret=secret,
        max_token_length=max_token_length,
        now=now,
    )

    if claims.version_id != version_id:
        raise AssetDeliveryForbiddenError("Capability token does not match requested version.")

    version_stmt = select(RoomModelVersionRecord).where(
        RoomModelVersionRecord.id == version_id
    )
    version = (await session.execute(version_stmt)).scalar_one_or_none()
    if version is None:
        raise AssetDeliveryNotFoundError("Requested model version was not found.")

    if version.room_id != claims.room_id:
        raise AssetDeliveryForbiddenError("Capability token room binding mismatch.")
    if version.asset_sha256 != claims.asset_sha256:
        raise AssetDeliveryForbiddenError("Capability token asset digest mismatch.")

    if claims.snapshot_id is None:
        # Active Published Delivery Branch: strictly requires VALIDATED + current publication
        if version.status != ModelVersionStatus.VALIDATED.value:
            raise AssetDeliveryForbiddenError("Requested model version is not publicly deliverable.")

        pub_stmt = select(RoomModelPublicationRecord).where(
            RoomModelPublicationRecord.id == claims.publication_id,
            RoomModelPublicationRecord.room_id == version.room_id,
            RoomModelPublicationRecord.model_version_id == version.id,
            RoomModelPublicationRecord.is_current.is_(True),
        )
        publication = (await session.execute(pub_stmt)).scalar_one_or_none()
        if publication is None:
            raise AssetDeliveryForbiddenError("Requested model version is not currently published.")
        is_historical = False
    else:
        # Historical Snapshot Delivery Branch: exact snapshot -> publication -> version verification
        if version.status not in (
            ModelVersionStatus.VALIDATED.value,
            ModelVersionStatus.DEPRECATED.value,
        ):
            raise AssetDeliveryForbiddenError("Historical model version is not deliverable.")

        hist_stmt = (
            select(
                SnapshotRoomContextRecord,
                CGVSourceSnapshotRecord,
                RoomModelPublicationRecord,
            )
            .join(
                CGVSourceSnapshotRecord,
                SnapshotRoomContextRecord.source_snapshot_id
                == CGVSourceSnapshotRecord.id,
            )
            .join(
                RoomModelPublicationRecord,
                SnapshotRoomContextRecord.publication_id
                == RoomModelPublicationRecord.id,
            )
            .where(
                SnapshotRoomContextRecord.source_snapshot_id == claims.snapshot_id,
                SnapshotRoomContextRecord.resolved_room_id == version.room_id,
                SnapshotRoomContextRecord.resolved_model_version_id == version.id,
                SnapshotRoomContextRecord.publication_id == claims.publication_id,
                SnapshotRoomContextRecord.resolution_status
                == RoomResolutionStatus.RESOLVED.value,
            )
        )
        hist_row = (await session.execute(hist_stmt)).first()
        if hist_row is None:
            raise AssetDeliveryForbiddenError("Historical snapshot context authorization failed.")

        context, _snapshot, publication = hist_row
        if (
            publication.room_id != version.room_id
            or publication.model_version_id != version.id
        ):
            raise AssetDeliveryForbiddenError("Historical publication mismatch.")
        if context.created_at is None:
            raise AssetDeliveryForbiddenError(
                "Historical snapshot room context is missing its binding timestamp."
            )
        if publication.effective_from > context.created_at or (
            publication.effective_to is not None
            and context.created_at >= publication.effective_to
        ):
            raise AssetDeliveryForbiddenError(
                "Historical publication was not valid at snapshot creation time."
            )
        is_historical = True

    permanent_key = PermanentKey(version.asset_uri)
    if not await storage_provider.exists(permanent_key):
        raise AssetDeliveryNotFoundError("Asset binary is not available in storage.")

    try:
        storage_meta = await storage_provider.get_metadata(permanent_key)
    except AssetNotFoundError as exc:
        raise AssetDeliveryNotFoundError("Asset binary is not available in storage.") from exc

    if (
        storage_meta.sha256_hash != version.asset_sha256
        or storage_meta.file_size_bytes != version.asset_file_size_bytes
    ):
        raise AssetDeliveryIntegrityError(
            "Stored asset metadata does not match persisted database record."
        )

    return AuthorizedAssetDelivery(
        version_id=version.id,
        room_id=version.room_id,
        publication_id=claims.publication_id,
        permanent_key=permanent_key,
        file_size_bytes=storage_meta.file_size_bytes,
        sha256_hash=storage_meta.sha256_hash,
        content_type=storage_meta.content_type,
        is_historical=is_historical,
    )
