"""Deterministic, pure normalization layer for raw CGV API responses."""

from collections import Counter

from app.integrations.cgv.models import (
    CinemaListResponse,
    CinemaScheduleResponse,
    MovieListResponse,
    MovieScheduleResponse,
    Seat,
    SeatMapResponse,
)
from app.integrations.cgv.normalized_models import (
    NormalizationWarning,
    NormalizedCinema,
    NormalizedCinemaSpecial,
    NormalizedMovie,
    NormalizedSeatMap,
    NormalizedSeatPosition,
    NormalizedSeatRow,
    NormalizedSeatStatus,
    NormalizedSeatType,
    NormalizedShowtime,
    SeatIdentitySource,
    SeatMapDiagnostics,
)


def _is_layout_placeholder(seat: Seat) -> bool:
    """Return True if a raw Seat slot represents an empty aisle/layout gap."""
    has_id = bool(seat.id and seat.id.strip())
    has_areacode = bool(seat.areacode and seat.areacode.strip())
    return (
        not has_id
        and not has_areacode
        and seat.status is None
        and seat.seat_type_name is None
        and seat.price is None
        and seat.real_price is None
    )


def _normalize_seat_type(raw_type: str | None) -> NormalizedSeatType:
    """Map CGV seat_type_name (never generic 'name') to NormalizedSeatType."""
    if not raw_type:
        return NormalizedSeatType.UNKNOWN
    cleaned = raw_type.strip().lower()
    if cleaned == "standard":
        return NormalizedSeatType.STANDARD
    if cleaned == "vip":
        return NormalizedSeatType.VIP
    if cleaned in ("sweet box", "sweetbox"):
        return NormalizedSeatType.SWEET_BOX
    return NormalizedSeatType.UNKNOWN


def _normalize_seat_status(raw_status: str | None) -> NormalizedSeatStatus:
    """Map CGV seat status conservatively; unknown/missing never becomes AVAILABLE."""
    if not raw_status:
        return NormalizedSeatStatus.UNKNOWN
    cleaned = raw_status.strip().lower()
    if cleaned == "empty":
        return NormalizedSeatStatus.AVAILABLE
    if cleaned == "sold":
        return NormalizedSeatStatus.SOLD
    return NormalizedSeatStatus.UNKNOWN


