"""Public customer-facing REST API endpoints for Booking Requests."""

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_booking_request_service,
    get_db,
    get_response_meta,
)
from app.schemas.booking_request import (
    BookingRequestCreateRequest,
    CustomerBookingRequestApiResponse,
    CustomerBookingRequestCancelRequest,
    CustomerBookingRequestCreatedApiResponse,
)
from app.schemas.common import ErrorResponse
from app.services.booking_requests.service import BookingRequestService

router = APIRouter(prefix="/booking-requests", tags=["booking-requests"])


@router.post(
    "",
    response_model=CustomerBookingRequestCreatedApiResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Atomically accept an offered quote and create a customer booking request",
    responses={
        200: {
            "model": CustomerBookingRequestCreatedApiResponse,
            "description": "Idempotent replay of previously created booking request within TTL",
        },
        403: {"model": ErrorResponse, "description": "Missing or invalid X-Quote-Token"},
        404: {"model": ErrorResponse, "description": "Quote not found"},
        409: {
            "model": ErrorResponse,
            "description": "Quote state/expiry/version conflict or idempotency conflict",
        },
        422: {"model": ErrorResponse, "description": "Invalid customer payload or missing Idempotency-Key"},
    },
)
async def create_booking_request(
    request: Request,
    response: Response,
    payload: BookingRequestCreateRequest,
    x_quote_token: str | None = Header(default=None, alias="X-Quote-Token"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    db: AsyncSession = Depends(get_db),
    service: BookingRequestService = Depends(get_booking_request_service),
) -> CustomerBookingRequestCreatedApiResponse:
    """Create a BookingRequest from an eligible OFFERED quote with AES-256-GCM idempotency replay."""
    dto, is_replay = await service.create_booking_request(
        db,
        payload=payload,
        raw_quote_token=x_quote_token,
        raw_idempotency_key=idempotency_key,
        endpoint=request.url.path,
    )
    if is_replay:
        response.status_code = status.HTTP_200_OK
        response.headers["X-Idempotent-Replay"] = "true"
    return CustomerBookingRequestCreatedApiResponse(
        data=dto,
        meta=get_response_meta(request),
    )


@router.get(
    "/by-quote/{quote_id}",
    response_model=CustomerBookingRequestApiResponse,
    summary="Recover customer booking request status using parent quote capability token",
    responses={
        403: {"model": ErrorResponse, "description": "Missing or invalid X-Quote-Token"},
        404: {"model": ErrorResponse, "description": "Quote or booking request not found"},
    },
)
async def get_booking_request_by_quote(
    request: Request,
    quote_id: UUID,
    x_quote_token: str | None = Header(default=None, alias="X-Quote-Token"),
    db: AsyncSession = Depends(get_db),
    service: BookingRequestService = Depends(get_booking_request_service),
) -> CustomerBookingRequestApiResponse:
    """Retrieve customer-safe BookingRequest status associated with an accepted quote."""
    dto = await service.get_request_by_quote_for_customer(
        db,
        quote_id=quote_id,
        raw_quote_token=x_quote_token,
    )
    return CustomerBookingRequestApiResponse(
        data=dto,
        meta=get_response_meta(request),
    )


@router.get(
    "/{request_id}",
    response_model=CustomerBookingRequestApiResponse,
    summary="Retrieve customer booking request status using X-Booking-Request-Token",
    responses={
        403: {"model": ErrorResponse, "description": "Missing or invalid X-Booking-Request-Token"},
        404: {"model": ErrorResponse, "description": "Booking request not found"},
    },
)
async def get_booking_request(
    request: Request,
    request_id: UUID,
    x_booking_request_token: str | None = Header(
        default=None, alias="X-Booking-Request-Token"
    ),
    db: AsyncSession = Depends(get_db),
    service: BookingRequestService = Depends(get_booking_request_service),
) -> CustomerBookingRequestApiResponse:
    """Retrieve customer-safe BookingRequest details (internal operator notes strictly shielded)."""
    dto = await service.get_request_for_customer(
        db,
        request_id=request_id,
        raw_access_token=x_booking_request_token,
    )
    return CustomerBookingRequestApiResponse(
        data=dto,
        meta=get_response_meta(request),
    )


@router.post(
    "/{request_id}/cancel",
    response_model=CustomerBookingRequestApiResponse,
    summary="Cancel a customer booking request in permitted pre-payment states",
    responses={
        403: {"model": ErrorResponse, "description": "Missing or invalid X-Booking-Request-Token"},
        404: {"model": ErrorResponse, "description": "Booking request not found"},
        409: {
            "model": ErrorResponse,
            "description": "Payment already confirmed, terminal state locked, or concurrency conflict",
        },
    },
)
async def cancel_booking_request(
    request: Request,
    request_id: UUID,
    payload: CustomerBookingRequestCancelRequest,
    x_booking_request_token: str | None = Header(
        default=None, alias="X-Booking-Request-Token"
    ),
    db: AsyncSession = Depends(get_db),
    service: BookingRequestService = Depends(get_booking_request_service),
) -> CustomerBookingRequestApiResponse:
    """Cancel a booking request if in PENDING_REVIEW, AVAILABILITY_CONFIRMED, or pre-payment AWAITING_CUSTOMER_PAYMENT."""
    dto = await service.cancel_request_for_customer(
        db,
        request_id=request_id,
        raw_access_token=x_booking_request_token,
        expected_version_id=payload.expected_version_id,
        customer_notes=payload.customer_notes,
    )
    return CustomerBookingRequestApiResponse(
        data=dto,
        meta=get_response_meta(request),
    )
