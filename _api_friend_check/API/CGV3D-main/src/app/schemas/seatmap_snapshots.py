"""Request and response schemas for seat-map snapshot creation and retrieval APIs."""

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.integrations.cgv.normalized_models import (
    NormalizedSeatStatus,
    NormalizedSeatType,
    SeatIdentitySource,
)
from app.schemas.common import (
    ResponseMeta,
    parse_strict_iso_date,
    validate_identifier,
)
from app.services.pricing.models import PricedSeat, PricingModel
from app.services.snapshots.models import SnapshotBundle, SnapshotSourceType


class CreateSeatMapSnapshotRequest(BaseModel):
    """Request payload for POST /api/v1/seatmap-snapshots."""

    model_config = ConfigDict(extra="forbid")

    cinema_id: str
    session_id: str
    show_date: str
    cgv_room_label: str | None = Field(
        default=None,
        max_length=128,
        description=(
            "Optional non-authoritative client diagnostic hint. "
            "The server always resolves the physical room from the authoritative CGV schedule."
        ),
    )

    @field_validator("cinema_id", mode="before")
    @classmethod
    def check_cinema_id(cls, value: Any) -> str:
        return validate_identifier(value, "cinema_id")

    @field_validator("session_id", mode="before")
    @classmethod
    def check_session_id(cls, value: Any) -> str:
        return validate_identifier(value, "session_id")

    @field_validator("show_date", mode="before")
    @classmethod
    def check_show_date(cls, value: Any) -> str:
        parsed = parse_strict_iso_date(value, "show_date")
        return parsed.isoformat()


class SeatPositionSchema(BaseModel):
    """Spatial slot in an auditorium row (either a layout placeholder or a priced real seat)."""

    is_placeholder: bool
    row: str
    column: int
    source_order: int

    # Real seat & pricing fields (None for layout placeholders)
    seat_id: str | None = None
    identity_source: SeatIdentitySource | None = None
    is_valid_seat: bool = True
    source_seat_id: str | None = None
    area_code: str | None = None
    area_number: str | None = None
    seat_type: NormalizedSeatType | None = None
    source_seat_type: str | None = None
    seat_status: NormalizedSeatStatus | None = None
    source_status: str | None = None
    is_priced: bool = False
    is_selectable: bool = False
    original_price: int | None = None
    real_price: int | None = None
    source_price: int | None = None
    source_real_price: int | None = None
    applicable_delta: int | None = None
    selling_price: int | None = None
    currency: str | None = None
    pricing_version: int | None = None
    pricing_model: PricingModel | None = None
    pricing_calculated_at: datetime | None = None
    couple_code: str | None = None
    combo: int | None = None
    color_hex: str | None = None


class SeatRowSchema(BaseModel):
    """Auditorium row preserving spatial order, placeholders, and priced seats for 3D rendering."""

    row_label: str
    row_index: int
    positions: list[SeatPositionSchema] = Field(default_factory=list)


class PricedSeatSchema(BaseModel):
    """Flat real-seat record with upstream status and derived customer-facing selling price."""

    seat_id: str | None
    identity_source: SeatIdentitySource | None = None
    is_valid_seat: bool = True
    source_seat_id: str | None = None
    area_code: str | None = None
    area_number: str | None = None
    row: str
    column: int
    source_order: int
    seat_type: NormalizedSeatType | None
    source_seat_type: str | None = None
    seat_status: NormalizedSeatStatus
    source_status: str | None = None
    is_priced: bool
    is_selectable: bool
    original_price: int | None
    real_price: int | None = None
    source_price: int | None = None
    source_real_price: int | None = None
    applicable_delta: int | None
    selling_price: int | None
    currency: str
    pricing_version: int | None = None
    pricing_model: PricingModel
    pricing_calculated_at: datetime
    couple_code: str | None = None
    combo: int | None = None
    color_hex: str | None = None

    @classmethod
    def from_domain(cls, seat: PricedSeat) -> "PricedSeatSchema":
        return cls(**seat.model_dump())


