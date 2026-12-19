"""Raw CGV upstream response models re-exported from cgv_mcp and session state model."""

from dataclasses import dataclass
from datetime import datetime

from cgv_mcp.models import (
    Cinema,
    CinemaDetail,
    CinemaListResponse,
    CinemaSchedule,
    CinemaScheduleResponse,
    CityGroup,
    Error,
    Language,
    LoginData,
    LoginResponse,
    Movie,
    MovieItem,
    MovieListResponse,
    MovieScheduleResponse,
    Schedule,
    Seat,
    SeatMapResponse,
    SeatRow,
    Session,
    Special,
)


@dataclass(slots=True, frozen=True)
class CGVSession:
    """In-memory-only CGV operator session credentials."""

    customer_id: str
    u_token: str
    authenticated_at: datetime

    def __repr__(self) -> str:
        """Redact sensitive identifiers if ever formatted in logs or tracebacks."""
        return (
            f"CGVSession(customer_id='***', u_token='***', "
            f"authenticated_at={self.authenticated_at.isoformat()})"
        )


__all__ = [
    "CGVSession",
    "Cinema",
    "CinemaDetail",
    "CinemaListResponse",
    "CinemaSchedule",
    "CinemaScheduleResponse",
    "CityGroup",
    "Error",
    "Language",
    "LoginData",
    "LoginResponse",
    "Movie",
    "MovieItem",
    "MovieListResponse",
    "MovieScheduleResponse",
    "Schedule",
    "Seat",
    "SeatMapResponse",
    "SeatRow",
    "Session",
    "Special",
]
