"""Static cinema room layout registry and deterministic preset resolver.

Purely represents physical auditorium geometry and seat categorization
(STANDARD, VIP, SWEETBOX) without querying real-time CGV seat availability
or persisting seatmap snapshots.
"""

from app.schemas.room_layouts import (
    StaticRoomDimensionsSchema,
    StaticRoomLayoutResolutionData,
    StaticRoomLayoutSchema,
    StaticRowTierRuleSchema,
)

STATIC_ROOM_LAYOUTS: tuple[StaticRoomLayoutSchema, ...] = (
    StaticRoomLayoutSchema(
        layout_id="standard-auditorium",
        layout_name="Phòng Chiếu Tiêu Chuẩn (Standard 2D/3D)",
        description="Cấu hình phòng chiếu bậc thang tiêu chuẩn 14 hàng x 20 ghế (Standard, VIP, Sweetbox).",
        total_seats=14 * 20,
        dimensions=StaticRoomDimensionsSchema(
            row_count=14,
            seats_per_row=20,
            seat_spacing=0.62,
            row_spacing=1.05,
            aisle_width=1.30,
            side_aisle_width=1.20,
            seat_width=0.52,
            seat_depth=0.56,
            seat_height=0.88,
            first_row_z=-7.5,
            first_row_elevation_y=0.25,
            row_elevation_step_y=0.26,
        ),
        row_tiers=[
            StaticRowTierRuleSchema(from_row_index=0, to_row_index=3, seat_type="STANDARD"),
            StaticRowTierRuleSchema(from_row_index=4, to_row_index=11, seat_type="VIP"),
            StaticRowTierRuleSchema(from_row_index=12, to_row_index=13, seat_type="SWEETBOX"),
        ],
    ),
    StaticRoomLayoutSchema(
        layout_id="imax-large",
        layout_name="Phòng Chiếu Lớn (IMAX / Starium)",
        description="Cấu hình phòng chiếu màn hình lớn 18 hàng x 24 ghế với độ dốc bậc thang rộng.",
        total_seats=18 * 24,
        dimensions=StaticRoomDimensionsSchema(
            row_count=18,
            seats_per_row=24,
            seat_spacing=0.62,
            row_spacing=1.05,
            aisle_width=1.35,
            side_aisle_width=1.20,
            seat_width=0.52,
            seat_depth=0.56,
            seat_height=0.88,
            first_row_z=-8.5,
            first_row_elevation_y=0.25,
            row_elevation_step_y=0.26,
        ),
        row_tiers=[
            StaticRowTierRuleSchema(from_row_index=0, to_row_index=4, seat_type="STANDARD"),
            StaticRowTierRuleSchema(from_row_index=5, to_row_index=15, seat_type="VIP"),
            StaticRowTierRuleSchema(from_row_index=16, to_row_index=17, seat_type="SWEETBOX"),
        ],
    ),
    StaticRoomLayoutSchema(
        layout_id="boutique-vip",
        layout_name="Phòng Chiếu Đặc Biệt (Gold Class / L'amour)",
        description="Cấu hình phòng chiếu boutique cao cấp 8 hàng x 12 ghế rộng rãi.",
        total_seats=8 * 12,
        dimensions=StaticRoomDimensionsSchema(
            row_count=8,
            seats_per_row=12,
            seat_spacing=0.82,
            row_spacing=1.35,
            aisle_width=1.40,
            side_aisle_width=1.30,
            seat_width=0.64,
            seat_depth=0.66,
            seat_height=0.92,
            first_row_z=-6.2,
            first_row_elevation_y=0.25,
            row_elevation_step_y=0.28,
        ),
        row_tiers=[
            StaticRowTierRuleSchema(from_row_index=0, to_row_index=5, seat_type="VIP"),
            StaticRowTierRuleSchema(from_row_index=6, to_row_index=7, seat_type="SWEETBOX"),
        ],
    ),
)

_LAYOUTS_BY_ID: dict[str, StaticRoomLayoutSchema] = {
    item.layout_id: item for item in STATIC_ROOM_LAYOUTS
}

# Optional explicit overrides keyed by (cinema_id, uppercase_normalized_room_name)
CINEMA_ROOM_LAYOUT_OVERRIDES: dict[tuple[str, str], str] = {}

_LARGE_FORMAT_KEYWORDS: tuple[str, ...] = ("IMAX", "STARIUM", "SCREENX", "4DX", "ULTRA")
_BOUTIQUE_KEYWORDS: tuple[str, ...] = (
    "GOLD CLASS",
    "GOLDCLASS",
    "L'AMOUR",
    "LAMOUR",
    "CINE & FORET",
    "CINE & LIVING",
    "PREMIUM",
    "SWEETBOX",
)


def list_static_room_layouts() -> list[StaticRoomLayoutSchema]:
    """Return all configured static cinema room layouts."""
    return list(STATIC_ROOM_LAYOUTS)


def get_static_room_layout_by_id(layout_id: str) -> StaticRoomLayoutSchema | None:
    """Return a single static room layout by identifier, or None if not found."""
    return _LAYOUTS_BY_ID.get(layout_id.strip().lower())


def resolve_static_room_layout(
    *,
    cinema_id: str | None = None,
    room_name: str | None = None,
    format_name: str | None = None,
) -> StaticRoomLayoutResolutionData:
    """Deterministically resolve a static room layout without external seatmap requests."""
    clean_cinema = cinema_id.strip() if cinema_id and cinema_id.strip() else None
    clean_room = room_name.strip() if room_name and room_name.strip() else None
    clean_format = format_name.strip() if format_name and format_name.strip() else None

    if clean_cinema and clean_room:
        override_id = CINEMA_ROOM_LAYOUT_OVERRIDES.get(
            (clean_cinema, clean_room.upper())
        )
        if override_id and override_id in _LAYOUTS_BY_ID:
            return StaticRoomLayoutResolutionData(
                cinema_id=clean_cinema,
                requested_room_name=clean_room,
                requested_format_name=clean_format,
                matched_rule="CINEMA_ROOM_OVERRIDE",
                layout=_LAYOUTS_BY_ID[override_id],
            )

    combined_hint = " ".join(
        part.upper() for part in (clean_room, clean_format) if part
    )

    if any(keyword in combined_hint for keyword in _LARGE_FORMAT_KEYWORDS):
        return StaticRoomLayoutResolutionData(
            cinema_id=clean_cinema,
            requested_room_name=clean_room,
            requested_format_name=clean_format,
            matched_rule="LARGE_FORMAT_KEYWORD",
            layout=_LAYOUTS_BY_ID["imax-large"],
        )

    if any(keyword in combined_hint for keyword in _BOUTIQUE_KEYWORDS):
        return StaticRoomLayoutResolutionData(
            cinema_id=clean_cinema,
            requested_room_name=clean_room,
            requested_format_name=clean_format,
            matched_rule="BOUTIQUE_KEYWORD",
            layout=_LAYOUTS_BY_ID["boutique-vip"],
        )

    return StaticRoomLayoutResolutionData(
        cinema_id=clean_cinema,
        requested_room_name=clean_room,
        requested_format_name=clean_format,
        matched_rule="DEFAULT_STANDARD",
        layout=_LAYOUTS_BY_ID["standard-auditorium"],
    )
