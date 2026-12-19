"""CGV read-only integration layer."""

from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVConfigurationError,
    CGVConnectionError,
    CGVIntegrationError,
    CGVRequestTimeoutError,
    CGVResponseError,
    CGVUpstreamError,
)
from app.integrations.cgv.models import CGVSession
from app.integrations.cgv.normalized_models import (
    NormalizationWarning,
    NormalizedCinema,
    NormalizedCinemaSpecial,
    NormalizedMovie,
    NormalizedSeatMap,
    NormalizedSeatPosition,
    NormalizedSeatRow,
    NormalizedSeatStatus,
    NormalizedSeatType,
    NormalizedShowtime,
    SeatIdentitySource,
    SeatMapDiagnostics,
)
from app.integrations.cgv.normalizer import CGVNormalizer
from app.integrations.cgv.session import CGVSessionManager

__all__ = [
    "CGVAdapter",
    "CGVAuthenticationError",
    "CGVConfigurationError",
    "CGVConnectionError",
    "CGVIntegrationError",
    "CGVNormalizer",
    "CGVRequestTimeoutError",
    "CGVResponseError",
    "CGVSession",
    "CGVSessionManager",
    "CGVUpstreamError",
    "NormalizationWarning",
    "NormalizedCinema",
    "NormalizedCinemaSpecial",
    "NormalizedMovie",
    "NormalizedSeatMap",
    "NormalizedSeatPosition",
    "NormalizedSeatRow",
    "NormalizedSeatStatus",
    "NormalizedSeatType",
    "NormalizedShowtime",
    "SeatIdentitySource",
    "SeatMapDiagnostics",
]
