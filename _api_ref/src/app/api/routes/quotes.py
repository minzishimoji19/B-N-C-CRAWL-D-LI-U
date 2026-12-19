"""Booking quotes API endpoints."""

import hmac
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_quote_service,
    get_response_meta,
    rate_limit_quote_creation,
    verify_admin_api_key,
)
from app.core.config import get_settings
from app.db.models.quote import BookingQuoteRecord
from app.schemas.common import ErrorResponse
from app.schemas.quote import (
    QuoteAcceptRequest,
    QuoteApiResponse,
    QuoteBreakdownSchema,
    QuoteCancelRequest,
    QuoteCreateRequest,
    QuotePriceUpdateRequest,
    QuoteResponse,
)
from app.services.quotes.exceptions import QuoteAccessDeniedError
from app.services.quotes.service import QuoteService

router = APIRouter(prefix="/quotes", tags=["quotes"])


def _build_quote_response(
    quote: BookingQuoteRecord,
    is_expired: bool,
    customer_access_secret: str | None = None,
) -> QuoteResponse:
    """Transform an ORM BookingQuoteRecord into the public QuoteResponse schema."""
    breakdown = QuoteBreakdownSchema.model_validate(quote.quote_breakdown_json)
    effective_status = "EXPIRED" if is_expired else quote.quote_status
    diff_vnd = (
        (quote.operator_selling_total_vnd - quote.cgv_original_total_vnd)
        if quote.operator_selling_total_vnd is not None
        else None
    )
    return QuoteResponse(
        quote_id=quote.id,
        source_snapshot_id=quote.source_snapshot_id,
        quote_breakdown=breakdown,
        cgv_original_total_vnd=quote.cgv_original_total_vnd,
        operator_selling_total_vnd=quote.operator_selling_total_vnd,
        price_difference_vnd=diff_vnd,
        comparison_status=quote.comparison_status,  # type: ignore[arg-type]
        quote_status=effective_status,  # type: ignore[arg-type]
        version_id=quote.version_id,
        operator_id=quote.operator_id,
        operator_notes=quote.operator_notes,
        created_at=quote.created_at,
        updated_at=quote.updated_at,
        expires_at=quote.expires_at,
        is_expired=is_expired,
        customer_access_secret=customer_access_secret,
    )


@router.post(
    "",
    response_model=QuoteApiResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a DRAFT booking quote for selected seats",
    responses={
        422: {"model": ErrorResponse, "description": "Invalid or unselectable seats"},
        429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    },
)
async def create_quote(
    request: Request,
    payload: QuoteCreateRequest,
    db: AsyncSession = Depends(get_db),
    quote_service: QuoteService = Depends(get_quote_service),
    _rate_limit: None = Depends(rate_limit_quote_creation),
) -> QuoteApiResponse:
    """Create a DRAFT booking quote with server-calculated original totals and issue a capability token."""
    record, raw_token = await quote_service.create_quote(
        db,
        source_snapshot_id=payload.source_snapshot_id,
        seat_identities=payload.seat_identities,
    )
    return QuoteApiResponse(
        data=_build_quote_response(record, is_expired=False, customer_access_secret=raw_token),
        meta=get_response_meta(request),
    )


@router.get(
    "/{quote_id}",
    response_model=QuoteApiResponse,
    summary="Retrieve a booking quote by ID with capability token or admin authorization",
    responses={
        403: {"model": ErrorResponse, "description": "Missing or invalid access token"},
        404: {"model": ErrorResponse, "description": "Quote not found"},
    },
)
async def get_quote(
    request: Request,
    quote_id: UUID,
    x_quote_token: str | None = Header(default=None, alias="X-Quote-Token"),
    x_admin_api_key: str | None = Header(default=None, alias="X-Admin-Api-Key"),
    db: AsyncSession = Depends(get_db),
    quote_service: QuoteService = Depends(get_quote_service),
) -> QuoteApiResponse:
    """Retrieve quote details. Supports either customer X-Quote-Token or admin X-Admin-Api-Key."""
    settings = getattr(request.app.state, "settings", None) or get_settings()
    expected_admin = settings.ADMIN_API_KEY.strip() if settings.ADMIN_API_KEY else ""

    is_admin = False
    if x_admin_api_key and expected_admin and hmac.compare_digest(x_admin_api_key.strip(), expected_admin):
        is_admin = True

    record, is_expired = await quote_service.get_quote(
        db,
        quote_id=quote_id,
        raw_token=x_quote_token,
        is_admin=is_admin,
    )

    return QuoteApiResponse(
        data=_build_quote_response(record, is_expired=is_expired, customer_access_secret=None),
        meta=get_response_meta(request),
    )


