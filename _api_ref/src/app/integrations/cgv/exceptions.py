"""Explicit integration exceptions for the CGV adapter and session manager."""


class CGVIntegrationError(Exception):
    """Base exception for CGV integration failures."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class CGVConfigurationError(CGVIntegrationError):
    """Raised when required CGV credentials or signing secrets are missing."""


class CGVAuthenticationError(CGVIntegrationError):
    """Raised when CGV authentication fails or the active session is rejected."""


class CGVRequestTimeoutError(CGVIntegrationError):
    """Raised when an individual CGV HTTP attempt exceeds its timeout deadline."""


class CGVConnectionError(CGVIntegrationError):
    """Raised when establishing a network connection to CGV fails."""


class CGVUpstreamError(CGVIntegrationError):
    """Raised when CGV returns an unexpected HTTP error status."""


class CGVResponseError(CGVIntegrationError):
    """Raised when a CGV response payload is malformed or fails schema validation."""
