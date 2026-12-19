"""PublicationService governing atomic publication, replacement, and history of 3D room models."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.clock import get_db_clock_timestamp
from app.exceptions.room_exceptions import (
    InvalidRoomModelRelationshipError,
    ModelVersionNotFoundError,
    PublicationConflictError,
    PublicationNotEligibleError,
    PublicationNotFoundError,
    RoomNotFoundError,
    RoomPersistenceError,
)
from app.repositories.publication_repository import PublicationRepository
from app.repositories.room_model_repository import RoomModelRepository
from app.repositories.room_repository import RoomRepository
from app.services.rooms.models import ModelVersionStatus, RoomModelPublication


@asynccontextmanager
async def _atomic_transaction(session: AsyncSession) -> AsyncIterator[None]:
    """Run DB operations atomically via begin() or a SAVEPOINT if already in a transaction."""
    if session.in_transaction():
        async with session.begin_nested():
            yield
    else:
        async with session.begin():
            yield


class PublicationService:
    """Manages atomic publication transitions and historical publication audit records."""

    def __init__(
        self,
        *,
        room_repo: RoomRepository | None = None,
        model_repo: RoomModelRepository | None = None,
        publication_repo: PublicationRepository | None = None,
    ) -> None:
        self._room_repo = room_repo or RoomRepository()
        self._model_repo = model_repo or RoomModelRepository()
        self._pub_repo = publication_repo or PublicationRepository()

    async def publish_version(
        self,
        session: AsyncSession,
        *,
        room_id: UUID,
        model_version_id: UUID,
        published_by: str,
        publication_reason: str,
        validation_summary: dict[str, Any] | None = None,
    ) -> RoomModelPublication:
        """Atomically publish a VALIDATED model version for a physical room.

        Lock order:
        1. Acquire pessimistic row lock on cinema_rooms (room_id).
        2. Lock target room_model_versions (model_version_id).
        3. Verify room ownership and VALIDATED status.
        4. Expire previous active publication (if any) and insert new current publication.
        """
        if not published_by.strip():
            raise ValueError("published_by must not be empty.")
        if not publication_reason.strip():
            raise ValueError("publication_reason must not be empty.")

        try:
            async with _atomic_transaction(session):
                # 1. Lock physical room to serialize concurrent publications
                room = await self._room_repo.lock_for_update(session, room_id)
                if room is None:
                    raise RoomNotFoundError(f"Cinema room {room_id} not found.")

                # 2. Lock target version
                version = await self._model_repo.lock_version_for_update(
                    session, model_version_id
                )
                if version is None:
                    raise ModelVersionNotFoundError(
                        f"RoomModelVersion {model_version_id} not found."
                    )

                # 3. Verify room ownership
                if version.room_id != room.id:
                    raise InvalidRoomModelRelationshipError(
                        f"Model version {model_version_id} belongs to room {version.room_id}, "
                        f"cannot publish for room {room_id}."
                    )

                # 4. Verify eligibility (ONLY VALIDATED versions may be published)
                if version.status != ModelVersionStatus.VALIDATED:
                    raise PublicationNotEligibleError(
                        f"Model version {model_version_id} has status {version.status.value}; "
                        "only VALIDATED versions are eligible for publication."
                    )

                now = await get_db_clock_timestamp(session)

                # 5. Expire current publication if one exists
                await self._pub_repo.expire_current_for_room(
                    session, room_id, effective_to=now
                )

                # 6. Insert new current publication
                summary = dict(validation_summary) if validation_summary is not None else {
                    "version_number": version.version_number,
                    "asset_sha256": version.asset_sha256,
                }
                return await self._pub_repo.create_publication(
                    session,
                    room_id=room_id,
                    model_version_id=model_version_id,
                    published_by=published_by.strip(),
                    publication_reason=publication_reason.strip(),
                    validation_summary=summary,
                    effective_from=now,
                    is_current=True,
                    effective_to=None,
                )
        except (
            RoomNotFoundError,
            ModelVersionNotFoundError,
            InvalidRoomModelRelationshipError,
            PublicationNotEligibleError,
        ):
            raise
        except IntegrityError as exc:
            raise PublicationConflictError(
                f"Publication conflict while publishing version {model_version_id} for room {room_id}."
            ) from exc
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to publish model version.") from exc

    async def unpublish_room(
        self, session: AsyncSession, *, room_id: UUID
    ) -> int:
        """Retire any active publication for a room, reverting it to 2D fallback."""
        try:
            async with _atomic_transaction(session):
                room = await self._room_repo.lock_for_update(session, room_id)
                if room is None:
                    raise RoomNotFoundError(f"Cinema room {room_id} not found.")
                now = await get_db_clock_timestamp(session)
                return await self._pub_repo.expire_current_for_room(
                    session, room_id, effective_to=now
                )
        except RoomNotFoundError:
            raise
        except SQLAlchemyError as exc:
            raise RoomPersistenceError("Failed to unpublish room.") from exc

    async def get_current_publication(
        self, session: AsyncSession, room_id: UUID
    ) -> RoomModelPublication | None:
        """Return the currently active publication for a room, or None (2D fallback)."""
        return await self._pub_repo.get_current_for_room(session, room_id)

    async def get_publication(
        self, session: AsyncSession, publication_id: UUID
    ) -> RoomModelPublication:
        """Retrieve a specific publication record by ID."""
        pub = await self._pub_repo.get_by_id(session, publication_id)
        if pub is None:
            raise PublicationNotFoundError(f"Publication {publication_id} not found.")
        return pub

    async def list_publication_history(
        self, session: AsyncSession, room_id: UUID
    ) -> list[RoomModelPublication]:
        """List all historical and current publications for a room."""
        return await self._pub_repo.list_history_for_room(session, room_id)
