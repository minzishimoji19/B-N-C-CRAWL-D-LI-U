"""Pydantic API request and response schemas."""

from app.schemas.catalog import (
    CinemaListApiResponse,
    CinemaListData,
    CinemaSchema,
    CinemaSpecialSchema,
    MovieListApiResponse,
    MovieListData,
    MovieSchema,
    ShowtimeListApiResponse,
    ShowtimeListData,
    ShowtimeSchema,
)
from app.schemas.common import (
    ErrorDetail,
    ErrorResponse,
    ResponseMeta,
    parse_strict_iso_date,
    validate_identifier,
)
from app.schemas.health import DatabaseHealthResponse, HealthResponse
from app.schemas.seatmap_snapshots import (
    CreateSeatMapSnapshotRequest,
    PricedSeatSchema,
    PricingDiagnosticsSchema,
    SeatMapSnapshotApiResponse,
    SeatMapSnapshotData,
    SeatPositionSchema,
    SeatRowSchema,
    SnapshotWarningSchema,
    SourceDiagnosticsSchema,
    SweetBoxPairSchema,
)

__all__ = [
    "CinemaListApiResponse",
    "CinemaListData",
    "CinemaSchema",
    "CinemaSpecialSchema",
    "CreateSeatMapSnapshotRequest",
    "DatabaseHealthResponse",
    "ErrorDetail",
    "ErrorResponse",
    "HealthResponse",
    "MovieListApiResponse",
    "MovieListData",
    "MovieSchema",
    "PricedSeatSchema",
    "PricingDiagnosticsSchema",
    "ResponseMeta",
    "SeatMapSnapshotApiResponse",
    "SeatMapSnapshotData",
    "SeatPositionSchema",
    "SeatRowSchema",
    "ShowtimeListApiResponse",
    "ShowtimeListData",
    "ShowtimeSchema",
    "SnapshotWarningSchema",
    "SourceDiagnosticsSchema",
    "SweetBoxPairSchema",
    "parse_strict_iso_date",
    "validate_identifier",
]
