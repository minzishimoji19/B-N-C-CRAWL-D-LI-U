"""Authoritative CGV Schedule Bridge and bounded in-memory LRU TTL schedule cache.

CRITICAL INVARIANTS:
- Read-only CGV schedule integration only (GET /cinemas/catalog_mobile/siteschedules/...).
- Never calls booking/purchasing endpoints.
- Matches sessions strictly by stable session_id within the requested cinema_id.
- Never guesses from movie title, start time, first session, or seat counts.
- Bounded in-memory LRU cache with injectable monotonic clock and configurable TTL/size/enable flag.
- Never caches failed or malformed upstream responses.
- Never caches seatmaps.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
import logging
import time
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.exceptions import CGVIntegrationError

logger = logging.getLogger("app.services.rooms.schedule_bridge")


def parse_show_date(show_date: str) -> date:
    """Parse strict ISO YYYY-MM-DD or compact YYYYMMDD show_date into a date object."""
    cleaned = show_date.strip()
    if len(cleaned) == 10 and cleaned[4] == "-" and cleaned[7] == "-":
        return datetime.strptime(cleaned, "%Y-%m-%d").date()
    if len(cleaned) == 8 and cleaned.isdigit():
        return datetime.strptime(cleaned, "%Y%m%d").date()
    raise ValueError(
        f"Invalid show_date format {show_date!r}; expected YYYY-MM-DD or YYYYMMDD."
    )


def to_cgv_schedule_date(show_date: str) -> str:
    """Convert show_date (YYYY-MM-DD or YYYYMMDD) into CGV Schedule API format DDMMYYYY."""
    return parse_show_date(show_date).strftime("%d%m%Y")


def to_cgv_seatmap_date(show_date: str) -> str:
    """Convert show_date (YYYY-MM-DD or YYYYMMDD) into CGV Seatmap API format YYYYMMDD."""
    return parse_show_date(show_date).strftime("%Y%m%d")


class ScheduleRoomLookupStatus(str, Enum):
    """Outcome of querying the CGV Schedule API for a specific screening session's room label."""

    FOUND = "FOUND"
    SESSION_NOT_FOUND = "SESSION_NOT_FOUND"
    MISSING_ROOM_LABEL = "MISSING_ROOM_LABEL"
    CINEMA_MISMATCH = "CINEMA_MISMATCH"
    SCHEDULE_FETCH_FAILED = "SCHEDULE_FETCH_FAILED"
    MALFORMED_SCHEDULE = "MALFORMED_SCHEDULE"
    INVALID_DATE = "INVALID_DATE"


class ScheduleSessionRoomInfo(BaseModel):
    """Immutable extracted session-to-room record from a CGV cinema schedule."""

    model_config = ConfigDict(frozen=True)

    session_id: str
    cinema_id: str
    raw_room_label: str | None = None
    theater: str | None = None
    showing_date_time: str | None = None


class CachedCinemaSchedule(BaseModel):
    """Immutable cached schedule representation for a single (cinema_id, iso_show_date)."""

    model_config = ConfigDict(frozen=True)

    cinema_id: str
    iso_show_date: str
    sessions: tuple[ScheduleSessionRoomInfo, ...] = Field(default_factory=tuple)


class ScheduleRoomLookupResult(BaseModel):
    """Structured immutable result returned by CGVScheduleBridge."""

    model_config = ConfigDict(frozen=True)

    status: ScheduleRoomLookupStatus
    cinema_id: str
    session_id: str
    show_date: str
    raw_cgv_room_label: str | None = None
    from_cache: bool = False
    warnings: tuple[str, ...] = Field(default_factory=tuple)
    reason: str


@dataclass(slots=True)
class _CacheEntry:
    value: CachedCinemaSchedule
    expires_at: float