class SweetBoxPairSchema(BaseModel):
    """Aggregate pricing and seat pairing metadata for a two-seat Sweet Box pair."""

    couple_code: str
    seat_ids: tuple[str, str]
    original_pair_price: int
    pair_delta: int | None = None
    selling_pair_price: int | None = None
    currency: str
    pricing_version: int | None = None
    pricing_model: PricingModel
    pricing_calculated_at: datetime


class SourceDiagnosticsSchema(BaseModel):
    """Source seat-map normalization diagnostics."""

    total_source_positions: int
    real_seat_count: int
    placeholder_count: int
    available_seat_count: int
    sold_seat_count: int
    unknown_status_count: int
    unknown_seat_type_count: int
    invalid_seat_count: int
    missing_original_price_count: int
    sweet_box_count: int
    incomplete_sweet_box_count: int


class PricingDiagnosticsSchema(BaseModel):
    """Seat-map pricing calculation diagnostics."""

    total_seats: int
    priced_seats: int
    unpriced_seats: int
    available_seats: int
    sold_seats: int
    unknown_status_seats: int
    unknown_type_seats: int
    missing_original_price_seats: int
    invalid_negative_price_seats: int
    sweet_box_seats: int
    valid_sweet_box_pairs: int
    incomplete_sweet_box_pairs: int


class SnapshotWarningSchema(BaseModel):
    """Unified machine-readable warning from normalization or pricing."""

    source: Literal["NORMALIZATION", "PRICING"]
    code: str
    message: str
    seat_id: str | None = None
    row_label: str | None = None
    column: int | None = None
    couple_code: str | None = None