@router.put(
    "/{quote_id}/price",
    response_model=QuoteApiResponse,
    summary="Operator sets or reprices quote selling totals (Admin authorization required)",
    dependencies=[Depends(verify_admin_api_key)],
    responses={
        401: {"model": ErrorResponse, "description": "Admin authorization required"},
        404: {"model": ErrorResponse, "description": "Quote not found"},
        409: {"model": ErrorResponse, "description": "Cannot modify price of accepted or cancelled quote"},
        422: {"model": ErrorResponse, "description": "Missing or invalid component prices"},
    },
)
async def update_quote_price(
    request: Request,
    quote_id: UUID,
    payload: QuotePriceUpdateRequest,
    db: AsyncSession = Depends(get_db),
    quote_service: QuoteService = Depends(get_quote_service),
) -> QuoteApiResponse:
    """Operator sets selling prices for all components and transitions quote to OFFERED state."""
    record = await quote_service.update_price(
        db,
        quote_id=quote_id,
        ordinary_seat_prices=payload.ordinary_seat_prices,
        sweetbox_pair_prices=payload.sweetbox_pair_prices,
        operator_notes=payload.operator_notes,
        operator_principal="ADMIN_API_CLIENT",
        expected_version_id=payload.expected_version_id,
    )
    return QuoteApiResponse(
        data=_build_quote_response(record, is_expired=False, customer_access_secret=None),
        meta=get_response_meta(request),
    )


@router.post(
    "/{quote_id}/accept",
    response_model=QuoteApiResponse,
    deprecated=True,
    summary="Legacy quote acceptance (deprecated in favor of POST /api/v1/booking-requests)",
    responses={
        403: {"model": ErrorResponse, "description": "Invalid capability token"},
        404: {"model": ErrorResponse, "description": "Quote not found"},
        409: {"model": ErrorResponse, "description": "Quote expired or revised concurrently"},
    },
)
async def accept_quote(
    request: Request,
    response: Response,
    quote_id: UUID,
    payload: QuoteAcceptRequest,
    x_quote_token: str | None = Header(default=None, alias="X-Quote-Token"),
    db: AsyncSession = Depends(get_db),
    quote_service: QuoteService = Depends(get_quote_service),
) -> QuoteApiResponse:
    """Legacy quote acceptance preserved for Sprint 2.6/2.7 backward compatibility.

    New customer booking flows must use POST /api/v1/booking-requests for atomic
    quote acceptance + booking request creation.
    """
    if not x_quote_token:
        raise QuoteAccessDeniedError("X-Quote-Token header is required to accept quote.")

    record = await quote_service.accept_quote(
        db,
        quote_id=quote_id,
        expected_version_id=payload.expected_version_id,
        raw_token=x_quote_token,
    )
    response.headers["Deprecation"] = "true"
    response.headers["Link"] = '</api/v1/booking-requests>; rel="successor-version"'
    return QuoteApiResponse(
        data=_build_quote_response(record, is_expired=False, customer_access_secret=None),
        meta=get_response_meta(request),
    )


@router.post(
    "/{quote_id}/cancel",
    response_model=QuoteApiResponse,
    summary="Cancel a quote (Customer capability token or Admin authorization required)",
    responses={
        403: {"model": ErrorResponse, "description": "Access denied"},
        404: {"model": ErrorResponse, "description": "Quote not found"},
        409: {"model": ErrorResponse, "description": "Cannot cancel already accepted or cancelled quote"},
    },
)
async def cancel_quote(
    request: Request,
    quote_id: UUID,
    payload: QuoteCancelRequest | None = None,
    x_quote_token: str | None = Header(default=None, alias="X-Quote-Token"),
    x_admin_api_key: str | None = Header(default=None, alias="X-Admin-Api-Key"),
    db: AsyncSession = Depends(get_db),
    quote_service: QuoteService = Depends(get_quote_service),
) -> QuoteApiResponse:
    """Cancel a DRAFT or OFFERED quote."""
    settings = getattr(request.app.state, "settings", None) or get_settings()
    expected_admin = settings.ADMIN_API_KEY.strip() if settings.ADMIN_API_KEY else ""

    is_admin = False
    if x_admin_api_key and expected_admin and hmac.compare_digest(x_admin_api_key.strip(), expected_admin):
        is_admin = True

    reason = payload.reason if payload else None
    record = await quote_service.cancel_quote(
        db,
        quote_id=quote_id,
        raw_token=x_quote_token,
        is_admin=is_admin,
        reason=reason,
    )
    return QuoteApiResponse(
        data=_build_quote_response(record, is_expired=False, customer_access_secret=None),
        meta=get_response_meta(request),
    )
