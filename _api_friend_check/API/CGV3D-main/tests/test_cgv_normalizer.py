"""Comprehensive unit tests for CGVNormalizer and normalized models."""

import json
from pathlib import Path

from app.integrations.cgv import (
    CGVNormalizer,
    NormalizedSeatStatus,
    NormalizedSeatType,
    SeatIdentitySource,
)
from app.integrations.cgv.models import (
    CinemaListResponse,
    CinemaScheduleResponse,
    MovieListResponse,
    MovieScheduleResponse,
    SeatMapResponse,
)


def make_seat(**overrides) -> dict:
    """Build a synthetic raw CGV seat dictionary matching verified schema."""
    base = {
        "id": "1",
        "col": "",
        "row": "",
        "seat_type_name": "Standard",
        "seat_type_color": "#ab9c90",
        "areacode": "00100101",
        "areanumber": "00100101",
        "status": "Empty",
        "price": 79000,
        "real_price": 79000,
        "price_u22": 70000,
        "name": "Standard",
        "combo": 1,
        "couple_code": None,
    }
    base.update(overrides)
    return base


def test_standard_vip_and_sweet_box_normalization() -> None:
    """Normalizes Standard, VIP (even with name='Standard'), and Sweet Box seats."""
    raw = SeatMapResponse(
        data=[
            {
                "label": "A",
                "seats": [
                    make_seat(id="1", areacode="00100101", seat_type_name="Standard", price=79000, real_price=79000),
                    make_seat(id="2", areacode="00100201", seat_type_name="VIP", name="Standard", price=95000, real_price=95000),
                ],
            },
            {
                "label": "L",
                "seats": [
                    make_seat(
                        id="8",
                        areacode="01200401",
                        seat_type_name="Sweet Box",
                        name="Standard",
                        price=302000,
                        real_price=151000,
                        combo=2,
                        couple_code="82",
                    ),
                    make_seat(
                        id="7",
                        areacode="01200501",
                        seat_type_name="Sweet Box",
                        name="Standard",
                        price=302000,
                        real_price=151000,
                        combo=2,
                        couple_code="82",
                    ),
                ],
            },
        ]
    )

    normalizer = CGVNormalizer()
    res = normalizer.normalize_seatmap(raw, cinema_id="006", session_id="15383134", show_date="2026-11-23")

    assert res.diagnostics.real_seat_count == 4
    assert res.diagnostics.sweet_box_count == 2
    assert res.diagnostics.incomplete_sweet_box_count == 0

    std, vip, sb1, sb2 = res.seats
    assert std.seat_type == NormalizedSeatType.STANDARD
    assert std.original_price == 79000
    assert std.source_price == 79000
    assert std.source_real_price == 79000
    assert vip.seat_type == NormalizedSeatType.VIP
    assert vip.source_seat_type == "VIP"
    assert vip.original_price == 95000
    assert vip.source_price == 95000
    assert vip.source_real_price == 95000
    assert sb1.seat_type == NormalizedSeatType.SWEET_BOX
    assert sb1.couple_code == "82"
    assert sb1.combo == 2
    assert sb1.original_price == 151000
    assert sb1.real_price == 151000
    assert sb1.source_price == 302000
    assert sb1.source_real_price == 151000
    assert sb2.seat_id == "01200501"
    assert sb2.original_price == 151000
    assert sb2.source_price == 302000
    assert sb2.source_real_price == 151000


def test_repeated_cgv_id_across_rows_uses_unique_areacode() -> None:
    """Seats with the same CGV id in different rows remain distinct via areacode."""
    raw = SeatMapResponse(
        data=[
            {"label": "A", "seats": [make_seat(id="1", areacode="00100101")]},
            {"label": "B", "seats": [make_seat(id="1", areacode="00200101")]},
        ]
    )
    res = CGVNormalizer().normalize_seatmap(raw, cinema_id="006", session_id="1", show_date="2026-11-23")
    assert len(res.seats) == 2
    assert res.seats[0].seat_id == "00100101"
    assert res.seats[1].seat_id == "00200101"
    assert res.seats[0].source_seat_id == "1"
    assert res.seats[1].source_seat_id == "1"
    assert res.seats[0].identity_source == SeatIdentitySource.AREACODE


