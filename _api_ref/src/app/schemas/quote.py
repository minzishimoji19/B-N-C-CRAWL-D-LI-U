"""Pydantic schemas for booking quotes and breakdown components."""

from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.schemas.common import ResponseMeta


class OrdinarySeatBreakdown(BaseModel):
    """Component breakdown for an ordinary or VIP seat."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    seat_identity: str = Field(..., min_length=1, description="Canonical CGV seat identity")
    original_price_vnd: int = Field(..., ge=0, description="CGV original price in VND")
    operator_selling_price_vnd: int | None = Field(
        None, ge=0, description="Operator quoted selling price in VND"
    )


class SweetBoxPairBreakdown(BaseModel):
    """Component breakdown for a 2-seat Sweet Box pair."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    couple_code: str = Field(..., min_length=1, description="CGV Sweet Box couple code")
    seat_identities: tuple[str, str] = Field(
        ..., description="Exactly two canonical CGV seat identities forming the pair"
    )
    original_pair_price_vnd: int = Field(
        ..., ge=0, description="Raw CGV pair price in VND (counted once)"
    )
    operator_selling_pair_price_vnd: int | None = Field(
        None, ge=0, description="Operator quoted selling price for the pair in VND"
    )

    @field_validator("seat_identities")
    @classmethod
    def validate_pair_length(cls, val: tuple[str, str]) -> tuple[str, str]:
        if len(val) != 2:
            raise ValueError("Sweet Box seat_identities must contain exactly 2 seat IDs.")
        if val[0] == val[1]:
            raise ValueError("Sweet Box seat_identities must be distinct seats.")
        return val


class QuoteBreakdownSchema(BaseModel):
    """Canonical itemized breakdown for ordinary seats and Sweet Box pairs."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    ordinary_seats: tuple[OrdinarySeatBreakdown, ...] = Field(default_factory=tuple)
    sweetbox_pairs: tuple[SweetBoxPairBreakdown, ...] = Field(default_factory=tuple)

    @model_validator(mode="after")
    def validate_components(self) -> "QuoteBreakdownSchema":
        total_components = len(self.ordinary_seats) + len(self.sweetbox_pairs)
        if total_components == 0:
            raise ValueError("Quote breakdown must contain at least one ordinary seat or Sweet Box pair.")

        # Check for duplicate seat identities across components
        seen_seats: set[str] = set()
        for ord_seat in self.ordinary_seats:
            if ord_seat.seat_identity in seen_seats:
                raise ValueError(f"Duplicate seat identity in breakdown: {ord_seat.seat_identity}")
            seen_seats.add(ord_seat.seat_identity)

        for sb_pair in self.sweetbox_pairs:
            for s_id in sb_pair.seat_identities:
                if s_id in seen_seats:
                    raise ValueError(f"Duplicate seat identity in breakdown: {s_id}")
                seen_seats.add(s_id)

        # Check that either ALL selling prices are None, or ALL selling prices are not None
        selling_present: list[bool] = [
            s.operator_selling_price_vnd is not None for s in self.ordinary_seats
        ] + [
            p.operator_selling_pair_price_vnd is not None for p in self.sweetbox_pairs
        ]

        if any(selling_present) and not all(selling_present):
            raise ValueError("Partial quoting is invalid: all component selling prices must be set or all None.")

        return self

    @property
    def calculated_original_total(self) -> int:
        return sum(s.original_price_vnd for s in self.ordinary_seats) + sum(
            p.original_pair_price_vnd for p in self.sweetbox_pairs
        )

    @property
    def calculated_selling_total(self) -> int | None:
        if not self.ordinary_seats and not self.sweetbox_pairs:
            return None
        # If unquoted
        first_selling = (
            self.ordinary_seats[0].operator_selling_price_vnd
            if self.ordinary_seats
            else self.sweetbox_pairs[0].operator_selling_pair_price_vnd
        )
        if first_selling is None:
            return None
        return sum(s.operator_selling_price_vnd or 0 for s in self.ordinary_seats) + sum(
            p.operator_selling_pair_price_vnd or 0 for p in self.sweetbox_pairs
        )


class QuoteCreateRequest(BaseModel):
    """Payload to initiate a new quote draft for selected seats."""

    model_config = ConfigDict(extra="forbid")

    source_snapshot_id: UUID = Field(..., description="CGV source snapshot ID")
    seat_identities: list[str] = Field(
        ..., min_length=1, description="List of canonical CGV seat identities to quote"
    )


class QuotePriceUpdateRequest(BaseModel):
    """Payload for operator to set or update selling prices."""

    model_config = ConfigDict(extra="forbid")

    ordinary_seat_prices: dict[str, int] = Field(
        default_factory=dict,
        description="Mapping of seat_identity to selling price in VND (>= 0)",
    )
    sweetbox_pair_prices: dict[str, int] = Field(
        default_factory=dict,
        description="Mapping of couple_code to pair selling price in VND (>= 0)",
    )
    operator_notes: str | None = Field(
        None, max_length=1000, description="Operator notes or promotional rationale"
    )
    expected_version_id: int | None = Field(
        None, ge=1, description="Expected quote version ID for optimistic concurrency"
    )

    @field_validator("ordinary_seat_prices", "sweetbox_pair_prices")
    @classmethod
    def validate_nonneg_integers(cls, val: dict[str, int]) -> dict[str, int]:
        for k, v in val.items():
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                raise ValueError(f"Price for {k} must be a nonnegative integer (got {v!r}).")
        return val


class QuoteAcceptRequest(BaseModel):
    """Payload for customer to accept an offered quote."""

    model_config = ConfigDict(extra="forbid")

    expected_version_id: int = Field(
        ..., ge=1, description="Expected quote version ID for optimistic concurrency"
    )


class QuoteCancelRequest(BaseModel):
    """Optional payload when cancelling a quote."""

    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(None, max_length=500, description="Cancellation reason")


class QuoteResponse(BaseModel):
    """Full representation of a booking quote."""

    model_config = ConfigDict(frozen=True)

    quote_id: UUID
    source_snapshot_id: UUID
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
    customer_access_secret: str | None = None


class QuoteApiResponse(BaseModel):
    """Standard API response envelope for quote endpoints."""

    data: QuoteResponse
    meta: ResponseMeta

