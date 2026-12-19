"""Domain exceptions for Booking Request workflow, idempotency, and operator actions."""


class BookingRequestError(Exception):
    """Base domain exception for booking request operations."""

    def __init__(self, message: str, *, code: str = "BOOKING_REQUEST_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


class BookingRequestNotFoundError(BookingRequestError):
    """Raised when a booking request cannot be found (HTTP 404)."""

    def __init__(self, message: str = "Booking request not found.") -> None:
        super().__init__(message, code="BOOKING_REQUEST_NOT_FOUND")


class BookingRequestAccessDeniedError(BookingRequestError):
    """Raised when a customer credential is missing or invalid (HTTP 403)."""

    def __init__(
        self,
        message: str = "Access denied to booking request.",
        *,
        code: str = "BOOKING_REQUEST_ACCESS_DENIED",
    ) -> None:
        super().__init__(message, code=code)


class MissingOperatorIdError(BookingRequestError):
    """Raised when X-Operator-Id header is missing or malformed (HTTP 422)."""

    def __init__(
        self,
        message: str = "Valid X-Operator-Id header is required for operator mutations.",
    ) -> None:
        super().__init__(message, code="MISSING_OPERATOR_ID")


class UnrecognizedOperatorError(BookingRequestError):
    """Raised when X-Operator-Id or fulfilling_operator_id is not in APPROVED_OPERATOR_IDS (HTTP 403)."""

    def __init__(
        self,
        message: str = "Operator identity is not in the approved operator whitelist.",
    ) -> None:
        super().__init__(message, code="UNRECOGNIZED_OPERATOR_IDENTITY")


class MissingIdempotencyKeyError(BookingRequestError):
    """Raised when Idempotency-Key header is missing or malformed (HTTP 422)."""

    def __init__(
        self,
        message: str = "Valid Idempotency-Key header is required.",
    ) -> None:
        super().__init__(message, code="MISSING_IDEMPOTENCY_KEY")


class BookingRequestValidationError(BookingRequestError):
    """Raised when transition inputs, reason codes, or fulfillment evidence fail domain validation (HTTP 422)."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "BOOKING_REQUEST_VALIDATION_ERROR",
    ) -> None:
        super().__init__(message, code=code)


class IdempotencyFingerprintMismatchError(BookingRequestError):
    """Raised when an Idempotency-Key is reused with a different quote, token, or payload (HTTP 409)."""

    def __init__(
        self,
        message: str = "Idempotency-Key has already been used with different request parameters.",
    ) -> None:
        super().__init__(message, code="IDEMPOTENCY_FINGERPRINT_MISMATCH")


class IdempotencyExpiredError(BookingRequestError):
    """Raised when an idempotent retry arrives after the configured replay TTL (HTTP 409)."""

    def __init__(
        self,
        message: str = (
            "Idempotency replay window has expired. Use GET /api/v1/booking-requests/by-quote/{quote_id} "
            "with X-Quote-Token to retrieve request status."
        ),
    ) -> None:
        super().__init__(message, code="IDEMPOTENCY_KEY_EXPIRED")


class IdempotencyInProgressError(BookingRequestError):
    """Raised when an identical idempotent request is concurrently executing (HTTP 409)."""

    def __init__(
        self,
        message: str = "An identical request with this Idempotency-Key is currently in progress.",
    ) -> None:
        super().__init__(message, code="REQUEST_IN_PROGRESS")


class BookingRequestConcurrencyError(BookingRequestError):
    """Raised when expected_version_id does not match current version_id (HTTP 409)."""

    def __init__(
        self,
        message: str = "Booking request was modified concurrently. Please refresh and retry.",
    ) -> None:
        super().__init__(message, code="REQUEST_CONCURRENCY_CONFLICT")


class TerminalStateLockedError(BookingRequestError):
    """Raised when attempting to modify or cancel a booking request in a terminal state (HTTP 409)."""

    def __init__(
        self,
        message: str = "Booking request is in a terminal state and cannot be modified.",
    ) -> None:
        super().__init__(message, code="TERMINAL_STATE_LOCKED")


class PaymentAlreadyConfirmedError(BookingRequestError):
    """Raised when customer attempts cancellation after payment confirmation or operator re-confirms payment (HTTP 409)."""

    def __init__(
        self,
        message: str = "Payment has already been confirmed. This operation is not permitted.",
    ) -> None:
        super().__init__(message, code="PAYMENT_ALREADY_CONFIRMED")


class PaymentNotYetConfirmedError(BookingRequestError):
    """Raised when operator attempts to fulfill a request before confirming payment receipt (HTTP 409)."""

    def __init__(
        self,
        message: str = "Customer payment must be confirmed before completing fulfillment.",
    ) -> None:
        super().__init__(message, code="PAYMENT_NOT_YET_CONFIRMED")


class InvalidStateTransitionError(BookingRequestError):
    """Raised when a requested status transition or action violates the state machine (HTTP 409)."""

    def __init__(
        self,
        message: str = "Requested booking request state transition is not permitted.",
        *,
        code: str = "INVALID_STATE_TRANSITION",
    ) -> None:
        super().__init__(message, code=code)
