"""Administrative operator REST API endpoints for managing Booking Requests."""

import math
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_booking_request_operator_service,
    get_db,
    get_response_meta,
    verify_admin_api_key,
)
from app.api.errors import APIValidationError
from app.schemas.admin_quotes import PaginationMeta
from app.schemas.booking_request import (
    AdminBookingRequestDetailApiResponse,
    AdminBookingRequestListApiResponse,
    AdminBookingRequestListData,
    AdminBookingRequestStatusUpdateRequest,
    BookingRequestStatus,
)
from app.schemas.common import ErrorResponse
from app.services.booking_requests.operator_service import BookingRequestOperatorService

router = APIRouter(
    prefix="/admin/booking-requests",
    tags=["admin-booking-requests"],
    dependencies=[Depends(verify_admin_api_key)],
    responses={
        401: {"model": ErrorResponse, "description": "Admin authorization required"},
    },
)

_VALID_STATUSES = {s.value for s in BookingRequestStatus}
_VALID_SORT_FIELDS = {
    "created_at",
    "updated_at",
    "selling_total",
    "agreed_operator_selling_total_vnd",
}


@router.get(
    "",
    response_model=AdminBookingRequestListApiResponse,
    summary="List booking requests with masked PII, SLA overdue filters, search, and pagination",
    responses={
        422: {"model": ErrorResponse, "description": "Invalid filter or sort parameter"},
    },
)
async def list_admin_booking_requests(
    request: Request,
    page: int = Query(default=1, ge=1, description="Page number (1-based)"),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    status: str | None = Query(
        default=None,
        description="Filter by canonical 9-state request_status",
    ),
    is_overdue: bool | None = Query(
        default=None,
        description="Filter requests exceeding Claim, Verification, Payment, or Fulfillment SLA",
    ),
    search: str | None = Query(
        default=None,
        max_length=100,
        description="Search by request UUID, quote UUID, customer name, phone, booking ref, or seat ID",
    ),
    sort_by: str = Query(
        default="created_at",
        description="Sort field: created_at, updated_at, selling_total",
    ),
    sort_order: Literal["asc", "desc", "ASC", "DESC"] = Query(
        default="desc", description="Sort direction"
    ),
    db: AsyncSession = Depends(get_db),
    operator_service: BookingRequestOperatorService = Depends(
        get_booking_request_operator_service
    ),
) -> AdminBookingRequestListApiResponse:
    """Return paginated operator summary list with masked customer phone/email."""
    if status is not None:
        clean_status = status.strip().upper()
        if clean_status not in _VALID_STATUSES:
            raise APIValidationError(
                f"Status filter '{status}' is invalid. Allowed statuses: {', '.join(sorted(_VALID_STATUSES))}.",
                code="INVALID_STATUS_FILTER",
            )
    else:
        clean_status = None

    if sort_by not in _VALID_SORT_FIELDS:
        raise APIValidationError(
            f"Sort field '{sort_by}' is invalid. Allowed sort fields: {', '.join(sorted(_VALID_SORT_FIELDS))}.",
            code="INVALID_SORT_FIELD",
        )

    items, total_items = await operator_service.list_requests(
        db,
        page=page,
        page_size=page_size,
        status_filter=clean_status,
        is_overdue=is_overdue,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order.lower(),
    )

    total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0
    pagination = PaginationMeta(
        page=page,
        page_size=page_size,
        total_items=total_items,
        total_pages=total_pages,
        has_next=page < total_pages,
        has_prev=page > 1,
    )

    return AdminBookingRequestListApiResponse(
        data=AdminBookingRequestListData(items=items, pagination=pagination),
        meta=get_response_meta(request),
    )


@router.get(
    "/{request_id}",
    response_model=AdminBookingRequestDetailApiResponse,
    summary="Retrieve complete booking request detail with unmasked contact, SLAs, and audit trail",
    responses={
        404: {"model": ErrorResponse, "description": "Booking request not found"},
    },
)
async def get_admin_booking_request_detail(
    request: Request,
    request_id: UUID,
    db: AsyncSession = Depends(get_db),
    operator_service: BookingRequestOperatorService = Depends(
        get_booking_request_operator_service
    ),
) -> AdminBookingRequestDetailApiResponse:
    """Return full authorized operator detail view for a single BookingRequest."""
    detail = await operator_service.get_request_detail(db, request_id=request_id)
    return AdminBookingRequestDetailApiResponse(
        data=detail,
        meta=get_response_meta(request),
    )


@router.patch(
    "/{request_id}/status",
    response_model=AdminBookingRequestDetailApiResponse,
    summary="Transition booking request status, confirm payment, or record fulfillment evidence",
    responses={
        403: {
            "model": ErrorResponse,
            "description": "Unrecognized operator identity or operator attribution mismatch",
        },
        404: {"model": ErrorResponse, "description": "Booking request not found"},
        409: {
            "model": ErrorResponse,
            "description": "Invalid state transition, concurrency conflict, payment lock, or terminal state",
        },
        422: {
            "model": ErrorResponse,
            "description": "Missing X-Operator-Id, missing reason code, or incomplete fulfillment evidence",
        },
    },
)
async def update_admin_booking_request_status(
    request: Request,
    request_id: UUID,
    payload: AdminBookingRequestStatusUpdateRequest,
    x_operator_id: str | None = Header(default=None, alias="X-Operator-Id"),
    db: AsyncSession = Depends(get_db),
    operator_service: BookingRequestOperatorService = Depends(
        get_booking_request_operator_service
    ),
) -> AdminBookingRequestDetailApiResponse:
    """Execute a validated state machine transition or CONFIRM_PAYMENT action with optimistic locking."""
    detail = await operator_service.update_request_status(
        db,
        request_id=request_id,
        raw_operator_id=x_operator_id,
        payload=payload,
    )
    return AdminBookingRequestDetailApiResponse(
        data=detail,
        meta=get_response_meta(request),
    )
