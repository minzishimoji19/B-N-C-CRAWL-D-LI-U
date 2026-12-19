"""Domain exceptions for booking quotes."""

class QuoteError(Exception):
    """Base exception for quote domain errors."""


class QuoteNotFoundError(QuoteError):
    """Raised when a requested quote ID is not found."""


class QuoteAccessDeniedError(QuoteError):
    """Raised when customer capability token or admin authorization fails."""


class QuoteInvalidSeatError(QuoteError):
    """Raised when requested seats are invalid, unselectable, or missing from snapshot."""


class SweetBoxIncompletePairError(QuoteError):
    """Raised when a Sweet Box pair is partially selected or malformed."""


class QuoteExpiredError(QuoteError):
    """Raised when attempting to accept an expired quote."""


class QuoteConcurrencyError(QuoteError):
    """Raised when optimistic concurrency version mismatch occurs."""


class QuoteStateError(QuoteError):
    """Raised when an illegal quote state transition is attempted."""