def test_missing_areacode_fallback_and_unidentifiable_seat() -> None:
    """Missing areacode uses deterministic fallback when row+id exist; otherwise invalid."""
    raw = SeatMapResponse(
        data=[
            {
                "label": "C",
                "seats": [
                    make_seat(id="5", areacode=None),
                    make_seat(id=None, areacode=None, status="Empty", seat_type_name="Standard", price=79000),
                ],
            }
        ]
    )
    res = CGVNormalizer().normalize_seatmap(raw, cinema_id="006", session_id="1", show_date="2026-11-23")

    fallback_seat, invalid_seat = res.seats
    assert fallback_seat.identity_source == SeatIdentitySource.FALLBACK
    assert fallback_seat.seat_id == "fallback:C:0:5"
    assert fallback_seat.is_valid is True

    assert invalid_seat.identity_source == SeatIdentitySource.UNIDENTIFIABLE
    assert invalid_seat.seat_id is None
    assert invalid_seat.is_valid is False
    assert res.diagnostics.invalid_seat_count == 1
    codes = {w.code for w in res.diagnostics.warnings}
    assert "MISSING_AREACODE_FALLBACK" in codes
    assert "UNIDENTIFIABLE_SEAT" in codes


def test_placeholders_and_spatial_order_preservation() -> None:
    """Layout placeholders are preserved in rows, excluded from real seats, and unpriced."""
    raw = SeatMapResponse(
        data=[
            {
                "label": "A",
                "seats": [
                    {"col": "", "row": ""},
                    make_seat(id="10", areacode="00100201"),
                    {"col": "", "row": ""},
                ],
            }
        ]
    )
    res = CGVNormalizer().normalize_seatmap(raw, cinema_id="006", session_id="1", show_date="2026-11-23")

    assert res.diagnostics.total_source_positions == 3
    assert res.diagnostics.placeholder_count == 2
    assert res.diagnostics.real_seat_count == 1
    assert len(res.rows[0].positions) == 3
    assert len(res.seats) == 1

    p0, s1, p2 = res.rows[0].positions
    assert p0.is_placeholder is True and p0.column == 0 and p0.source_order == 0
    assert p0.status is None and p0.original_price is None and p0.seat_id is None
    assert s1.is_placeholder is False and s1.column == 1 and s1.source_order == 1
    assert p2.is_placeholder is True and p2.column == 2 and p2.source_order == 2


def test_seat_status_and_type_mapping_edge_cases() -> None:
    """Empty->AVAILABLE, Sold->SOLD, unknown/missing status & type->UNKNOWN."""
    raw = SeatMapResponse(
        data=[
            {
                "label": "D",
                "seats": [
                    make_seat(id="1", areacode="00400101", status="Empty"),
                    make_seat(id="2", areacode="00400201", status="Sold"),
                    make_seat(id="3", areacode="00400301", status="Blocked", seat_type_name="GoldClass"),
                    make_seat(id="4", areacode="00400401", status=None, seat_type_name=None, price=None, real_price=None),
                ],
            }
        ]
    )
    res = CGVNormalizer().normalize_seatmap(raw, cinema_id="006", session_id="1", show_date="2026-11-23")

    assert [s.status for s in res.seats] == [
        NormalizedSeatStatus.AVAILABLE,
        NormalizedSeatStatus.SOLD,
        NormalizedSeatStatus.UNKNOWN,
        NormalizedSeatStatus.UNKNOWN,
    ]
    assert res.seats[2].seat_type == NormalizedSeatType.UNKNOWN
    assert res.seats[2].source_seat_type == "GoldClass"
    assert res.seats[3].seat_type == NormalizedSeatType.UNKNOWN
    assert res.seats[3].original_price is None
    assert res.diagnostics.available_seat_count == 1
    assert res.diagnostics.sold_seat_count == 1
    assert res.diagnostics.unknown_status_count == 2
    assert res.diagnostics.unknown_seat_type_count == 2
    assert res.diagnostics.missing_original_price_count == 1


def test_incomplete_sweet_box_pair_metadata_reports_warnings() -> None:
    """Orphaned or incomplete Sweet Box seats are preserved individually and flagged."""
    raw = SeatMapResponse(
        data=[
            {
                "label": "M",
                "seats": [
                    make_seat(id="1", areacode="01300101", seat_type_name="Sweet Box", combo=2, couple_code="99"),
                    make_seat(id="2", areacode="01300201", seat_type_name="Sweet Box", combo=1, couple_code=None),
                ],
            }
        ]
    )
    res = CGVNormalizer().normalize_seatmap(raw, cinema_id="006", session_id="1", show_date="2026-11-23")
    assert res.diagnostics.sweet_box_count == 2
    assert res.diagnostics.incomplete_sweet_box_count == 2
    assert sum(1 for w in res.diagnostics.warnings if w.code == "INCOMPLETE_SWEET_BOX_METADATA") == 2


