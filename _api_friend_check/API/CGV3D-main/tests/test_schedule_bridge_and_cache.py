"""Unit tests for CGVScheduleBridge, CinemaScheduleCache, and CGV date formatting (Sprint 1B.3.3)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.integrations.cgv.exceptions import (
    CGVConnectionError,
    CGVRequestTimeoutError,
    CGVUpstreamError,
)
from app.integrations.cgv.models import CinemaScheduleResponse
from app.services.rooms.schedule_bridge import (
    CGVScheduleBridge,
    CinemaScheduleCache,
    ScheduleRoomLookupStatus,
    to_cgv_schedule_date,
    to_cgv_seatmap_date,
)


def _make_schedule_response(
    *,
    cinema_id: str = "006",
    sessions: list[dict] | None = None,
) -> CinemaScheduleResponse:
    default_sessions = sessions if sessions is not None else [
        {
            "id": 15383134,
            "cinema_id": cinema_id,
            "time": "19:30",
            "cinox_endtime": "22:16",
            "room": "Cinema 3",
            "theater": "CGV Vincom Ba Trieu",
            "is_booking": True,
            "code": "S1",
            "remaining_seats": 105,
            "sub_type": "2D",
            "showing_date_time": "2026-11-23 19:30:00",
            "showing_type": "Standard",
        },
        {
            "id": 15383135,
            "cinema_id": cinema_id,
            "time": "19:30",
            "cinox_endtime": "22:16",
            "room": "Cinema 1 IMAX",
            "theater": "CGV Vincom Ba Trieu",
            "is_booking": True,
            "code": "S2",
            "remaining_seats": 80,
            "sub_type": "IMAX",
            "showing_date_time": "2026-11-23 19:30:00",
            "showing_type": "IMAX",
        },
    ]
    return CinemaScheduleResponse(
        data=[
            {
                "date": "2026-11-23",
                "movies": [
                    {
                        "id": "101",
                        "thumbnail": "https://example.com/poster.jpg",
                        "name": "Dune: Part Two",
                        "sku": "MOV_101",
                        "movie_endtime": 166,
                        "rating_code": "T16",
                        "rating_icon": "t16.png",
                        "languages": [
                            {
                                "name": "2D Phụ Đề",
                                "name_color": "#000000",
                                "code": "2D",
                                "cinema_type": "Standard",
                                "service_link": "",
                                "sessions": default_sessions,
                            }
                        ],
                    }
                ],
            }
        ]
    )


class _FakeClock:
    """Deterministic monotonic clock for TTL tests without real-time sleeps."""

    def __init__(self, initial: float = 1000.0) -> None:
        self.now = initial

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


# ===========================================================================
# Schedule Bridge Tests (Cases 1–9)
# ===========================================================================


@pytest.mark.asyncio
async def test_bridge_extracts_room_label_and_matches_exact_session_id() -> None:
    """Cases 1 & 2: Extracts authoritative session.room matching exact session_id."""
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(return_value=_make_schedule_response())
    bridge = CGVScheduleBridge(adapter, cache=CinemaScheduleCache())

    res = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383135", show_date="2026-11-23"
    )
    assert res.status == ScheduleRoomLookupStatus.FOUND
    assert res.raw_cgv_room_label == "Cinema 1 IMAX"
    assert res.from_cache is False
    assert res.warnings == ()

    # Case 9: Verify DDMMYYYY date sent to CGV Schedule API
    adapter.get_cinema_schedules.assert_awaited_once_with(
        cinema_id="006", date="23112026"
    )


@pytest.mark.asyncio
async def test_bridge_returns_session_not_found_and_never_borrows_other_session() -> None:
    """Cases 3 & 5: Missing session returns SESSION_NOT_FOUND; never picks first session."""
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(return_value=_make_schedule_response())
    bridge = CGVScheduleBridge(adapter, cache=CinemaScheduleCache())

    res = await bridge.lookup_session_room(
        cinema_id="006", session_id="99999999", show_date="2026-11-23"
    )
    assert res.status == ScheduleRoomLookupStatus.SESSION_NOT_FOUND
    assert res.raw_cgv_room_label is None
    assert "SCHEDULE_SESSION_NOT_FOUND" in res.warnings


@pytest.mark.asyncio
async def test_bridge_returns_missing_room_label_when_blank() -> None:
    """Case 4: Session with blank/whitespace room label returns MISSING_ROOM_LABEL."""
    schedule = _make_schedule_response(
        sessions=[
            {
                "id": 15383134,
                "cinema_id": "006",
                "time": "19:30",
                "cinox_endtime": "22:16",
                "room": "   ",
                "theater": "CGV",
                "is_booking": True,
                "code": "S1",
                "remaining_seats": 100,
                "sub_type": "2D",
                "showing_date_time": "2026-11-23 19:30:00",
                "showing_type": "Standard",
            }
        ]
    )
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(return_value=schedule)
    bridge = CGVScheduleBridge(adapter, cache=CinemaScheduleCache())

    res = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    assert res.status == ScheduleRoomLookupStatus.MISSING_ROOM_LABEL
    assert res.raw_cgv_room_label is None
    assert "SCHEDULE_MISSING_ROOM_LABEL" in res.warnings


@pytest.mark.asyncio
async def test_bridge_enforces_cinema_isolation() -> None:
    """Case 6: Session reporting a different cinema_id is rejected as CINEMA_MISMATCH."""
    schedule = _make_schedule_response(cinema_id="999")
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(return_value=schedule)
    bridge = CGVScheduleBridge(adapter, cache=CinemaScheduleCache())

    res = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    assert res.status == ScheduleRoomLookupStatus.CINEMA_MISMATCH
    assert res.raw_cgv_room_label is None
    assert "SCHEDULE_SESSION_CINEMA_MISMATCH" in res.warnings


@pytest.mark.asyncio
async def test_bridge_handles_malformed_schedule_without_caching() -> None:
    """Case 7: Malformed schedule response returns MALFORMED_SCHEDULE and is NOT cached."""
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(return_value=SimpleNamespace(data="not-a-list"))
    cache = CinemaScheduleCache()
    bridge = CGVScheduleBridge(adapter, cache=cache)

    res = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    assert res.status == ScheduleRoomLookupStatus.MALFORMED_SCHEDULE
    assert res.raw_cgv_room_label is None
    assert "MALFORMED_SCHEDULE_RESPONSE" in res.warnings
    assert cache.size == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "exc",
    [
        CGVRequestTimeoutError("timed out"),
        CGVUpstreamError("503 service unavailable", status_code=503),
        CGVConnectionError("connection reset"),
    ],
)
async def test_bridge_handles_cgv_timeout_and_upstream_errors_gracefully(exc: Exception) -> None:
    """Case 8: CGV timeouts/upstream errors return SCHEDULE_FETCH_FAILED and are NOT cached."""
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(side_effect=exc)
    cache = CinemaScheduleCache()
    bridge = CGVScheduleBridge(adapter, cache=cache)

    res = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    assert res.status == ScheduleRoomLookupStatus.SCHEDULE_FETCH_FAILED
    assert res.raw_cgv_room_label is None
    assert "SCHEDULE_FETCH_FAILED" in res.warnings
    assert cache.size == 0


def test_date_conversion_conventions() -> None:
    """Case 9 & 30: Schedule date is DDMMYYYY; Seatmap date is YYYYMMDD."""
    assert to_cgv_schedule_date("2026-11-23") == "23112026"
    assert to_cgv_schedule_date("20261123") == "23112026"
    assert to_cgv_seatmap_date("2026-11-23") == "20261123"
    assert to_cgv_seatmap_date("20261123") == "20261123"


# ===========================================================================
# Bounded LRU TTL Schedule Cache Tests (Cases 10–15)
# ===========================================================================


@pytest.mark.asyncio
async def test_cache_reuses_same_cinema_and_date() -> None:
    """Case 10: Repeated requests for same (cinema_id, show_date) reuse cache."""
    clock = _FakeClock()
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(return_value=_make_schedule_response())
    bridge = CGVScheduleBridge(
        adapter, cache=CinemaScheduleCache(ttl_seconds=300, max_entries=16, clock=clock)
    )

    r1 = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    r2 = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383135", show_date="2026-11-23"
    )
    assert r1.from_cache is False
    assert r1.raw_cgv_room_label == "Cinema 3"
    assert r2.from_cache is True
    assert r2.raw_cgv_room_label == "Cinema 1 IMAX"
    assert adapter.get_cinema_schedules.await_count == 1


@pytest.mark.asyncio
async def test_cache_separates_different_cinemas_and_dates() -> None:
    """Cases 11 & 12: Different cinemas and different dates maintain separate cache keys."""
    clock = _FakeClock()
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(
        side_effect=[
            _make_schedule_response(cinema_id="006"),
            _make_schedule_response(cinema_id="014"),
            _make_schedule_response(cinema_id="006"),
        ]
    )
    cache = CinemaScheduleCache(ttl_seconds=300, max_entries=16, clock=clock)
    bridge = CGVScheduleBridge(adapter, cache=cache)

    await bridge.lookup_session_room(cinema_id="006", session_id="15383134", show_date="2026-11-23")
    await bridge.lookup_session_room(cinema_id="014", session_id="15383134", show_date="2026-11-23")
    await bridge.lookup_session_room(cinema_id="006", session_id="15383134", show_date="2026-11-24")

    assert adapter.get_cinema_schedules.await_count == 3
    assert cache.size == 3


@pytest.mark.asyncio
async def test_cache_refreshes_expired_entries_deterministically() -> None:
    """Case 13: Expired entries are refreshed when injectable clock advances past TTL."""
    clock = _FakeClock(initial=1000.0)
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(return_value=_make_schedule_response())
    bridge = CGVScheduleBridge(
        adapter, cache=CinemaScheduleCache(ttl_seconds=300.0, max_entries=16, clock=clock)
    )

    r1 = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    assert r1.from_cache is False

    clock.advance(299.0)
    r2 = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    assert r2.from_cache is True
    assert adapter.get_cinema_schedules.await_count == 1

    # Advance past 300s TTL -> must refresh
    clock.advance(2.0)
    r3 = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    assert r3.from_cache is False
    assert adapter.get_cinema_schedules.await_count == 2


@pytest.mark.asyncio
async def test_cache_lru_eviction_enforces_max_entries() -> None:
    """Case 14: LRU eviction removes least-recently-used key when max_entries is exceeded."""
    clock = _FakeClock()
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(
        side_effect=lambda cinema_id, date: _make_schedule_response(cinema_id=cinema_id)
    )
    cache = CinemaScheduleCache(ttl_seconds=300.0, max_entries=2, clock=clock)
    bridge = CGVScheduleBridge(adapter, cache=cache)

    # Insert cinema 001, then cinema 002
    await bridge.lookup_session_room(cinema_id="001", session_id="15383134", show_date="2026-11-23")
    await bridge.lookup_session_room(cinema_id="002", session_id="15383134", show_date="2026-11-23")
    assert cache.size == 2

    # Touch cinema 001 so cinema 002 becomes LRU
    hit_001 = await bridge.lookup_session_room(
        cinema_id="001", session_id="15383134", show_date="2026-11-23"
    )
    assert hit_001.from_cache is True

    # Insert cinema 003 -> must evict cinema 002, retaining 001 and 003
    await bridge.lookup_session_room(cinema_id="003", session_id="15383134", show_date="2026-11-23")
    assert cache.size == 2

    still_cached_001 = await bridge.lookup_session_room(
        cinema_id="001", session_id="15383134", show_date="2026-11-23"
    )
    assert still_cached_001.from_cache is True

    evicted_002 = await bridge.lookup_session_room(
        cinema_id="002", session_id="15383134", show_date="2026-11-23"
    )
    assert evicted_002.from_cache is False


@pytest.mark.asyncio
async def test_disabled_cache_always_fetches_fresh() -> None:
    """Case 15: Disabled cache never stores or reuses entries."""
    adapter = MagicMock()
    adapter.get_cinema_schedules = AsyncMock(return_value=_make_schedule_response())
    cache = CinemaScheduleCache(enabled=False, ttl_seconds=300.0, max_entries=16)
    bridge = CGVScheduleBridge(adapter, cache=cache)

    r1 = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    r2 = await bridge.lookup_session_room(
        cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    assert r1.from_cache is False
    assert r2.from_cache is False
    assert cache.size == 0
    assert adapter.get_cinema_schedules.await_count == 2
