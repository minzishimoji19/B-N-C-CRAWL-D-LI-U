"""Application-level normalized models for CGV catalog, schedules, and seat maps."""

from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


class NormalizedSeatType(str, Enum):
    """Normalized seat category."""

    STANDARD = "STANDARD"
    VIP = "VIP"
    SWEET_BOX = "SWEET_BOX"
    UNKNOWN = "UNKNOWN"


class NormalizedSeatStatus(str, Enum):
    """Normalized CGV seat availability status."""

    AVAILABLE = "AVAILABLE"
    SOLD = "SOLD"
    UNKNOWN = "UNKNOWN"


class SeatIdentitySource(str, Enum):
    """Origin of the normalized seat identifier."""

    AREACODE = "AREACODE"
    FALLBACK = "FALLBACK"
    UNIDENTIFIABLE = "UNIDENTIFIABLE"


class NormalizationWarning(BaseModel):
    """Machine-readable non-fatal warning produced during normalization."""

    model_config = ConfigDict(frozen=True)

    code: str
    message: str
    row_label: str | None = None
    position_index: int | None = None
    seat_id: str | None = None


class SeatMapDiagnostics(BaseModel):
    """Structured diagnostics derived from normalized seat-map results."""

    model_config = ConfigDict(frozen=True)

    total_source_positions: int = 0
    real_seat_count: int = 0
    placeholder_count: int = 0
    available_seat_count: int = 0
    sold_seat_count: int = 0
    unknown_status_count: int = 0
    unknown_seat_type_count: int = 0
    invalid_seat_count: int = 0
    missing_original_price_count: int = 0
    sweet_box_count: int = 0
    incomplete_sweet_box_count: int = 0
    warnings: tuple[NormalizationWarning, ...] = Field(default_factory=tuple)


class NormalizedCinemaSpecial(BaseModel):
    """Normalized special auditorium feature."""

    model_config = ConfigDict(frozen=True)

    id: int
    code: str
    title: str | None = None
    small_image: str
    main_image: str


class NormalizedCinema(BaseModel):
    """Normalized CGV cinema location."""

    model_config = ConfigDict(frozen=True)

    cinema_id: str
    cinema_code: str
    cinema_name: str
    address: str
    city: str
    latitude: str
    longitude: str
    is_gerp: bool
    specials: tuple[NormalizedCinemaSpecial, ...] = Field(default_factory=tuple)


class NormalizedMovie(BaseModel):
    """Normalized CGV movie item."""

    model_config = ConfigDict(frozen=True)

    movie_id: str
    sku: str
    title: str
    thumbnail: str
    release_date: str | None = None
    trailer: str | None = None
    category_id: int
    category: str
    rating_code: str
    rating_icon: str
    duration_minutes: int
    is_booking: bool
    is_sneakshow: bool
    is_new: bool
    showing_date: str
    codes: str


class NormalizedShowtime(BaseModel):
    """Normalized CGV showtime session."""

    model_config = ConfigDict(frozen=True)

    session_id: str
    cinema_id: str
    cinema_name: str | None = None
    city: str | None = None
    movie_id: str | None = None
    movie_sku: str | None = None
    movie_title: str | None = None
    show_date: str
    start_time: str
    end_time: str
    room_name: str
    theater: str
    format_name: str
    language_code: str
    cinema_type: str
    showing_type: str
    remaining_seats: int
    is_booking: bool
    showing_date_time: str


class NormalizedSeatPosition(BaseModel):
    """Normalized slot in a CGV auditorium row (real seat or layout placeholder)."""

    model_config = ConfigDict(frozen=True)

    is_placeholder: bool
    row: str
    column: int
    source_order: int

    # Real seat fields (None for layout placeholders)
    seat_id: str | None = None
    identity_source: SeatIdentitySource | None = None
    is_valid: bool = True
    source_seat_id: str | None = None
    area_code: str | None = None
    area_number: str | None = None
    source_row: str | None = None
    source_col: str | None = None
    seat_type: NormalizedSeatType | None = None
    source_seat_type: str | None = None
    status: NormalizedSeatStatus | None = None
    source_status: str | None = None
    original_price: int | None = None
    real_price: int | None = None
    source_price: int | None = None
    source_real_price: int | None = None
    couple_code: str | None = None
    combo: int | None = None
    color_hex: str | None = None


class NormalizedSeatRow(BaseModel):
    """Normalized auditorium row preserving all layout gaps and seats."""

    model_config = ConfigDict(frozen=True)

    row_label: str
    row_index: int
    positions: tuple[NormalizedSeatPosition, ...] = Field(default_factory=tuple)


class NormalizedSeatMap(BaseModel):
    """Normalized CGV auditorium seat map with spatial layout and diagnostics."""

    model_config = ConfigDict(frozen=True)

    cinema_id: str
    session_id: str
    show_date: str
    rows: tuple[NormalizedSeatRow, ...] = Field(default_factory=tuple)
    seats: tuple[NormalizedSeatPosition, ...] = Field(default_factory=tuple)
    diagnostics: SeatMapDiagnostics = Field(default_factory=SeatMapDiagnostics)