def test_sweet_box_price_fallback_safety_conditions() -> None:
    """Verifies that Sweet Box price fallback to price // 2 enforces all 4 safety conditions."""
    normalizer = CGVNormalizer()

    # 1. Valid pair-price fallback: combo=2, price=302000 (even non-negative int), real_price=None
    valid_raw = SeatMapResponse(
        data=[
            {
                "label": "L",
                "seats": [
                    make_seat(
                        id="1",
                        areacode="01200101",
                        seat_type_name="Sweet Box",
                        combo=2,
                        couple_code="82",
                        price=302000,
                        real_price=None,
                    )
                ],
            }
        ]
    )
    res_valid = normalizer.normalize_seatmap(
        valid_raw, cinema_id="006", session_id="1", show_date="2026-11-23"
    )
    s_valid = res_valid.seats[0]
    assert s_valid.original_price == 151000
    assert s_valid.source_price == 302000
    assert s_valid.source_real_price is None
    assert not any(w.code == "INVALID_SWEET_BOX_PRICE_FALLBACK" for w in res_valid.diagnostics.warnings)

    # 2. Invalid fallback cases:
    #   a. Missing combo (combo=None)
    #   b. Combo other than 2 (combo=1, combo=3)
    #   c. Odd pair price (price=302001)
    #   d. Negative pair price (price=-302000)
    #   e. Boolean pair price (price=True)
    invalid_cases = [
        ("missing_combo", {"combo": None, "price": 302000}),
        ("combo_1", {"combo": 1, "price": 302000}),
        ("combo_3", {"combo": 3, "price": 302000}),
        ("odd_price", {"combo": 2, "price": 302001}),
        ("negative_price", {"combo": 2, "price": -302000}),
        ("bool_price", {"combo": 2, "price": True}),
    ]

    for label, seat_kwargs in invalid_cases:
        raw_invalid = SeatMapResponse(
            data=[
                {
                    "label": "L",
                    "seats": [
                        make_seat(
                            id="1",
                            areacode="01200101",
                            seat_type_name="Sweet Box",
                            couple_code="82",
                            real_price=None,
                            **seat_kwargs,
                        )
                    ],
                }
            ]
        )
        res_inv = normalizer.normalize_seatmap(
            raw_invalid, cinema_id="006", session_id="1", show_date="2026-11-23"
        )
        s_inv = res_inv.seats[0]
        assert s_inv.original_price is None, f"Failed for case {label}: original_price must be None"
        assert s_inv.source_price == seat_kwargs["price"], f"Failed for case {label}: source_price lost"
        assert s_inv.source_real_price is None
        warning_codes = [w.code for w in res_inv.diagnostics.warnings]
        assert "INVALID_SWEET_BOX_PRICE_FALLBACK" in warning_codes, f"Failed for case {label}"
        assert "MISSING_ORIGINAL_PRICE" in warning_codes, f"Failed for case {label}"


def test_empty_and_null_seatmap_handling() -> None:
    """Empty or null SeatMapResponse.data returns empty rows/seats with EMPTY_SEATMAP warning."""
    for data in (None, []):
        res = CGVNormalizer().normalize_seatmap(
            SeatMapResponse(data=data),
            cinema_id="006",
            session_id="1",
            show_date="2026-11-23",
        )
        assert res.rows == ()
        assert res.seats == ()
        assert res.diagnostics.warnings[0].code == "EMPTY_SEATMAP"


