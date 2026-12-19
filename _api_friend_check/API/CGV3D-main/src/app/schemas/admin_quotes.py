"""Pydantic schemas and response envelopes for operator admin quote endpoints."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import ResponseMeta
from app.schemas.quote import QuoteBreakdownSchema


class PaginationMeta(BaseModel):
    """Metadata describing a paginated collection."""

    model_config = ConfigDict(frozen=True)

    page: int = Field(..., ge=1, description="Current page number (1-based)")
    page_size: int = Field(..., ge=1, description="Number of items requested per page")
    total_items: int = Field(..., ge=0, description="Total matching items in the database")
    total_pages: int = Field(..., ge=0, description="Total number of pages")
    has_next: bool = Field(..., description="Whether a next page exists")
    has_prev: bool = Field(..., description="Whether a previous page exists")


class AdminSnapshotContextDTO(BaseModel):
    """Contextual metadata from the source snapshot."""

    model_config = ConfigDict(frozen=True)

    source_snapshot_id: UUID
    cinema_id: str
    session_id: str
    show_date: str
    retrieved_at: datetime


class AdminQuoteSummaryDTO(BaseModel):
    """Summary representation of a quote for the admin listing table."""

    model_config = ConfigDict(frozen=True)

    quote_id: UUID
    source_snapshot_id: UUID
    quote_status: Literal["DRAFT", "OFFERED", "ACCEPTED", "EXPIRED", "CANCELLED"]
    cgv_original_total_vnd: int
    operator_selling_total_vnd: int | None
    price_difference_vnd: int | None
    comparison_status: Literal["UNQUOTED", "CHEAPER", "EQUAL", "MORE_EXPENSIVE"]
    version_id: int
    selected_component_count: int
    total_seat_count: int
    operator_id: str | None
    operator_notes: str | None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None
    is_expired: bool = False
    snapshot_context: AdminSnapshotContextDTO | None = None


class AdminQuoteListData(BaseModel):
    """Payload of the admin quote listing response."""

    model_config = ConfigDict(frozen=True)

    items: list[AdminQuoteSummaryDTO]
    pagination: PaginationMeta


class AdminQuoteListApiResponse(BaseModel):
    """Response envelope for admin quote listing."""

    data: AdminQuoteListData
    meta: ResponseMeta


class AdminQuoteDetailDTO(BaseModel):
    """Comprehensive representation of a single quote for the operator dashboard."""

    model_config = ConfigDict(frozen=True)

    quote_id: UUID
    source_snapshot_id: UUID
    snapshot_context: AdminSnapshotContextDTO | None
    quote_breakdown: QuoteBreakdownSchema
    cgv_original_total_vnd: int
    operator_selling_total_vnd: int | None
    price_difference_vnd: int | None
    comparison_status: Literal["UNQUOTED", "CHEAPER", "EQUAL", "MORE_EXPENSIVE"]
    quote_status: Literal["DRAFT", "OFFERED", "ACCEPTED", "EXPIRED", "CANCELLED"]
    version_id: int
    operator_id: str | None
    operator_notes: str | None
    created_at: datetime
    updated_at: datetime
    expires_at: datetime | None
    is_expired: bool = False
    audit_trail: list[dict[str, Any]] = Field(default_factory=list)


class AdminQuoteDetailApiResponse(BaseModel):
    """Response envelope for admin quote detail."""

    data: AdminQuoteDetailDTO
    meta: ResponseMeta