class CGVNormalizer:
    """Pure, stateless normalizer transforming raw CGV models into typed app models."""

    def normalize_cinemas(
        self, response: CinemaListResponse
    ) -> list[NormalizedCinema]:
        """Normalize city-grouped CGV cinemas into a flat list preserving source order."""
        normalized: list[NormalizedCinema] = []
        for city_group in response.data:
            for cinema in city_group.cinemas:
                normalized.append(
                    NormalizedCinema(
                        cinema_id=str(cinema.id),
                        cinema_code=cinema.code,
                        cinema_name=cinema.name,
                        address=cinema.address,
                        city=city_group.name,
                        latitude=cinema.latitude,
                        longitude=cinema.longitude,
                        is_gerp=cinema.is_gerp,
                        specials=[
                            NormalizedCinemaSpecial(
                                id=sp.id,
                                code=sp.code,
                                title=sp.title,
                                small_image=sp.small_image,
                                main_image=sp.main_image,
                            )
                            for sp in cinema.specials
                        ],
                    )
                )
        return normalized

    def normalize_movies(self, response: MovieListResponse) -> list[NormalizedMovie]:
        """Normalize CGV movie list preserving nullable fields as None."""
        return [
            NormalizedMovie(
                movie_id=str(movie.id),
                sku=movie.sku,
                title=movie.name,
                thumbnail=movie.thumbnail,
                release_date=movie.release_date,
                trailer=movie.movie_trailer,
                category_id=movie.category_id,
                category=movie.category,
                rating_code=movie.rating_code,
                rating_icon=movie.rating_icon,
                duration_minutes=movie.movie_endtime,
                is_booking=movie.is_booking,
                is_sneakshow=movie.is_sneakshow,
                is_new=movie.is_new,
                showing_date=movie.showing_date,
                codes=movie.codes,
            )
            for movie in response.data
        ]

    def normalize_movie_schedules(
        self,
        response: MovieScheduleResponse,
        *,
        movie_sku: str | None = None,
        movie_id: str | None = None,
    ) -> list[NormalizedShowtime]:
        """Normalize MovieScheduleResponse into flat showtime records."""
        showtimes: list[NormalizedShowtime] = []
        for schedule in response.data:
            for location in schedule.locations:
                for cinema in location.cinemas:
                    for language in cinema.languages:
                        for session in language.sessions:
                            showtimes.append(
                                NormalizedShowtime(
                                    session_id=str(session.id),
                                    cinema_id=str(session.cinema_id or cinema.id),
                                    cinema_name=cinema.name,
                                    city=location.name,
                                    movie_id=movie_id,
                                    movie_sku=movie_sku,
                                    show_date=schedule.date,
                                    start_time=session.time,
                                    end_time=session.cinox_endtime,
                                    room_name=session.room,
                                    theater=session.theater,
                                    format_name=language.name,
                                    language_code=language.code,
                                    cinema_type=language.cinema_type,
                                    showing_type=session.showing_type,
                                    remaining_seats=session.remaining_seats,
                                    is_booking=session.is_booking,
                                    showing_date_time=session.showing_date_time,
                                )
                            )
        return showtimes

    def normalize_cinema_schedules(
        self,
        response: CinemaScheduleResponse,
        *,
        cinema_id: str | None = None,
    ) -> list[NormalizedShowtime]:
        """Normalize CinemaScheduleResponse into flat showtime records."""
        showtimes: list[NormalizedShowtime] = []
        for schedule in response.data:
            for movie in schedule.movies:
                for language in movie.languages:
                    for session in language.sessions:
                        showtimes.append(
                            NormalizedShowtime(
                                session_id=str(session.id),
                                cinema_id=str(session.cinema_id or cinema_id or ""),
                                movie_id=str(movie.id),
                                movie_sku=movie.sku,
                                movie_title=movie.name,
                                show_date=schedule.date,
                                start_time=session.time,
                                end_time=session.cinox_endtime,
                                room_name=session.room,
                                theater=session.theater,
                                format_name=language.name,
                                language_code=language.code,
                                cinema_type=language.cinema_type,
                                showing_type=session.showing_type,
                                remaining_seats=session.remaining_seats,
                                is_booking=session.is_booking,
                                showing_date_time=session.showing_date_time,
                            )
                        )
        return showtimes

    def normalize_seatmap(
        self,
        response: SeatMapResponse,
        *,
        cinema_id: str | int,
        session_id: str | int,
        show_date: str,
    ) -> NormalizedSeatMap:
        """Normalize raw SeatMapResponse into spatial rows, seats, and diagnostics."""
        warnings: list[NormalizationWarning] = []
        rows: list[NormalizedSeatRow] = []
        real_seats: list[NormalizedSeatPosition] = []

        if not response.data:
            warnings.append(
                NormalizationWarning(
                    code="EMPTY_SEATMAP",
                    message="CGV seatmap response contained no row data.",
                )
            )
            return NormalizedSeatMap(
                cinema_id=str(cinema_id),
                session_id=str(session_id),
                show_date=show_date,
                rows=[],
                seats=[],
                diagnostics=SeatMapDiagnostics(warnings=warnings),
            )

        total_source_positions = 0
        placeholder_count = 0
        source_order = 0

        for row_idx, raw_row in enumerate(response.data):
            row_label = raw_row.label.strip() if raw_row.label else ""
            positions: list[NormalizedSeatPosition] = []

            for col_idx, raw_seat in enumerate(raw_row.seats):
                total_source_positions += 1

                if _is_layout_placeholder(raw_seat):
                    placeholder_count += 1
                    positions.append(
                        NormalizedSeatPosition(
                            is_placeholder=True,
                            row=row_label,
                            column=col_idx,
                            source_order=source_order,
                        )
                    )
                    source_order += 1
                    continue

                area_code = raw_seat.areacode.strip() if raw_seat.areacode else None
                if area_code == "":
                    area_code = None

                source_seat_id = raw_seat.id.strip() if raw_seat.id else None
                if source_seat_id == "":
                    source_seat_id = None

                # Rule A: Seat identity
                is_valid = True
                if area_code is not None:
                    seat_id: str | None = area_code
                    identity_source = SeatIdentitySource.AREACODE
                elif row_label and source_seat_id:
                    seat_id = f"fallback:{row_label}:{col_idx}:{source_seat_id}"
                    identity_source = SeatIdentitySource.FALLBACK
                    warnings.append(
                        NormalizationWarning(
                            code="MISSING_AREACODE_FALLBACK",
                            message="Seat missing areacode; deterministic fallback identifier assigned.",
                            row_label=row_label,
                            position_index=col_idx,
                            seat_id=seat_id,
                        )
                    )
                else:
                    seat_id = None
                    identity_source = SeatIdentitySource.UNIDENTIFIABLE
                    is_valid = False
                    warnings.append(
                        NormalizationWarning(
                            code="UNIDENTIFIABLE_SEAT",
                            message="Seat missing both areacode and deterministic row/id fields.",
                            row_label=row_label or None,
                            position_index=col_idx,
                        )
                    )

                # Rule C: Seat type (strictly from seat_type_name, never generic name)
                seat_type = _normalize_seat_type(raw_seat.seat_type_name)
                if seat_type == NormalizedSeatType.UNKNOWN:
                    warnings.append(
                        NormalizationWarning(
                            code="UNKNOWN_SEAT_TYPE",
                            message=f"Unrecognized seat_type_name: {raw_seat.seat_type_name!r}.",
                            row_label=row_label or None,
                            position_index=col_idx,
                            seat_id=seat_id,
                        )
                    )

                # Rule D: Seat status
                status = _normalize_seat_status(raw_seat.status)
                if status == NormalizedSeatStatus.UNKNOWN:
                    warnings.append(
                        NormalizationWarning(
                            code="UNKNOWN_SEAT_STATUS",
                            message=f"Unrecognized or missing seat status: {raw_seat.status!r}.",
                            row_label=row_label or None,
                            position_index=col_idx,
                            seat_id=seat_id,
                        )
                    )

                # Rule E: Original price preservation & Sweet Box per-seat semantics
                # In upstream CGV data, Sweet Box Seat.price is the combined 2-seat pair price,
                # while Seat.real_price is the per-seat adult baseline price.
                effective_original_price: int | None
                if seat_type == NormalizedSeatType.SWEET_BOX:
                    if (
                        raw_seat.real_price is not None
                        and not isinstance(raw_seat.real_price, bool)
                        and isinstance(raw_seat.real_price, int)
                        and raw_seat.real_price >= 0
                    ):
                        effective_original_price = raw_seat.real_price
                    else:
                        # Fallback to raw_seat.price // 2 requires strict validation:
                        # 1. combo == 2
                        # 2. price is an integer, excluding bool
                        # 3. price >= 0
                        # 4. price % 2 == 0
                        raw_price = raw_seat.price
                        is_strict_int_price = isinstance(raw_price, int) and not isinstance(
                            raw_price, bool
                        )
                        is_valid_fallback = (
                            raw_seat.combo == 2
                            and is_strict_int_price
                            and raw_price >= 0
                            and raw_price % 2 == 0
                        )
                        if is_valid_fallback:
                            effective_original_price = raw_price // 2
                        else:
                            effective_original_price = None
                            if raw_price is not None:
                                warnings.append(
                                    NormalizationWarning(
                                        code="INVALID_SWEET_BOX_PRICE_FALLBACK",
                                        message=(
                                            f"Sweet Box pair price fallback rejected: combo={raw_seat.combo!r}, "
                                            f"price={raw_price!r} (must be non-negative even integer with combo=2)."
                                        ),
                                        row_label=row_label or None,
                                        position_index=col_idx,
                                        seat_id=seat_id,
                                    )
                                )
                else:
                    if (
                        raw_seat.price is not None
                        and not isinstance(raw_seat.price, bool)
                        and isinstance(raw_seat.price, int)
                        and raw_seat.price >= 0
                    ):
                        effective_original_price = raw_seat.price
                    else:
                        effective_original_price = None

                if effective_original_price is None:
                    warnings.append(
                        NormalizationWarning(
                            code="MISSING_ORIGINAL_PRICE",
                            message="Seat missing upstream original price.",
                            row_label=row_label or None,
                            position_index=col_idx,
                            seat_id=seat_id,
                        )
                    )

                pos = NormalizedSeatPosition(
                    is_placeholder=False,
                    row=row_label,
                    column=col_idx,
                    source_order=source_order,
                    seat_id=seat_id,
                    identity_source=identity_source,
                    is_valid=is_valid,
                    source_seat_id=source_seat_id,
                    area_code=area_code,
                    area_number=raw_seat.areanumber,
                    source_row=raw_seat.row or None,
                    source_col=raw_seat.col or None,
                    seat_type=seat_type,
                    source_seat_type=raw_seat.seat_type_name,
                    status=status,
                    source_status=raw_seat.status,
                    original_price=effective_original_price,
                    real_price=raw_seat.real_price,
                    source_price=raw_seat.price,
                    source_real_price=raw_seat.real_price,
                    couple_code=raw_seat.couple_code,
                    combo=raw_seat.combo,
                    color_hex=raw_seat.seat_type_color,
                )
                positions.append(pos)
                real_seats.append(pos)
                source_order += 1

            rows.append(
                NormalizedSeatRow(
                    row_label=row_label,
                    row_index=row_idx,
                    positions=positions,
                )
            )

        # Rule F: Sweet Box pair metadata completeness validation
        sweet_box_seats = [
            s for s in real_seats if s.seat_type == NormalizedSeatType.SWEET_BOX
        ]
        couple_counts = Counter(
            s.couple_code.strip()
            for s in sweet_box_seats
            if s.couple_code and s.couple_code.strip()
        )
        incomplete_sweet_box_count = 0
        for sb in sweet_box_seats:
            code = sb.couple_code.strip() if sb.couple_code else ""
            if not code or sb.combo != 2 or couple_counts.get(code, 0) != 2:
                incomplete_sweet_box_count += 1
                warnings.append(
                    NormalizationWarning(
                        code="INCOMPLETE_SWEET_BOX_METADATA",
                        message="Sweet Box seat has missing couple_code, combo != 2, or unpaired couple_code.",
                        row_label=sb.row or None,
                        position_index=sb.column,
                        seat_id=sb.seat_id,
                    )
                )

        diagnostics = SeatMapDiagnostics(
            total_source_positions=total_source_positions,
            real_seat_count=len(real_seats),
            placeholder_count=placeholder_count,
            available_seat_count=sum(
                1 for s in real_seats if s.status == NormalizedSeatStatus.AVAILABLE
            ),
            sold_seat_count=sum(
                1 for s in real_seats if s.status == NormalizedSeatStatus.SOLD
            ),
            unknown_status_count=sum(
                1 for s in real_seats if s.status == NormalizedSeatStatus.UNKNOWN
            ),
            unknown_seat_type_count=sum(
                1 for s in real_seats if s.seat_type == NormalizedSeatType.UNKNOWN
            ),
            invalid_seat_count=sum(1 for s in real_seats if not s.is_valid),
            missing_original_price_count=sum(
                1 for s in real_seats if s.original_price is None
            ),
            sweet_box_count=len(sweet_box_seats),
            incomplete_sweet_box_count=incomplete_sweet_box_count,
            warnings=warnings,
        )

        return NormalizedSeatMap(
            cinema_id=str(cinema_id),
            session_id=str(session_id),
            show_date=show_date,
            rows=rows,
            seats=real_seats,
            diagnostics=diagnostics,
        )