def test_catalog_and_schedule_normalization_with_nullables() -> None:
    """Normalizes cinemas, movies (nullable fields), movie schedules, and cinema schedules."""
    normalizer = CGVNormalizer()

    cinemas_raw = CinemaListResponse(
        data=[
            {
                "name": "Ho Chi Minh",
                "cinemas": [
                    {
                        "id": "006",
                        "code": "CGV006",
                        "name": "CGV CT Plaza",
                        "latitude": "10.8",
                        "longitude": "106.6",
                        "address": "Tan Binh",
                        "is_gerp": False,
                        "specials": [
                            {
                                "title": None,
                                "id": 1,
                                "code": "IMAX",
                                "small_image": "s.png",
                                "main_image": "m.png",
                            }
                        ],
                    }
                ],
            }
        ]
    )
    cinemas = normalizer.normalize_cinemas(cinemas_raw)
    assert len(cinemas) == 1
    assert cinemas[0].cinema_id == "006"
    assert cinemas[0].city == "Ho Chi Minh"
    assert cinemas[0].specials[0].title is None

    movies_raw = MovieListResponse(
        data=[
            {
                "id": "100",
                "sku": "26028100",
                "category_id": 1,
                "category": "Action",
                "name": "Sample Movie",
                "thumbnail": "poster.jpg",
                "movie_trailer": None,
                "movie_event": "",
                "rating_code": "T13",
                "rating_icon": "t13.png",
                "codes": "2D",
                "is_booking": True,
                "is_sneakshow": False,
                "is_new": True,
                "position": 1,
                "movie_endtime": 120,
                "release_date": None,
                "is_gerp": False,
                "showing_date": "2026-11-23",
            }
        ]
    )
    movies = normalizer.normalize_movies(movies_raw)
    assert len(movies) == 1
    assert movies[0].movie_id == "100"
    assert movies[0].release_date is None
    assert movies[0].trailer is None

    session_dict = {
        "id": 15383134,
        "cinema_id": "006",
        "time": "22:00",
        "cinox_endtime": "00:05",
        "room": "Cinema 1",
        "theater": "CGV CT Plaza",
        "is_booking": True,
        "code": "S1",
        "remaining_seats": 105,
        "sub_type": "2D",
        "showing_date_time": "2026-11-23 22:00:00",
        "showing_type": "03",
    }
    lang_dict = {
        "name": "2D Phụ Đề Việt",
        "name_color": "#000000",
        "code": "VI",
        "cinema_type": "2D",
        "service_link": "",
        "sessions": [session_dict],
    }

    m_sched_raw = MovieScheduleResponse(
        data=[
            {
                "date": "2026-11-23",
                "locations": [
                    {
                        "city_id": "1",
                        "name": "Ho Chi Minh",
                        "cinemas": [
                            {
                                "id": "006",
                                "name": "CGV CT Plaza",
                                "latitude": "10.8",
                                "longitude": "106.6",
                                "languages": [lang_dict],
                            }
                        ],
                    }
                ],
            }
        ]
    )
    m_sched = normalizer.normalize_movie_schedules(
        m_sched_raw, movie_sku="26028100", movie_id="100"
    )
    assert len(m_sched) == 1
    assert m_sched[0].session_id == "15383134"
    assert m_sched[0].city == "Ho Chi Minh"
    assert m_sched[0].movie_sku == "26028100"

    c_sched_raw = CinemaScheduleResponse(
        data=[
            {
                "date": "2026-11-23",
                "movies": [
                    {
                        "id": "100",
                        "thumbnail": "poster.jpg",
                        "sku": "26028100",
                        "name": "Sample Movie",
                        "movie_endtime": 120,
                        "rating_code": "T13",
                        "rating_icon": "t13.png",
                        "languages": [lang_dict],
                    }
                ],
            }
        ]
    )
    c_sched = normalizer.normalize_cinema_schedules(c_sched_raw, cinema_id="006")
    assert len(c_sched) == 1
    assert c_sched[0].session_id == "15383134"
    assert c_sched[0].movie_title == "Sample Movie"


def test_deterministic_output_and_real_fixture_if_present() -> None:
    """Repeated normalization yields identical output; verifies real seatmap_result.json if present."""
    normalizer = CGVNormalizer()
    fixture = Path(__file__).resolve().parent.parent / "seatmap_result.json"
    if fixture.is_file():
        raw_payload = json.loads(fixture.read_text(encoding="utf-8"))
        raw_model = SeatMapResponse(**raw_payload)
        first = normalizer.normalize_seatmap(
            raw_model, cinema_id="006", session_id="15383134", show_date="2026-11-22"
        )
        second = normalizer.normalize_seatmap(
            raw_model, cinema_id="006", session_id="15383134", show_date="2026-11-22"
        )
        assert first.model_dump() == second.model_dump()
        assert len(first.rows) == 12
        assert first.diagnostics.total_source_positions == 204
        assert first.diagnostics.real_seat_count == 134
        assert first.diagnostics.placeholder_count == 70
        assert first.diagnostics.available_seat_count == 105
        assert first.diagnostics.sold_seat_count == 29
        assert first.diagnostics.invalid_seat_count == 0
    else:
        raw_model = SeatMapResponse(
            data=[{"label": "A", "seats": [make_seat(id="1", areacode="00100101")]}]
        )
        assert (
            normalizer.normalize_seatmap(
                raw_model, cinema_id="006", session_id="1", show_date="2026-11-23"
            ).model_dump()
            == normalizer.normalize_seatmap(
                raw_model, cinema_id="006", session_id="1", show_date="2026-11-23"
            ).model_dump()
        )
