"""Safe exception-to-HTTP error mapping for FastAPI endpoints."""

import logging

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.api.dependencies import get_request_id
from app.assets.capability_token import (
    CapabilityTokenConfigError,
    ExpiredCapabilityTokenError,
    InvalidCapabilityTokenError,
)
from app.assets.delivery import (
    AssetDeliveryForbiddenError,
    AssetDeliveryIntegrityError,
    AssetDeliveryNotFoundError,
)
from app.assets.exceptions import (
    AssetCommitAmbiguousError,
    AssetPromotionError,
    AssetValidationFailedError,
)
from app.exceptions.room_exceptions import (
    InvalidRoomMappingTransitionError,
    ModelVersionNotFoundError,
    RoomMappingConflictError,
    RoomMappingNotFoundError,
    RoomMappingValidationError,
    RoomModelNotFoundError,
    RoomNotFoundError,
    RoomPersistenceError,
)
from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVConfigurationError,
    CGVConnectionError,
    CGVIntegrationError,
    CGVRequestTimeoutError,
    CGVResponseError,
    CGVUpstreamError,
)
from app.schemas.common import ErrorDetail, ErrorResponse, ResponseMeta
from app.services.booking_requests.exceptions import (
    BookingRequestAccessDeniedError,
    BookingRequestConcurrencyError,
    BookingRequestNotFoundError,
    BookingRequestValidationError,
    IdempotencyExpiredError,
    IdempotencyFingerprintMismatchError,
    IdempotencyInProgressError,
    InvalidStateTransitionError,
    MissingIdempotencyKeyError,
    MissingOperatorIdError,
    PaymentAlreadyConfirmedError,
    PaymentNotYetConfirmedError,
    TerminalStateLockedError,
    UnrecognizedOperatorError,
)
from app.services.quotes.exceptions import (
    QuoteAccessDeniedError,
    QuoteConcurrencyError,
    QuoteExpiredError,
    QuoteInvalidSeatError,
    QuoteNotFoundError,
    QuoteStateError,
    SweetBoxIncompletePairError,
)
from app.services.snapshots.exceptions import (
    PricingConfigNotFoundError,
    SnapshotError,
    SnapshotNormalizationError,
    SnapshotNotFoundError,
    SnapshotPersistenceError,
    SnapshotPricingError,
)
from app.storage.exceptions import (
    AssetAlreadyExistsError,
    AssetNotFoundError,
    StorageIOError,
    StorageQuotaExceededError,
)
from app.validation.exceptions import GLBStreamError

logger = logging.getLogger("app.api.errors")


class APIValidationError(Exception):
    """Raised when a path or query parameter fails strict domain validation (HTTP 422)."""

    def __init__(self, message: str, *, code: str = "VALIDATION_ERROR") -> None:
        super().__init__(message)
        self.message = message
        self.code = code


