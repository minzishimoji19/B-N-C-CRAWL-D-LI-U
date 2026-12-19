"""Admin-only operator endpoints for listing and inspecting booking quotes."""

import math
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_quote_service,
    get_response_meta,
    verify_admin_api_key,
)
from app.api.errors import APIValidationError
from app.db.models.quote import BookingQuoteRecord
from app.schemas.admin_quotes import (
    AdminQuoteDetailApiResponse,
    AdminQuoteDetailDTO,
    AdminQuoteListApiResponse,
    AdminQuoteListData,
    AdminQuoteSummaryDTO,
    AdminSnapshotContextDTO,
    PaginationMeta,
)
from app.schemas.common import ErrorResponse
from app.schemas.quote import QuoteBreakdownSchema
from app.services.quotes.service import QuoteService

router = APIRouter(
    prefix="/admin/quotes",
    tags=["admin-quotes"],
    dependencies=[Depends(verify_admin_api_key)],
    responses={
        401: {"model": ErrorResponse, "description": "Admin authorization required"},
    },
)

_VALID_STATUSES = {"DRAFT", "OFFERED", "ACCEPTED", "EXPIRED", "CANCELLED"}
_VALID_SORT_FIELDS = {
    "created_at",
    "updated_at",
    "expires_at",
    "cgv_original_total_vnd",
    "operator_selling_total_vnd",
    "version_id",
}


def _build_snapshot_context(quote: BookingQuoteRecord) -> AdminSnapshotContextDTO | None:
    """Build snapshot context if relationship is loaded."""
    snapshot = getattr(quote, "source_snapshot", None)
    if snapshot is None:
        return None
    return AdminSnapshotContextDTO(
        source_snapshot_id=snapshot.id,
        cinema_id=snapshot.cinema_id,
        session_id=snapshot.session_id,
        show_date=snapshot.show_date,
        retrieved_at=snapshot.retrieved_at,
    )


def _build_quote_summary(
    quote: BookingQuoteRecord, is_expired: bool
) -> AdminQuoteSummaryDTO:
    """Transform an ORM record into an AdminQuoteSummaryDTO."""
    effective_status = "EXPIRED" if is_expired else quote.quote_status
    diff_vnd = (
        (quote.operator_selling_total_vnd - quote.cgv_original_total_vnd)
        if quote.operator_selling_total_vnd is not None
        else None
    )
    raw_breakdown = quote.quote_breakdown_json or {}
    ord_seats = raw_breakdown.get("ordinary_seats", [])
    sb_pairs = raw_breakdown.get("sweetbox_pairs", [])
    component_count = len(ord_seats) + len(sb_pairs)
    total_seat_count = len(ord_seats) + (len(sb_pairs) * 2)

    return AdminQuoteSummaryDTO(
        quote_id=quote.id,
        source_snapshot_id=quote.source_snapshot_id,
        quote_status=effective_status,  # type: ignore[arg-type]
        cgv_original_total_vnd=quote.cgv_original_total_vnd,
        operator_selling_total_vnd=quote.operator_selling_total_vnd,
        price_difference_vnd=diff_vnd,
        comparison_status=quote.comparison_status,  # type: ignore[arg-type]
        version_id=quote.version_id,
        selected_component_count=component_count,
        total_seat_count=total_seat_count,
        operator_id=quote.operator_id,
        operator_notes=quote.operator_notes,
        created_at=quote.created_at,
        updated_at=quote.updated_at,
        expires_at=quote.expires_at,
        is_expired=is_expired,
        snapshot_context=_build_snapshot_context(quote),
    )


@router.get(
    "",
    response_model=AdminQuoteListApiResponse,
    summary="List booking quotes with filtering, search, and pagination (Admin only)",
    responses={
        422: {"model": ErrorResponse, "description": "Invalid filter or sort parameter"},
    },
)
async def list_admin_quotes(
    request: Request,
    page: int = Query(default=1, ge=1, description="Page number (1-based)"),
    page_size: int = Query(default=20, ge=1, le=100, description="Items per page"),
    status: str | None = Query(default=None, description="Filter by status: DRAFT, OFFERED, ACCEPTED, EXPIRED, CANCELLED"),
    search: str | None = Query(default=None, max_length=100, description="Search by quote ID, seat ID, or notes"),
    sort_by: str = Query(default="created_at", description="Field to sort by"),
    sort_order: Literal["asc", "desc", "ASC", "DESC"] = Query(default="desc", description="Sort direction"),
    db: AsyncSession = Depends(get_db),
    quote_service: QuoteService = Depends(get_quote_service),
) -> AdminQuoteListApiResponse:
    """Return a paginated list of quotes with server-side filters and sorting for operators."""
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

    items_with_expiry, total_items = await quote_service.list_quotes_admin(
        db,
        page=page,
        page_size=page_size,
        status_filter=clean_status,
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

    items = [_build_quote_summary(q, is_exp) for q, is_exp in items_with_expiry]

    return AdminQuoteListApiResponse(
        data=AdminQuoteListData(items=items, pagination=pagination),
        meta=get_response_meta(request),
    )


@router.get(
    "/{quote_id}",
    response_model=AdminQuoteDetailApiResponse,
    summary="Retrieve complete quote detail with breakdown and snapshot context (Admin only)",
    responses={
        404: {"model": ErrorResponse, "description": "Quote not found"},
    },
)
async def get_admin_quote_detail(
    request: Request,
    quote_id: UUID,
    db: AsyncSession = Depends(get_db),
    quote_service: QuoteService = Depends(get_quote_service),
) -> AdminQuoteDetailApiResponse:
    """Return full quote detail including all seat components, original prices, and selling prices."""
    quote, is_expired = await quote_service.get_quote_admin(db, quote_id=quote_id)

    breakdown = QuoteBreakdownSchema.model_validate(quote.quote_breakdown_json)
    effective_status = "EXPIRED" if is_expired else quote.quote_status
    diff_vnd = (
        (quote.operator_selling_total_vnd - quote.cgv_original_total_vnd)
        if quote.operator_selling_total_vnd is not None
        else None
    )

    detail_dto = AdminQuoteDetailDTO(
        quote_id=quote.id,
        source_snapshot_id=quote.source_snapshot_id,
        snapshot_context=_build_snapshot_context(quote),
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
        audit_trail=list(quote.audit_trail_json or []),
    )

    return AdminQuoteDetailApiResponse(
        data=detail_dto,
        meta=get_response_meta(request),
    )