class SeatMapSnapshotData(BaseModel):
    """Complete read-only seat-map snapshot representation with layout, pricing, and diagnostics."""

    source_snapshot_id: UUID
    pricing_snapshot_id: UUID
    cinema_id: str
    session_id: str
    show_date: str
    retrieved_at: datetime
    pricing_calculated_at: datetime
    pricing_version: int | None = None
    pricing_model: PricingModel
    currency: str
    source_type: SnapshotSourceType
    applied_deltas: dict[str, int]
    rows: list[SeatRowSchema]
    seats: list[PricedSeatSchema]
    sweet_box_pairs: list[SweetBoxPairSchema]
    source_diagnostics: SourceDiagnosticsSchema
    pricing_diagnostics: PricingDiagnosticsSchema
    warnings: list[SnapshotWarningSchema]

    @classmethod
    def from_bundle(cls, bundle: SnapshotBundle) -> "SeatMapSnapshotData":
        """Build the API response data from an immutable SnapshotBundle."""
        src = bundle.source_snapshot
        prc = bundle.pricing_snapshot
        prc_res = prc.pricing_result

        # Index priced seats by source_order for O(1) spatial grid assembly
        priced_by_order: dict[int, PricedSeat] = {
            s.source_order: s for s in prc_res.seats
        }

        rows_out: list[SeatRowSchema] = []
        for norm_row in src.seatmap.rows:
            positions_out: list[SeatPositionSchema] = []
            for pos in norm_row.positions:
                if pos.is_placeholder:
                    positions_out.append(
                        SeatPositionSchema(
                            is_placeholder=True,
                            row=pos.row,
                            column=pos.column,
                            source_order=pos.source_order,
                        )
                    )
                else:
                    priced_seat = priced_by_order.get(pos.source_order)
                    if priced_seat is not None:
                        positions_out.append(
                            SeatPositionSchema(
                                is_placeholder=False,
                                row=priced_seat.row,
                                column=priced_seat.column,
                                source_order=priced_seat.source_order,
                                seat_id=priced_seat.seat_id,
                                identity_source=priced_seat.identity_source,
                                is_valid_seat=priced_seat.is_valid_seat,
                                source_seat_id=priced_seat.source_seat_id,
                                area_code=priced_seat.area_code,
                                area_number=priced_seat.area_number,
                                seat_type=priced_seat.seat_type,
                                source_seat_type=priced_seat.source_seat_type,
                                seat_status=priced_seat.seat_status,
                                source_status=priced_seat.source_status,
                                is_priced=priced_seat.is_priced,
                                is_selectable=priced_seat.is_selectable,
                                original_price=priced_seat.original_price,
                                real_price=priced_seat.real_price,
                                source_price=priced_seat.source_price,
                                source_real_price=priced_seat.source_real_price,
                                applicable_delta=priced_seat.applicable_delta,
                                selling_price=priced_seat.selling_price,
                                currency=priced_seat.currency,
                                pricing_version=priced_seat.pricing_version,
                                pricing_model=priced_seat.pricing_model,
                                pricing_calculated_at=priced_seat.pricing_calculated_at,
                                couple_code=priced_seat.couple_code,
                                combo=priced_seat.combo,
                                color_hex=priced_seat.color_hex,
                            )
                        )
                    else:
                        positions_out.append(
                            SeatPositionSchema(
                                is_placeholder=False,
                                row=pos.row,
                                column=pos.column,
                                source_order=pos.source_order,
                                seat_id=pos.seat_id,
                                identity_source=pos.identity_source,
                                is_valid_seat=pos.is_valid,
                                source_seat_id=pos.source_seat_id,
                                area_code=pos.area_code,
                                area_number=pos.area_number,
                                seat_type=pos.seat_type,
                                source_seat_type=pos.source_seat_type,
                                seat_status=pos.status,
                                source_status=pos.source_status,
                                is_priced=False,
                                is_selectable=False,
                                original_price=pos.original_price,
                                real_price=pos.real_price,
                                source_price=pos.source_price,
                                source_real_price=pos.source_real_price,
                                couple_code=pos.couple_code,
                                combo=pos.combo,
                                color_hex=pos.color_hex,
                            )
                        )

            rows_out.append(
                SeatRowSchema(
                    row_label=norm_row.row_label,
                    row_index=norm_row.row_index,
                    positions=positions_out,
                )
            )

        warnings_out: list[SnapshotWarningSchema] = [
            SnapshotWarningSchema(
                source="NORMALIZATION",
                code=w.code,
                message=w.message,
                seat_id=w.seat_id,
                row_label=w.row_label,
                column=w.position_index,
            )
            for w in src.diagnostics.warnings
        ]
        warnings_out.extend(
            SnapshotWarningSchema(
                source="PRICING",
                code=w.code,
                message=w.message,
                seat_id=w.seat_id,
                row_label=w.row_label,
                column=w.column,
                couple_code=w.couple_code,
            )
            for w in prc_res.warnings
        )

        return cls(
            source_snapshot_id=bundle.source_snapshot_id,
            pricing_snapshot_id=bundle.pricing_snapshot_id,
            cinema_id=bundle.cinema_id,
            session_id=bundle.session_id,
            show_date=bundle.show_date,
            retrieved_at=bundle.retrieved_at,
            pricing_calculated_at=bundle.pricing_calculated_at,
            pricing_version=bundle.pricing_version,
            pricing_model=prc.pricing_model,
            currency=prc.currency,
            source_type=bundle.source_type,
            applied_deltas=dict(prc.applied_deltas),
            rows=rows_out,
            seats=[PricedSeatSchema.from_domain(s) for s in prc_res.seats],
            sweet_box_pairs=[
                SweetBoxPairSchema(**p.model_dump()) for p in prc_res.sweet_box_pairs
            ],
            source_diagnostics=SourceDiagnosticsSchema(
                **src.diagnostics.model_dump(exclude={"warnings"})
            ),
            pricing_diagnostics=PricingDiagnosticsSchema(
                **prc.diagnostics.model_dump()
            ),
            warnings=warnings_out,
        )


class SeatMapSnapshotApiResponse(BaseModel):
    """Standard API envelope for seat-map snapshot creation and retrieval."""

    data: SeatMapSnapshotData
    meta: ResponseMeta