def _build_error_response(
    request: Request,
    *,
    status_code: int,
    code: str,
    message: str,
) -> JSONResponse:
    """Construct a standardized ErrorResponse JSON payload without exposing sensitive details."""
    req_id = get_request_id(request)
    payload = ErrorResponse(
        error=ErrorDetail(code=code, message=message),
        meta=ResponseMeta(request_id=req_id),
    )
    return JSONResponse(
        status_code=status_code,
        content=payload.model_dump(),
        headers={"X-Request-ID": req_id},
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register safe, deterministic exception handlers on the FastAPI application."""

    @app.exception_handler(APIValidationError)
    async def handle_api_validation_error(
        request: Request, exc: APIValidationError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=exc.code,
            message=exc.message,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        errors = exc.errors()
        first_msg = "Request validation failed."
        if errors:
            loc = ".".join(str(part) for part in errors[0].get("loc", []) if part != "body")
            msg = errors[0].get("msg", "Invalid value")
            first_msg = f"Invalid value for '{loc}': {msg}" if loc else str(msg)
        return _build_error_response(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="VALIDATION_ERROR",
            message=first_msg,
        )

    @app.exception_handler(SnapshotNotFoundError)
    async def handle_snapshot_not_found(
        request: Request, exc: SnapshotNotFoundError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_404_NOT_FOUND,
            code="SNAPSHOT_NOT_FOUND",
            message="The requested seat-map snapshot was not found.",
        )

    @app.exception_handler(PricingConfigNotFoundError)
    async def handle_pricing_config_not_found(
        request: Request, exc: PricingConfigNotFoundError
    ) -> JSONResponse:
        logger.warning(
            "Pricing configuration unavailable (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="PRICING_CONFIG_UNAVAILABLE",
            message="Pricing configuration is not currently available.",
        )

    @app.exception_handler(SnapshotNormalizationError)
    async def handle_snapshot_normalization_error(
        request: Request, exc: SnapshotNormalizationError
    ) -> JSONResponse:
        logger.error(
            "Upstream CGV normalization error (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="UPSTREAM_NORMALIZATION_ERROR",
            message="Upstream cinema data could not be normalized.",
        )

    @app.exception_handler(SnapshotPricingError)
    async def handle_snapshot_pricing_error(
        request: Request, exc: SnapshotPricingError
    ) -> JSONResponse:
        logger.error(
            "Pricing calculation failure (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="PRICING_CALCULATION_ERROR",
            message="Seat pricing calculation failed.",
        )

    @app.exception_handler(SnapshotPersistenceError)
    async def handle_snapshot_persistence_error(
        request: Request, exc: SnapshotPersistenceError
    ) -> JSONResponse:
        logger.error(
            "Snapshot database persistence failure (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="SNAPSHOT_PERSISTENCE_ERROR",
            message="Snapshot data could not be persisted or retrieved.",
        )

    @app.exception_handler(CGVConfigurationError)
    async def handle_cgv_configuration_error(
        request: Request, exc: CGVConfigurationError
    ) -> JSONResponse:
        logger.error(
            "CGV integration configuration error (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="UPSTREAM_CGV_CONFIG_ERROR",
            message="Upstream cinema service integration is not configured.",
        )

    @app.exception_handler(CGVAuthenticationError)
    async def handle_cgv_authentication_error(
        request: Request, exc: CGVAuthenticationError
    ) -> JSONResponse:
        logger.warning(
            "CGV authentication failure (request_id=%s): %s",
            get_request_id(request),
            exc,
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="UPSTREAM_CGV_AUTH_ERROR",
            message="Upstream cinema service authentication failed.",
        )

    @app.exception_handler(CGVRequestTimeoutError)
    async def handle_cgv_timeout_error(
        request: Request, exc: CGVRequestTimeoutError
    ) -> JSONResponse:
        logger.warning(
            "CGV request timeout (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="UPSTREAM_CGV_TIMEOUT",
            message="Upstream cinema service timed out.",
        )

    @app.exception_handler(CGVConnectionError)
    async def handle_cgv_connection_error(
        request: Request, exc: CGVConnectionError
    ) -> JSONResponse:
        logger.warning(
            "CGV connection error (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="UPSTREAM_CGV_UNAVAILABLE",
            message="Upstream cinema service is temporarily unreachable.",
        )

    @app.exception_handler(CGVResponseError)
    @app.exception_handler(CGVUpstreamError)
    @app.exception_handler(CGVIntegrationError)
    async def handle_cgv_upstream_error(
        request: Request, exc: CGVIntegrationError
    ) -> JSONResponse:
        logger.warning(
            "CGV upstream error (%s, request_id=%s).",
            type(exc).__name__,
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="UPSTREAM_CGV_ERROR",
            message="Upstream cinema service returned an invalid or error response.",
        )

    @app.exception_handler(SnapshotError)
    async def handle_generic_snapshot_error(
        request: Request, exc: SnapshotError
    ) -> JSONResponse:
        logger.error(
            "Unhandled snapshot error (%s, request_id=%s).",
            type(exc).__name__,
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="SNAPSHOT_ERROR",
            message="An internal snapshot processing error occurred.",
        )

    @app.exception_handler(AssetValidationFailedError)
    async def handle_asset_validation_failed(
        request: Request, exc: AssetValidationFailedError
    ) -> JSONResponse:
        codes = ", ".join(e.code for e in exc.validation_result.errors) or "GLB_INVALID"
        return _build_error_response(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="GLB_VALIDATION_FAILED",
            message=f"Uploaded GLB failed validation ({codes}).",
        )

    @app.exception_handler(StorageQuotaExceededError)
    async def handle_storage_quota_exceeded(
        request: Request, exc: StorageQuotaExceededError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            code="ASSET_TOO_LARGE",
            message="Uploaded asset exceeds the configured maximum file size.",
        )

    @app.exception_handler(AssetAlreadyExistsError)
    async def handle_asset_already_exists(
        request: Request, exc: AssetAlreadyExistsError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code="ASSET_ALREADY_EXISTS",
            message="Target immutable asset version already exists.",
        )

    @app.exception_handler(AssetCommitAmbiguousError)
    async def handle_asset_commit_ambiguous(
        request: Request, exc: AssetCommitAmbiguousError
    ) -> JSONResponse:
        logger.error(
            "Ambiguous commit outcome during asset upload (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="ASSET_COMMIT_AMBIGUOUS",
            message="Asset commit outcome could not be confirmed; please verify before retrying.",
        )

    @app.exception_handler(AssetPromotionError)
    @app.exception_handler(StorageIOError)
    @app.exception_handler(GLBStreamError)
    async def handle_storage_io_error(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.error(
            "Storage/stream failure (%s, request_id=%s).",
            type(exc).__name__,
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="ASSET_STORAGE_UNAVAILABLE",
            message="Asset storage is temporarily unavailable.",
        )

    @app.exception_handler(RoomNotFoundError)
    @app.exception_handler(RoomModelNotFoundError)
    @app.exception_handler(ModelVersionNotFoundError)
    @app.exception_handler(AssetDeliveryNotFoundError)
    @app.exception_handler(AssetNotFoundError)
    async def handle_asset_not_found(
        request: Request, exc: Exception
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_404_NOT_FOUND,
            code="RESOURCE_NOT_FOUND",
            message="The requested room, model version, or asset was not found.",
        )

    @app.exception_handler(ExpiredCapabilityTokenError)
    async def handle_expired_capability_token(
        request: Request, exc: ExpiredCapabilityTokenError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="CAPABILITY_TOKEN_EXPIRED",
            message="Asset access token has expired.",
        )

    @app.exception_handler(InvalidCapabilityTokenError)
    async def handle_invalid_capability_token(
        request: Request, exc: InvalidCapabilityTokenError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="CAPABILITY_TOKEN_INVALID",
            message="Asset access token is invalid.",
        )

    @app.exception_handler(CapabilityTokenConfigError)
    async def handle_capability_token_config_error(
        request: Request, exc: CapabilityTokenConfigError
    ) -> JSONResponse:
        logger.error(
            "Asset capability token secret is not configured (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="ASSET_DELIVERY_NOT_CONFIGURED",
            message="Asset delivery authorization is not configured.",
        )

    @app.exception_handler(AssetDeliveryForbiddenError)
    async def handle_asset_delivery_forbidden(
        request: Request, exc: AssetDeliveryForbiddenError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_403_FORBIDDEN,
            code="ASSET_DELIVERY_FORBIDDEN",
            message="Access to the requested asset is forbidden.",
        )

    @app.exception_handler(AssetDeliveryIntegrityError)
    async def handle_asset_delivery_integrity_error(
        request: Request, exc: AssetDeliveryIntegrityError
    ) -> JSONResponse:
        logger.error(
            "Asset integrity mismatch detected during delivery (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code="ASSET_INTEGRITY_ERROR",
            message="The requested asset failed integrity verification.",
        )

    @app.exception_handler(RoomMappingNotFoundError)
    async def handle_room_mapping_not_found(
        request: Request, exc: RoomMappingNotFoundError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_404_NOT_FOUND,
            code="ROOM_MAPPING_NOT_FOUND",
            message=str(exc) or "The requested room mapping was not found.",
        )

    @app.exception_handler(RoomMappingValidationError)
    async def handle_room_mapping_validation_error(
        request: Request, exc: RoomMappingValidationError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="ROOM_MAPPING_VALIDATION_ERROR",
            message=str(exc) or "Room mapping validation failed.",
        )

    @app.exception_handler(RoomMappingConflictError)
    async def handle_room_mapping_conflict(
        request: Request, exc: RoomMappingConflictError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code="ROOM_MAPPING_CONFLICT",
            message=str(exc) or "Room mapping conflicts with an existing active mapping.",
        )

    @app.exception_handler(InvalidRoomMappingTransitionError)
    async def handle_invalid_room_mapping_transition(
        request: Request, exc: InvalidRoomMappingTransitionError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code="INVALID_ROOM_MAPPING_TRANSITION",
            message=str(exc) or "Requested room mapping state transition is not permitted.",
        )

    @app.exception_handler(RoomPersistenceError)
    async def handle_room_persistence_error(
        request: Request, exc: RoomPersistenceError
    ) -> JSONResponse:
        logger.error(
            "Room database persistence failure (request_id=%s).",
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            code="DATABASE_UNAVAILABLE",
            message="Database service is temporarily unavailable.",
        )

    @app.exception_handler(QuoteNotFoundError)
    async def handle_quote_not_found(
        request: Request, exc: QuoteNotFoundError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_404_NOT_FOUND,
            code="QUOTE_NOT_FOUND",
            message=str(exc) or "Booking quote not found.",
        )

    @app.exception_handler(QuoteAccessDeniedError)
    async def handle_quote_access_denied(
        request: Request, exc: QuoteAccessDeniedError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_403_FORBIDDEN,
            code="QUOTE_ACCESS_DENIED",
            message=str(exc) or "Access denied to quote.",
        )

    @app.exception_handler(QuoteInvalidSeatError)
    async def handle_quote_invalid_seat(
        request: Request, exc: QuoteInvalidSeatError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="QUOTE_INVALID_SEATS",
            message=str(exc) or "Invalid seats for quote.",
        )

    @app.exception_handler(SweetBoxIncompletePairError)
    async def handle_sweetbox_incomplete_pair(
        request: Request, exc: SweetBoxIncompletePairError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code="SWEETBOX_INCOMPLETE_PAIR",
            message=str(exc) or "Sweet Box pair must be selected atomically.",
        )

    @app.exception_handler(QuoteExpiredError)
    async def handle_quote_expired(
        request: Request, exc: QuoteExpiredError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code="QUOTE_EXPIRED",
            message=str(exc) or "Quote has expired.",
        )

    @app.exception_handler(QuoteConcurrencyError)
    async def handle_quote_concurrency(
        request: Request, exc: QuoteConcurrencyError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code="QUOTE_REVISED_CONCURRENTLY",
            message=str(exc) or "Quote was revised concurrently.",
        )

    @app.exception_handler(QuoteStateError)
    async def handle_quote_state_error(
        request: Request, exc: QuoteStateError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code="INVALID_QUOTE_STATE",
            message=str(exc) or "Illegal quote state transition.",
        )

    @app.exception_handler(BookingRequestNotFoundError)
    async def handle_booking_request_not_found(
        request: Request, exc: BookingRequestNotFoundError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_404_NOT_FOUND,
            code=exc.code,
            message=exc.message,
        )

    @app.exception_handler(BookingRequestAccessDeniedError)
    @app.exception_handler(UnrecognizedOperatorError)
    async def handle_booking_request_forbidden(
        request: Request, exc: BookingRequestAccessDeniedError | UnrecognizedOperatorError
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_403_FORBIDDEN,
            code=exc.code,
            message=exc.message,
        )

    @app.exception_handler(MissingOperatorIdError)
    @app.exception_handler(MissingIdempotencyKeyError)
    @app.exception_handler(BookingRequestValidationError)
    async def handle_booking_request_validation(
        request: Request,
        exc: MissingOperatorIdError
        | MissingIdempotencyKeyError
        | BookingRequestValidationError,
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=exc.code,
            message=exc.message,
        )

    @app.exception_handler(IdempotencyInProgressError)
    async def handle_idempotency_in_progress(
        request: Request, exc: IdempotencyInProgressError
    ) -> JSONResponse:
        resp = _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code=exc.code,
            message=exc.message,
        )
        resp.headers["Retry-After"] = "1"
        return resp

    @app.exception_handler(IdempotencyFingerprintMismatchError)
    @app.exception_handler(IdempotencyExpiredError)
    @app.exception_handler(BookingRequestConcurrencyError)
    @app.exception_handler(TerminalStateLockedError)
    @app.exception_handler(PaymentAlreadyConfirmedError)
    @app.exception_handler(PaymentNotYetConfirmedError)
    @app.exception_handler(InvalidStateTransitionError)
    async def handle_booking_request_conflict(
        request: Request,
        exc: IdempotencyFingerprintMismatchError
        | IdempotencyExpiredError
        | BookingRequestConcurrencyError
        | TerminalStateLockedError
        | PaymentAlreadyConfirmedError
        | PaymentNotYetConfirmedError
        | InvalidStateTransitionError,
    ) -> JSONResponse:
        return _build_error_response(
            request,
            status_code=status.HTTP_409_CONFLICT,
            code=exc.code,
            message=exc.message,
        )

    @app.exception_handler(Exception)
    async def handle_unhandled_exception(
        request: Request, exc: Exception
    ) -> JSONResponse:
        logger.exception(
            "Unhandled server exception (%s, request_id=%s).",
            type(exc).__name__,
            get_request_id(request),
        )
        return _build_error_response(
            request,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="INTERNAL_SERVER_ERROR",
            message="An unexpected server error occurred.",
        )