class CinemaScheduleCache:
    """Bounded in-memory LRU cache with TTL for CGV cinema schedules.

    Cache key: (cinema_id, iso_show_date).
    Optimization only — never alters resolution correctness.
    """

    def __init__(
        self,
        *,
        enabled: bool = True,
        ttl_seconds: float = 300.0,
        max_entries: int = 128,
        clock: Callable[[], float] | None = None,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be > 0.")
        if max_entries <= 0:
            raise ValueError("max_entries must be > 0.")
        self._enabled = enabled
        self._ttl_seconds = float(ttl_seconds)
        self._max_entries = int(max_entries)
        self._clock = clock or time.monotonic
        self._store: OrderedDict[tuple[str, str], _CacheEntry] = OrderedDict()

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def ttl_seconds(self) -> float:
        return self._ttl_seconds

    @property
    def max_entries(self) -> int:
        return self._max_entries

    @property
    def size(self) -> int:
        return len(self._store)

    def clear(self) -> None:
        self._store.clear()

    def get(self, key: tuple[str, str]) -> CachedCinemaSchedule | None:
        """Retrieve a non-expired cached schedule and mark it most-recently-used."""
        if not self._enabled:
            return None
        entry = self._store.get(key)
        if entry is None:
            return None
        if self._clock() >= entry.expires_at:
            del self._store[key]
            return None
        self._store.move_to_end(key)
        return entry.value

    def set(self, key: tuple[str, str], value: CachedCinemaSchedule) -> None:
        """Store an immutable schedule entry, evicting the least-recently-used entry if full."""
        if not self._enabled:
            return
        expires_at = self._clock() + self._ttl_seconds
        self._store[key] = _CacheEntry(value=value, expires_at=expires_at)
        self._store.move_to_end(key)
        while len(self._store) > self._max_entries:
            self._store.popitem(last=False)


def _extract_sessions_from_schedule(
    raw_schedule: Any,
    *,
    requested_cinema_id: str,
) -> tuple[ScheduleSessionRoomInfo, ...] | None:
    """Defensively extract immutable ScheduleSessionRoomInfo records from CinemaScheduleResponse.

    Returns None if the schedule response structure is malformed.
    """
    if raw_schedule is None or not hasattr(raw_schedule, "data"):
        return None
    days = raw_schedule.data
    if not isinstance(days, list):
        return None

    extracted: list[ScheduleSessionRoomInfo] = []
    try:
        for day in days:
            movies = getattr(day, "movies", None)
            if not isinstance(movies, list):
                return None
            for movie in movies:
                languages = getattr(movie, "languages", None)
                if not isinstance(languages, list):
                    return None
                for language in languages:
                    sessions = getattr(language, "sessions", None)
                    if not isinstance(sessions, list):
                        return None
                    for sess in sessions:
                        sess_id = getattr(sess, "id", None)
                        if sess_id is None or isinstance(sess_id, bool):
                            return None
                        sess_id_str = str(sess_id).strip()
                        if not sess_id_str:
                            return None

                        raw_cinema_id = getattr(sess, "cinema_id", None)
                        if raw_cinema_id is not None and str(raw_cinema_id).strip():
                            sess_cinema_id = str(raw_cinema_id).strip()
                        else:
                            sess_cinema_id = requested_cinema_id

                        raw_room = getattr(sess, "room", None)
                        if isinstance(raw_room, str):
                            room_label = raw_room if raw_room.strip() else None
                        else:
                            room_label = None

                        theater_val = getattr(sess, "theater", None)
                        theater_str = (
                            theater_val if isinstance(theater_val, str) else None
                        )
                        dt_val = getattr(sess, "showing_date_time", None)
                        dt_str = dt_val if isinstance(dt_val, str) else None

                        extracted.append(
                            ScheduleSessionRoomInfo(
                                session_id=sess_id_str,
                                cinema_id=sess_cinema_id,
                                raw_room_label=room_label,
                                theater=theater_str,
                                showing_date_time=dt_str,
                            )
                        )
    except (AttributeError, TypeError, ValueError):
        return None

    return tuple(extracted)


class CGVScheduleBridge:
    """Server-side bridge obtaining authoritative session room labels from CGV Cinema Schedules."""

    def __init__(
        self,
        adapter: CGVAdapter,
        *,
        cache: CinemaScheduleCache | None = None,
    ) -> None:
        self._adapter = adapter
        self._cache = cache if cache is not None else CinemaScheduleCache()

    @property
    def cache(self) -> CinemaScheduleCache:
        return self._cache

    async def lookup_session_room(
        self,
        *,
        cinema_id: str | int,
        session_id: str | int,
        show_date: str,
    ) -> ScheduleRoomLookupResult:
        """Obtain the authoritative physical room label for (cinema_id, session_id, show_date).

        Never raises on upstream schedule failures or missing sessions; returns an explicit
        ScheduleRoomLookupResult so seatmap snapshot creation can degrade gracefully to UNRESOLVED.
        """
        cinema_id_str = str(cinema_id).strip()
        session_id_str = str(session_id).strip()

        try:
            parsed_date = parse_show_date(show_date)
        except ValueError:
            return ScheduleRoomLookupResult(
                status=ScheduleRoomLookupStatus.INVALID_DATE,
                cinema_id=cinema_id_str,
                session_id=session_id_str,
                show_date=show_date,
                raw_cgv_room_label=None,
                from_cache=False,
                warnings=("SCHEDULE_INVALID_DATE",),
                reason=f"Invalid show_date {show_date!r} for schedule lookup.",
            )

        iso_date = parsed_date.isoformat()
        cgv_schedule_date = parsed_date.strftime("%d%m%Y")
        cache_key = (cinema_id_str, iso_date)

        cached = self._cache.get(cache_key)
        from_cache = cached is not None

        if cached is None:
            try:
                raw_schedule = await self._adapter.get_cinema_schedules(
                    cinema_id=cinema_id_str,
                    date=cgv_schedule_date,
                )
            except (CGVIntegrationError, Exception) as exc:
                logger.warning(
                    "CGV schedule lookup failed (cinema_id=%s, show_date=%s, session_id=%s): %s",
                    cinema_id_str,
                    iso_date,
                    session_id_str,
                    type(exc).__name__,
                )
                return ScheduleRoomLookupResult(
                    status=ScheduleRoomLookupStatus.SCHEDULE_FETCH_FAILED,
                    cinema_id=cinema_id_str,
                    session_id=session_id_str,
                    show_date=iso_date,
                    raw_cgv_room_label=None,
                    from_cache=False,
                    warnings=("SCHEDULE_FETCH_FAILED",),
                    reason=f"CGV schedule API request failed ({type(exc).__name__}).",
                )

            sessions = _extract_sessions_from_schedule(
                raw_schedule, requested_cinema_id=cinema_id_str
            )
            if sessions is None:
                logger.warning(
                    "Malformed CGV schedule response (cinema_id=%s, show_date=%s).",
                    cinema_id_str,
                    iso_date,
                )
                return ScheduleRoomLookupResult(
                    status=ScheduleRoomLookupStatus.MALFORMED_SCHEDULE,
                    cinema_id=cinema_id_str,
                    session_id=session_id_str,
                    show_date=iso_date,
                    raw_cgv_room_label=None,
                    from_cache=False,
                    warnings=("MALFORMED_SCHEDULE_RESPONSE",),
                    reason="CGV schedule response was malformed and could not be parsed.",
                )

            cached = CachedCinemaSchedule(
                cinema_id=cinema_id_str,
                iso_show_date=iso_date,
                sessions=sessions,
            )
            self._cache.set(cache_key, cached)

        # Match strictly by exact stable session_id (never first session, title, or time)
        matches = [s for s in cached.sessions if s.session_id == session_id_str]
        if not matches:
            return ScheduleRoomLookupResult(
                status=ScheduleRoomLookupStatus.SESSION_NOT_FOUND,
                cinema_id=cinema_id_str,
                session_id=session_id_str,
                show_date=iso_date,
                raw_cgv_room_label=None,
                from_cache=from_cache,
                warnings=("SCHEDULE_SESSION_NOT_FOUND",),
                reason=(
                    f"Session '{session_id_str}' not found in CGV schedule for "
                    f"cinema '{cinema_id_str}' on {iso_date}."
                ),
            )

        # Respect cinema isolation: verify every matched session belongs to requested cinema_id
        same_cinema_matches = [s for s in matches if s.cinema_id == cinema_id_str]
        if not same_cinema_matches:
            return ScheduleRoomLookupResult(
                status=ScheduleRoomLookupStatus.CINEMA_MISMATCH,
                cinema_id=cinema_id_str,
                session_id=session_id_str,
                show_date=iso_date,
                raw_cgv_room_label=None,
                from_cache=from_cache,
                warnings=("SCHEDULE_SESSION_CINEMA_MISMATCH",),
                reason=(
                    f"Session '{session_id_str}' in schedule belongs to a different cinema "
                    f"than requested cinema '{cinema_id_str}'."
                ),
            )

        distinct_labels = {
            s.raw_room_label for s in same_cinema_matches if s.raw_room_label is not None
        }
        if len(distinct_labels) > 1:
            return ScheduleRoomLookupResult(
                status=ScheduleRoomLookupStatus.MALFORMED_SCHEDULE,
                cinema_id=cinema_id_str,
                session_id=session_id_str,
                show_date=iso_date,
                raw_cgv_room_label=None,
                from_cache=from_cache,
                warnings=("DUPLICATE_SESSION_CONFLICTING_ROOMS",),
                reason=(
                    f"Session '{session_id_str}' appeared multiple times with conflicting "
                    "room labels in the schedule."
                ),
            )

        matched_label = same_cinema_matches[0].raw_room_label
        if matched_label is None or not matched_label.strip():
            return ScheduleRoomLookupResult(
                status=ScheduleRoomLookupStatus.MISSING_ROOM_LABEL,
                cinema_id=cinema_id_str,
                session_id=session_id_str,
                show_date=iso_date,
                raw_cgv_room_label=None,
                from_cache=from_cache,
                warnings=("SCHEDULE_MISSING_ROOM_LABEL",),
                reason=(
                    f"Session '{session_id_str}' in CGV schedule has no reliable room label."
                ),
            )

        return ScheduleRoomLookupResult(
            status=ScheduleRoomLookupStatus.FOUND,
            cinema_id=cinema_id_str,
            session_id=session_id_str,
            show_date=iso_date,
            raw_cgv_room_label=matched_label,
            from_cache=from_cache,
            warnings=(),
            reason=f"Extracted authoritative room label {matched_label!r} from CGV schedule.",
        )
