"""Pure, deterministic PricingService for normalized CGV seat maps."""

from collections import defaultdict
from datetime import datetime, timezone

from app.integrations.cgv.normalized_models import (
    NormalizedSeatMap,
    NormalizedSeatPosition,
    NormalizedSeatStatus,
    NormalizedSeatType,
)
from app.services.pricing.models import (
    FrozenDict,
    PricedSeat,
    PricedSweetBoxPair,
    PricingConfig,
    PricingDiagnostics,
    PricingModel,
    PricingResult,
    PricingWarning,
)


class PricingService:
    """Calculates customer-facing selling prices from normalized seat maps and a PricingConfig."""

    def calculate_seatmap(
        self,
        normalized_seatmap: NormalizedSeatMap,
        pricing_config: PricingConfig,
        *,
        pricing_calculated_at: datetime | None = None,
    ) -> PricingResult:
        """Calculate selling prices using a single immutable PricingConfig snapshot."""
        if not isinstance(pricing_config, PricingConfig):
            raise TypeError("pricing_config must be a validated PricingConfig instance.")

        if pricing_calculated_at is None:
            calc_timestamp = datetime.now(timezone.utc)
        elif pricing_calculated_at.tzinfo is None:
            calc_timestamp = pricing_calculated_at.replace(tzinfo=timezone.utc)
        else:
            calc_timestamp = pricing_calculated_at

        # Bind immutable config snapshot values locally for the entire calculation
        version = pricing_config.pricing_version
        model = pricing_config.pricing_model
        currency = pricing_config.currency
        applied_deltas = pricing_config.applied_deltas_dict

        source_seats: list[NormalizedSeatPosition] = (
            list(normalized_seatmap.seats)
            if normalized_seatmap.seats
            else [
                pos
                for row in normalized_seatmap.rows
                for pos in row.positions
                if not pos.is_placeholder
            ]
        )

        priced_seats: list[PricedSeat] = []
        warnings: list[PricingWarning] = []

        unknown_type_count = 0
        missing_original_price_count = 0
        invalid_negative_price_count = 0

        for seat in source_seats:
            seat_status = seat.status if seat.status is not None else NormalizedSeatStatus.UNKNOWN
            has_valid_id = bool(seat.is_valid and seat.seat_id and seat.seat_id.strip())
            is_unknown_type = (
                seat.seat_type is None or seat.seat_type == NormalizedSeatType.UNKNOWN
            )
            is_missing_price = seat.original_price is None

            if not has_valid_id:
                warnings.append(
                    PricingWarning(
                        code="UNIDENTIFIABLE_SEAT",
                        message="Seat lacks a valid identifier and cannot be priced.",
                        seat_id=seat.seat_id,
                        row_label=seat.row or None,
                        column=seat.column,
                    )
                )

            if is_unknown_type:
                unknown_type_count += 1
                warnings.append(
                    PricingWarning(
                        code="UNKNOWN_SEAT_TYPE",
                        message=f"Cannot determine delta for UNKNOWN seat type ({seat.source_seat_type!r}).",
                        seat_id=seat.seat_id,
                        row_label=seat.row or None,
                        column=seat.column,
                    )
                )

            if is_missing_price:
                missing_original_price_count += 1
                warnings.append(
                    PricingWarning(
                        code="MISSING_ORIGINAL_PRICE",
                        message="Seat is missing original_price; selling_price cannot be calculated.",
                        seat_id=seat.seat_id,
                        row_label=seat.row or None,
                        column=seat.column,
                    )
                )

            applicable_delta: int | None = None
            selling_price: int | None = None

            if has_valid_id and not is_unknown_type and seat.seat_type is not None:
                applicable_delta = pricing_config.get_delta_for_seat_type(seat.seat_type)
                if not is_missing_price and seat.original_price is not None and applicable_delta is not None:
                    candidate_price = seat.original_price + applicable_delta
                    if candidate_price < 0:
                        invalid_negative_price_count += 1
                        warnings.append(
                            PricingWarning(
                                code="NEGATIVE_SELLING_PRICE",
                                message=(
                                    f"Calculated selling price ({candidate_price} VND) is negative "
                                    f"for original_price={seat.original_price} and delta={applicable_delta}."
                                ),
                                seat_id=seat.seat_id,
                                row_label=seat.row or None,
                                column=seat.column,
                            )
                        )
                    else:
                        selling_price = candidate_price

            is_priced = selling_price is not None
            is_selectable = (
                is_priced
                and has_valid_id
                and seat_status == NormalizedSeatStatus.AVAILABLE
            )

            priced_seats.append(
                PricedSeat(
                    seat_id=seat.seat_id,
                    identity_source=seat.identity_source,
                    is_valid_seat=has_valid_id,
                    source_seat_id=seat.source_seat_id,
                    area_code=seat.area_code,
                    area_number=seat.area_number,
                    row=seat.row,
                    column=seat.column,
                    source_order=seat.source_order,
                    seat_type=seat.seat_type,
                    source_seat_type=seat.source_seat_type,
                    seat_status=seat_status,
                    source_status=seat.source_status,
                    is_priced=is_priced,
                    is_selectable=is_selectable,
                    original_price=seat.original_price,
                    real_price=seat.real_price,
                    source_price=seat.source_price,
                    source_real_price=seat.source_real_price,
                    applicable_delta=applicable_delta,
                    selling_price=selling_price,
                    currency=currency,
                    pricing_version=version,
                    pricing_model=model,
                    pricing_calculated_at=calc_timestamp,
                    couple_code=seat.couple_code,
                    combo=seat.combo,
                    color_hex=seat.color_hex,
                )
            )

        # Sweet Box pair validation & aggregate pair calculation
        sweet_box_seats = [
            s for s in priced_seats if s.seat_type == NormalizedSeatType.SWEET_BOX
        ]
        non_sweet_box_couple_codes = {
            s.couple_code.strip()
            for s in priced_seats
            if s.seat_type != NormalizedSeatType.SWEET_BOX
            and s.couple_code
            and s.couple_code.strip()
        }

        grouped_by_couple: dict[str, list[PricedSeat]] = defaultdict(list)
        incomplete_pair_count = 0
        valid_pairs: list[PricedSweetBoxPair] = []

        for sb in sweet_box_seats:
            cleaned_code = sb.couple_code.strip() if sb.couple_code else ""
            if not cleaned_code:
                incomplete_pair_count += 1
                warnings.append(
                    PricingWarning(
                        code="INCOMPLETE_SWEET_BOX_PAIR",
                        message="Sweet Box seat is missing couple_code.",
                        seat_id=sb.seat_id,
                        row_label=sb.row or None,
                        column=sb.column,
                    )
                )
            else:
                grouped_by_couple[cleaned_code].append(sb)

        for code, group in grouped_by_couple.items():
            has_invalid_combo = any(
                s.combo is not None and s.combo != 2 for s in group
            )
            has_invalid_identity = any(
                not s.is_valid_seat or not s.seat_id for s in group
            )
            if (
                len(group) != 2
                or code in non_sweet_box_couple_codes
                or has_invalid_combo
                or has_invalid_identity
            ):
                incomplete_pair_count += 1
                warnings.append(
                    PricingWarning(
                        code="INCOMPLETE_SWEET_BOX_PAIR",
                        message=(
                            f"Sweet Box couple_code {code!r} does not form a valid 2-seat Sweet Box pair "
                            f"(found {len(group)} Sweet Box seat(s))."
                        ),
                        seat_id=group[0].seat_id if len(group) == 1 else None,
                        row_label=group[0].row if len(group) == 1 else None,
                        column=group[0].column if len(group) == 1 else None,
                        couple_code=code,
                    )
                )
                continue

            first, second = group[0], group[1]
            if (
                not first.is_priced
                or not second.is_priced
                or first.selling_price is None
                or second.selling_price is None
                or first.original_price is None
                or second.original_price is None
                or first.applicable_delta is None
                or second.applicable_delta is None
                or first.seat_id is None
                or second.seat_id is None
            ):
                incomplete_pair_count += 1
                unpriced_id = first.seat_id if not first.is_priced else second.seat_id
                warnings.append(
                    PricingWarning(
                        code="UNPRICED_SWEET_BOX_PAIR",
                        message=(
                            f"Sweet Box pair {code!r} cannot be priced because at least one seat "
                            "lacks a valid selling price."
                        ),
                        seat_id=unpriced_id,
                        couple_code=code,
                    )
                )
                continue

            valid_pairs.append(
                PricedSweetBoxPair(
                    couple_code=code,
                    seat_ids=(first.seat_id, second.seat_id),
                    original_pair_price=first.original_price + second.original_price,
                    pair_delta=first.applicable_delta + second.applicable_delta,
                    selling_pair_price=first.selling_price + second.selling_price,
                    currency=currency,
                    pricing_version=version,
                    pricing_model=model,
                    pricing_calculated_at=calc_timestamp,
                )
            )

        priced_count = sum(1 for s in priced_seats if s.is_priced)
        total_count = len(priced_seats)

        diagnostics = PricingDiagnostics(
            total_seats=total_count,
            priced_seats=priced_count,
            unpriced_seats=total_count - priced_count,
            available_seats=sum(
                1 for s in priced_seats if s.seat_status == NormalizedSeatStatus.AVAILABLE
            ),
            sold_seats=sum(
                1 for s in priced_seats if s.seat_status == NormalizedSeatStatus.SOLD
            ),
            unknown_status_seats=sum(
                1 for s in priced_seats if s.seat_status == NormalizedSeatStatus.UNKNOWN
            ),
            unknown_type_seats=unknown_type_count,
            missing_original_price_seats=missing_original_price_count,
            invalid_negative_price_seats=invalid_negative_price_count,
            sweet_box_seats=len(sweet_box_seats),
            valid_sweet_box_pairs=len(valid_pairs),
            incomplete_sweet_box_pairs=incomplete_pair_count,
        )

        return PricingResult(
            cinema_id=normalized_seatmap.cinema_id,
            session_id=normalized_seatmap.session_id,
            show_date=normalized_seatmap.show_date,
            pricing_version=version,
            pricing_model=model,
            currency=currency,
            pricing_calculated_at=calc_timestamp,
            applied_deltas=FrozenDict(applied_deltas),
            seats=tuple(priced_seats),
            sweet_box_pairs=tuple(valid_pairs),
            diagnostics=diagnostics,
            warnings=tuple(warnings),
        )

    def create_baseline_result(
        self,
        normalized_seatmap: NormalizedSeatMap,
        *,
        pricing_calculated_at: datetime | None = None,
    ) -> PricingResult:
        """Create a baseline unquoted pricing result directly preserving CGV source inventory.

        CRITICAL INVARIANTS:
        - pricing_version is None
        - pricing_model is PricingModel.CGV_BASELINE
        - selling_price is None (unquoted; does not fabricate or substitute prices)
        - applicable_delta is None
        - is_priced is False
        - is_selectable is True for valid AVAILABLE seats with nonnegative original_price
        - Sweet Box pair original prices are preserved from CGV source_price
        """
        if pricing_calculated_at is None:
            calc_timestamp = datetime.now(timezone.utc)
        elif pricing_calculated_at.tzinfo is None:
            calc_timestamp = pricing_calculated_at.replace(tzinfo=timezone.utc)
        else:
            calc_timestamp = pricing_calculated_at

        currency = "VND"

        source_seats: list[NormalizedSeatPosition] = (
            list(normalized_seatmap.seats)
            if normalized_seatmap.seats
            else [
                pos
                for row in normalized_seatmap.rows
                for pos in row.positions
                if not pos.is_placeholder
            ]
        )

        priced_seats: list[PricedSeat] = []
        warnings: list[PricingWarning] = []

        unknown_type_count = 0
        missing_original_price_count = 0
        invalid_negative_price_count = 0

        for seat in source_seats:
            seat_status = seat.status if seat.status is not None else NormalizedSeatStatus.UNKNOWN
            has_valid_id = bool(seat.is_valid and seat.seat_id and seat.seat_id.strip())
            is_unknown_type = (
                seat.seat_type is None or seat.seat_type == NormalizedSeatType.UNKNOWN
            )
            is_missing_price = seat.original_price is None
            is_negative_price = seat.original_price is not None and seat.original_price < 0

            if not has_valid_id:
                warnings.append(
                    PricingWarning(
                        code="UNIDENTIFIABLE_SEAT",
                        message="Seat lacks a valid identifier.",
                        seat_id=seat.seat_id,
                        row_label=seat.row or None,
                        column=seat.column,
                    )
                )

            if is_unknown_type:
                unknown_type_count += 1

            if is_missing_price:
                missing_original_price_count += 1
                warnings.append(
                    PricingWarning(
                        code="MISSING_ORIGINAL_PRICE",
                        message="Seat is missing original_price from CGV inventory.",
                        seat_id=seat.seat_id,
                        row_label=seat.row or None,
                        column=seat.column,
                    )
                )
            elif is_negative_price:
                invalid_negative_price_count += 1
                warnings.append(
                    PricingWarning(
                        code="NEGATIVE_ORIGINAL_PRICE",
                        message=f"Seat has invalid negative original_price ({seat.original_price} VND).",
                        seat_id=seat.seat_id,
                        row_label=seat.row or None,
                        column=seat.column,
                    )
                )

            is_selectable = (
                has_valid_id
                and not is_missing_price
                and not is_negative_price
                and seat_status == NormalizedSeatStatus.AVAILABLE
            )

            priced_seats.append(
                PricedSeat(
                    seat_id=seat.seat_id,
                    identity_source=seat.identity_source,
                    is_valid_seat=has_valid_id,
                    source_seat_id=seat.source_seat_id,
                    area_code=seat.area_code,
                    area_number=seat.area_number,
                    row=seat.row,
                    column=seat.column,
                    source_order=seat.source_order,
                    seat_type=seat.seat_type,
                    source_seat_type=seat.source_seat_type,
                    seat_status=seat_status,
                    source_status=seat.source_status,
                    is_priced=False,
                    is_selectable=is_selectable,
                    original_price=seat.original_price,
                    real_price=seat.real_price,
                    source_price=seat.source_price,
                    source_real_price=seat.source_real_price,
                    applicable_delta=None,
                    selling_price=None,
                    currency=currency,
                    pricing_version=None,
                    pricing_model=PricingModel.CGV_BASELINE,
                    pricing_calculated_at=calc_timestamp,
                    couple_code=seat.couple_code,
                    combo=seat.combo,
                    color_hex=seat.color_hex,
                )
            )

        # Sweet Box pair validation & baseline pair extraction
        sweet_box_seats = [
            s for s in priced_seats if s.seat_type == NormalizedSeatType.SWEET_BOX
        ]
        non_sweet_box_couple_codes = {
            s.couple_code.strip()
            for s in priced_seats
            if s.seat_type != NormalizedSeatType.SWEET_BOX
            and s.couple_code
            and s.couple_code.strip()
        }

        grouped_by_couple: dict[str, list[PricedSeat]] = defaultdict(list)
        incomplete_pair_count = 0
        valid_pairs: list[PricedSweetBoxPair] = []

        for sb in sweet_box_seats:
            cleaned_code = sb.couple_code.strip() if sb.couple_code else ""
            if not cleaned_code:
                incomplete_pair_count += 1
            else:
                grouped_by_couple[cleaned_code].append(sb)

        for code, group in grouped_by_couple.items():
            has_invalid_combo = any(
                s.combo is not None and s.combo != 2 for s in group
            )
            has_invalid_identity = any(
                not s.is_valid_seat or not s.seat_id for s in group
            )
            if (
                len(group) != 2
                or code in non_sweet_box_couple_codes
                or has_invalid_combo
                or has_invalid_identity
            ):
                incomplete_pair_count += 1
                continue

            first, second = group[0], group[1]
            if (
                first.seat_id is None
                or second.seat_id is None
                or first.original_price is None
                or second.original_price is None
                or first.original_price < 0
                or second.original_price < 0
            ):
                incomplete_pair_count += 1
                continue

            # Original pair price preserved from raw source_price if available, else sum
            raw_pair_price = (
                first.source_price
                if first.source_price is not None and first.source_price > 0
                else (first.original_price + second.original_price)
            )

            valid_pairs.append(
                PricedSweetBoxPair(
                    couple_code=code,
                    seat_ids=(first.seat_id, second.seat_id),
                    original_pair_price=raw_pair_price,
                    pair_delta=None,
                    selling_pair_price=None,
                    currency=currency,
                    pricing_version=None,
                    pricing_model=PricingModel.CGV_BASELINE,
                    pricing_calculated_at=calc_timestamp,
                )
            )

        diagnostics = PricingDiagnostics(
            total_seats=len(priced_seats),
            priced_seats=0,
            unpriced_seats=len(priced_seats),
            available_seats=sum(
                1 for s in priced_seats if s.seat_status == NormalizedSeatStatus.AVAILABLE
            ),
            sold_seats=sum(
                1 for s in priced_seats if s.seat_status == NormalizedSeatStatus.SOLD
            ),
            unknown_status_seats=sum(
                1 for s in priced_seats if s.seat_status == NormalizedSeatStatus.UNKNOWN
            ),
            unknown_type_seats=unknown_type_count,
            missing_original_price_seats=missing_original_price_count,
            invalid_negative_price_seats=invalid_negative_price_count,
            sweet_box_seats=len(sweet_box_seats),
            valid_sweet_box_pairs=len(valid_pairs),
            incomplete_sweet_box_pairs=incomplete_pair_count,
        )

        return PricingResult(
            cinema_id=normalized_seatmap.cinema_id,
            session_id=normalized_seatmap.session_id,
            show_date=normalized_seatmap.show_date,
            pricing_version=None,
            pricing_model=PricingModel.CGV_BASELINE,
            currency=currency,
            pricing_calculated_at=calc_timestamp,
            applied_deltas=FrozenDict({}),
            seats=tuple(priced_seats),
            sweet_box_pairs=tuple(valid_pairs),
            diagnostics=diagnostics,
            warnings=tuple(warnings),
        )
