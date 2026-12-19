"""Authoritative PostgreSQL server clock helper for publication and snapshot binding timestamps."""

from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def get_db_clock_timestamp(session: AsyncSession) -> datetime:
    """Query PostgreSQL clock_timestamp() for a single authoritative UTC clock.

    Unlike now()/CURRENT_TIMESTAMP (which returns transaction start time),
    clock_timestamp() returns the live PostgreSQL server wall-clock time at
    statement execution. This guarantees strict monotonic ordering across
    lock-serialized transactions (PublicationService FOR UPDATE vs
    RoomResolutionService FOR SHARE) without multi-node Python clock skew.
    """
    result = await session.execute(select(func.clock_timestamp()))
    ts = result.scalar_one()
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts.astimezone(timezone.utc)
