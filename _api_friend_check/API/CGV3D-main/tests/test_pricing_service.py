"""Comprehensive unit and PostgreSQL persistence tests for PricingService (Sprint 1A.5)."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path

from alembic import command
from alembic.config import Config
from pydantic import ValidationError
import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import get_settings
from app.db.models.pricing import PricingConfigRecord
from app.db.session import DatabaseManager
from app.integrations.cgv.normalized_models import (
    NormalizedSeatMap,
    NormalizedSeatPosition,
    NormalizedSeatRow,
    NormalizedSeatStatus,
    NormalizedSeatType,
    SeatIdentitySource,
)
from app.services.pricing import (
    PricingConfig,
    PricingConfigRepository,
    PricingModel,
    PricingService,
    PricingWarning,
)

FIXED_TS = datetime(2026, 11, 23, 6, 0, 0, tzinfo=timezone.utc)


def make_config(
    *,
    version: int = 1,
    standard: int = 10000,
    vip: int = 15000,
    sweet_box: int = 20000,
    **overrides,
) -> PricingConfig:
    """Build a synthetic test PricingConfig."""
    data = {
        "pricing_version": version,
        "standard_delta_vnd": standard,
        "vip_delta_vnd": vip,
        "sweet_box_delta_vnd": sweet_box,
        "effective_at": FIXED_TS,
    }
    data.update(overrides)
    return PricingConfig(**data)


def make_norm_seat(
    *,
    seat_id: str | None = "00100101",
    row: str = "A",
    column: int = 0,
    source_order: int = 0,
    seat_type: NormalizedSeatType | None = NormalizedSeatType.STANDARD,
    status: NormalizedSeatStatus | None = NormalizedSeatStatus.AVAILABLE,
    original_price: int | None = 79000,
    real_price: int | None = 79000,
    source_price: int | None = None,
    source_real_price: int | None = None,
    couple_code: str | None = None,
    combo: int | None = 1,
    is_valid: bool = True,
    identity_source: SeatIdentitySource | None = SeatIdentitySource.AREACODE,
) -> NormalizedSeatPosition:
    """Build a synthetic NormalizedSeatPosition for pricing tests."""
    effective_source_price = source_price if source_price is not None else (
        302000 if seat_type == NormalizedSeatType.SWEET_BOX and original_price == 151000 else original_price
    )
    effective_source_real_price = source_real_price if source_real_price is not None else real_price
    return NormalizedSeatPosition(
        is_placeholder=False,
        row=row,
        column=column,
        source_order=source_order,
        seat_id=seat_id,
        identity_source=identity_source,
        is_valid=is_valid,
        source_seat_id="1",
        area_code=seat_id,
        area_number=seat_id,
        seat_type=seat_type,
        source_seat_type=seat_type.value if seat_type else None,
        status=status,
        source_status="Empty" if status == NormalizedSeatStatus.AVAILABLE else "Sold",
        original_price=original_price,
        real_price=real_price,
        source_price=effective_source_price,
        source_real_price=effective_source_real_price,
        couple_code=couple_code,
        combo=combo,
    )


def make_seatmap(seats: list[NormalizedSeatPosition]) -> NormalizedSeatMap:
    """Wrap synthetic normalized seats in a NormalizedSeatMap."""
    return NormalizedSeatMap(
        cinema_id="006",
        session_id="15383134",
        show_date="2026-11-23",
        rows=[NormalizedSeatRow(row_label="A", row_index=0, positions=seats)],
        seats=seats,
    )


# ---------------------------------------------------------------------------
# Basic Pricing Tests (1 - 8)
# ---------------------------------------------------------------------------


def test_basic_positive_zero_and_negative_deltas_by_seat_type() -> None:
    """Tests 1-7: Positive, zero, negative deltas across seat types with integer VND precision."""
    service = PricingService()
    seats = [
        make_norm_seat(seat_id="S1", column=0, seat_type=NormalizedSeatType.STANDARD, original_price=79000),
        make_norm_seat(seat_id="V1", column=1, seat_type=NormalizedSeatType.VIP, original_price=95000),
        make_norm_seat(
            seat_id="SB1",
            column=2,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="82",
            combo=2,
        ),
        make_norm_seat(
            seat_id="SB2",
            column=3,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="82",
            combo=2,
        ),
    ]
    seatmap = make_seatmap(seats)

    # Positive deltas (Standard +10k, VIP +15k, Sweet Box +20k)
    pos_cfg = make_config(standard=10000, vip=15000, sweet_box=20000)
    pos_res = service.calculate_seatmap(seatmap, pos_cfg, pricing_calculated_at=FIXED_TS)
    assert [s.selling_price for s in pos_res.seats] == [89000, 110000, 171000, 171000]
    assert all(isinstance(s.selling_price, int) for s in pos_res.seats)

    # Zero deltas
    zero_cfg = make_config(standard=0, vip=0, sweet_box=0)
    zero_res = service.calculate_seatmap(seatmap, zero_cfg, pricing_calculated_at=FIXED_TS)
    assert [s.selling_price for s in zero_res.seats] == [79000, 95000, 151000, 151000]

    # Negative deltas
    neg_cfg = make_config(standard=-9000, vip=-5000, sweet_box=-16000)
    neg_res = service.calculate_seatmap(seatmap, neg_cfg, pricing_calculated_at=FIXED_TS)
    assert [s.selling_price for s in neg_res.seats] == [70000, 90000, 135000, 135000]


def test_deterministic_output_with_fixed_timestamp() -> None:
    """Test 8: Calling calculate_seatmap repeatedly with fixed timestamp produces identical results."""
    service = PricingService()
    seatmap = make_seatmap([make_norm_seat(seat_id="S1", original_price=79000)])
    cfg = make_config(version=3, standard=10000)

    r1 = service.calculate_seatmap(seatmap, cfg, pricing_calculated_at=FIXED_TS)
    r2 = service.calculate_seatmap(seatmap, cfg, pricing_calculated_at=FIXED_TS)
    assert r1.model_dump() == r2.model_dump()
    assert r1.pricing_calculated_at == FIXED_TS
    assert r1.applied_deltas == {"STANDARD": 10000, "VIP": 15000, "SWEET_BOX": 20000}


# ---------------------------------------------------------------------------
# Input Safety Tests (9 - 15)
# ---------------------------------------------------------------------------


def test_missing_original_price_and_real_price_never_substituted() -> None:
    """Tests 9 & 15: Missing original_price leaves selling_price None and never substitutes real_price."""
    service = PricingService()
    seat = make_norm_seat(
        seat_id="S_NO_PRICE",
        seat_type=NormalizedSeatType.STANDARD,
        original_price=None,
        real_price=79000,
    )
    res = service.calculate_seatmap(make_seatmap([seat]), make_config(), pricing_calculated_at=FIXED_TS)

    priced = res.seats[0]
    assert priced.original_price is None
    assert priced.real_price == 79000
    assert priced.selling_price is None
    assert priced.is_priced is False
    assert priced.is_selectable is False
    assert res.diagnostics.missing_original_price_seats == 1
    assert any(w.code == "MISSING_ORIGINAL_PRICE" and w.seat_id == "S_NO_PRICE" for w in res.warnings)


def test_unknown_seat_type_and_negative_selling_price_rejected() -> None:
    """Tests 10 & 11: UNKNOWN seat type and negative resulting selling price produce None selling_price."""
    service = PricingService()
    seats = [
        make_norm_seat(seat_id="U1", column=0, seat_type=NormalizedSeatType.UNKNOWN, original_price=80000),
        make_norm_seat(seat_id="NEG1", column=1, seat_type=NormalizedSeatType.STANDARD, original_price=50000),
    ]
    cfg = make_config(standard=-60000)  # 50000 + (-60000) = -10000 < 0
    res = service.calculate_seatmap(make_seatmap(seats), cfg, pricing_calculated_at=FIXED_TS)

    u_seat, neg_seat = res.seats
    assert u_seat.applicable_delta is None
    assert u_seat.selling_price is None
    assert u_seat.original_price == 80000
    assert u_seat.is_priced is False

    assert neg_seat.applicable_delta == -60000
    assert neg_seat.selling_price is None  # Never clamped to 0
    assert neg_seat.is_priced is False
    assert neg_seat.is_selectable is False

    assert res.diagnostics.unknown_type_seats == 1
    assert res.diagnostics.invalid_negative_price_seats == 1
    codes = {w.code for w in res.warnings}
    assert "UNKNOWN_SEAT_TYPE" in codes
    assert "NEGATIVE_SELLING_PRICE" in codes


def test_seat_statuses_preserved_and_input_never_mutated() -> None:
    """Tests 12, 13 & 14: SOLD and UNKNOWN statuses never become AVAILABLE; input is not mutated."""
    service = PricingService()
    seats = [
        make_norm_seat(seat_id="AV", column=0, status=NormalizedSeatStatus.AVAILABLE, original_price=79000),
        make_norm_seat(seat_id="SD", column=1, status=NormalizedSeatStatus.SOLD, original_price=79000),
        make_norm_seat(seat_id="UN", column=2, status=NormalizedSeatStatus.UNKNOWN, original_price=79000),
    ]
    seatmap = make_seatmap(seats)
    before_snapshot = seatmap.model_dump()

    res = service.calculate_seatmap(seatmap, make_config(), pricing_calculated_at=FIXED_TS)

    assert seatmap.model_dump() == before_snapshot
    av, sd, un = res.seats
    assert av.seat_status == NormalizedSeatStatus.AVAILABLE and av.is_selectable is True
    assert sd.seat_status == NormalizedSeatStatus.SOLD and sd.is_selectable is False and sd.selling_price == 89000
    assert un.seat_status == NormalizedSeatStatus.UNKNOWN and un.is_selectable is False and un.selling_price == 89000


# ---------------------------------------------------------------------------
# Sweet Box Pair Tests (16 - 24)
# ---------------------------------------------------------------------------


def test_sweet_box_valid_pair_sum_and_distinct_seat_records() -> None:
    """Tests 16, 17, 18, 19 & 24: Valid Sweet Box pair sums individual prices while keeping seats distinct."""
    service = PricingService()
    seats = [
        make_norm_seat(
            seat_id="SB_L8",
            column=0,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=150000,
            couple_code="82",
            combo=2,
        ),
        make_norm_seat(
            seat_id="SB_L7",
            column=1,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=160000,
            couple_code="82",
            combo=2,
        ),
    ]
    cfg = make_config(standard=5000, vip=10000, sweet_box=20000)
    res = service.calculate_seatmap(make_seatmap(seats), cfg, pricing_calculated_at=FIXED_TS)

    assert len(res.seats) == 2
    assert res.seats[0].selling_price == 170000
    assert res.seats[1].selling_price == 180000

    assert len(res.sweet_box_pairs) == 1
    pair = res.sweet_box_pairs[0]
    assert pair.couple_code == "82"
    assert pair.seat_ids == ("SB_L8", "SB_L7")
    assert pair.original_pair_price == 310000
    assert pair.pair_delta == 40000
    assert pair.selling_pair_price == 350000
    assert res.diagnostics.valid_sweet_box_pairs == 1
    assert res.diagnostics.incomplete_sweet_box_pairs == 0


def test_sweet_box_invalid_and_unpriced_pairs() -> None:
    """Tests 20, 21, 22 & 23: Missing/unpaired/>2 couple_code or unpriced seat yields incomplete pair."""
    service = PricingService()
    seats = [
        # 20: Missing couple_code
        make_norm_seat(
            seat_id="SB_NO_CODE",
            column=0,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code=None,
            combo=2,
        ),
        # 21: Unpaired single couple_code
        make_norm_seat(
            seat_id="SB_ORPHAN",
            column=1,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="ORPHAN_1",
            combo=2,
        ),
        # 22: Three seats sharing same couple_code
        make_norm_seat(
            seat_id="SB_TRIPLE_1",
            column=2,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="TRIPLE",
            combo=2,
        ),
        make_norm_seat(
            seat_id="SB_TRIPLE_2",
            column=3,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="TRIPLE",
            combo=2,
        ),
        make_norm_seat(
            seat_id="SB_TRIPLE_3",
            column=4,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="TRIPLE",
            combo=2,
        ),
        # 23: Pair where one seat is missing original_price
        make_norm_seat(
            seat_id="SB_HALF_OK",
            column=5,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="HALF_PRICED",
            combo=2,
        ),
        make_norm_seat(
            seat_id="SB_HALF_MISSING",
            column=6,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=None,
            couple_code="HALF_PRICED",
            combo=2,
        ),
    ]
    res = service.calculate_seatmap(make_seatmap(seats), make_config(), pricing_calculated_at=FIXED_TS)

    assert len(res.seats) == 7
    assert res.sweet_box_pairs == ()
    assert res.diagnostics.sweet_box_seats == 7
    assert res.diagnostics.valid_sweet_box_pairs == 0
    assert res.diagnostics.incomplete_sweet_box_pairs == 4

    pair_warning_codes = [w.code for w in res.warnings if "SWEET_BOX" in w.code]
    assert pair_warning_codes.count("INCOMPLETE_SWEET_BOX_PAIR") == 3
    assert pair_warning_codes.count("UNPRICED_SWEET_BOX_PAIR") == 1


# ---------------------------------------------------------------------------
# Configuration Validation & Historical Reproducibility Tests (25 - 31)
# ---------------------------------------------------------------------------


def test_pricing_config_validation_rules() -> None:
    """Tests 25-29: Rejects missing deltas, non-ints, booleans, bad currency, and bad version."""
    # 25. Missing required delta
    with pytest.raises(ValidationError):
        PricingConfig(
            pricing_version=1,
            deltas={NormalizedSeatType.STANDARD: 10000, NormalizedSeatType.VIP: 15000},
        )

    # 26. Invalid delta type (float / string)
    with pytest.raises(ValidationError, match="strict integer"):
        make_config(standard=10000.5)  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="strict integer"):
        make_config(vip="15000")  # type: ignore[arg-type]

    # 27. Boolean delta rejected
    with pytest.raises(ValidationError, match="strict integer"):
        make_config(standard=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError, match="strict integer"):
        make_config(sweet_box=False)  # type: ignore[arg-type]

    # 28. Invalid currency rejected
    with pytest.raises(ValidationError, match="VND"):
        make_config(currency="USD")

    # 29. Invalid pricing version rejected (strings, booleans, floats, non-positive ints)
    for bad_ver in (0, -5, "", "   ", "v1", "1", True, False, 1.5, 3.14, None):
        with pytest.raises(ValidationError):
            make_config(version=bad_ver)  # type: ignore[arg-type]


def test_sweet_box_exact_price_semantics_and_pair_calculation() -> None:
    """Verifies that Sweet Box uses verified per-seat adult price and never double-charges."""
    service = PricingService()
    # Upstream CGV data contract:
    # Seat.price = 302000 (pair price)
    # Seat.real_price = 151000 (per-seat adult price)
    # NormalizedSeatPosition.original_price = 151000 (effective per-seat adult price)
    seats = [
        make_norm_seat(
            seat_id="SB_L8",
            column=0,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            real_price=151000,
            source_price=302000,
            source_real_price=151000,
            couple_code="82",
            combo=2,
        ),
        make_norm_seat(
            seat_id="SB_L7",
            column=1,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            real_price=151000,
            source_price=302000,
            source_real_price=151000,
            couple_code="82",
            combo=2,
        ),
    ]
    cfg = make_config(standard=10000, vip=15000, sweet_box=20000)
    res = service.calculate_seatmap(make_seatmap(seats), cfg, pricing_calculated_at=FIXED_TS)

    assert len(res.seats) == 2
    sb1, sb2 = res.seats

    # Individual seat assertions
    for sb in (sb1, sb2):
        assert sb.original_price == 151000
        assert sb.real_price == 151000
        assert sb.source_price == 302000
        assert sb.source_real_price == 151000
        assert sb.applicable_delta == 20000
        # Correct per-seat selling price: 151000 + 20000 = 171000
        assert sb.selling_price == 171000
        # Must NEVER be 302000 + 20000 = 322000
        assert sb.selling_price != 322000

    # Aggregate pair assertions
    assert len(res.sweet_box_pairs) == 1
    pair = res.sweet_box_pairs[0]
    assert pair.couple_code == "82"
    assert pair.seat_ids == ("SB_L8", "SB_L7")
    # Original pair price is sum of per-seat original prices (151k + 151k = 302k)
    assert pair.original_pair_price == 302000
    # Pair delta is sum of both seat deltas (20k + 20k = 40k)
    assert pair.pair_delta == 40000
    # Pair selling price is sum of both seat selling prices (171k + 171k = 342k)
    assert pair.selling_pair_price == 342000
    # Must NEVER be (302k + 20k) * 2 = 644000 or 302k + 20k = 322000
    assert pair.selling_pair_price != 644000
    assert pair.selling_pair_price != 322000


def test_sweet_box_fallback_failure_leaves_seat_unpriced_in_pricing_service() -> None:
    """Verifies that when Sweet Box fallback fails (e.g. odd price or bad combo), no price is invented."""
    service = PricingService()
    # Malformed fallback scenario: odd pair price (302001) with real_price=None results in original_price=None
    seats = [
        make_norm_seat(
            seat_id="SB_ODD_1",
            column=0,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=None,  # Fallback failed
            real_price=None,
            source_price=302001,
            source_real_price=None,
            couple_code="88",
            combo=2,
        ),
        make_norm_seat(
            seat_id="SB_ODD_2",
            column=1,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=None,  # Fallback failed
            real_price=None,
            source_price=302001,
            source_real_price=None,
            couple_code="88",
            combo=2,
        ),
    ]
    cfg = make_config(standard=10000, vip=15000, sweet_box=20000)
    res = service.calculate_seatmap(make_seatmap(seats), cfg, pricing_calculated_at=FIXED_TS)

    # PricingService must not invent selling price
    for s in res.seats:
        assert s.original_price is None
        assert s.selling_price is None
        assert s.is_priced is False
        assert s.is_selectable is False
        assert s.source_price == 302001

    assert res.sweet_box_pairs == ()
    assert res.diagnostics.missing_original_price_seats == 2
    assert res.diagnostics.valid_sweet_box_pairs == 0
    assert res.diagnostics.incomplete_sweet_box_pairs == 1
    codes = {w.code for w in res.warnings}
    assert "MISSING_ORIGINAL_PRICE" in codes
    assert "UNPRICED_SWEET_BOX_PAIR" in codes


def test_deep_immutability_of_pricing_results_and_configs() -> None:
    """Verifies that all pricing result collections, configs, and pair records are deeply immutable."""
    service = PricingService()
    seats = [
        make_norm_seat(
            seat_id="SB1",
            column=0,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="99",
            combo=2,
        ),
        make_norm_seat(
            seat_id="SB2",
            column=1,
            seat_type=NormalizedSeatType.SWEET_BOX,
            original_price=151000,
            couple_code="99",
            combo=2,
        ),
        make_norm_seat(
            seat_id="UNK",
            column=2,
            seat_type=NormalizedSeatType.UNKNOWN,
            original_price=79000,
        ),
    ]
    cfg = make_config(version=1, standard=10000, vip=15000, sweet_box=20000)
    res = service.calculate_seatmap(make_seatmap(seats), cfg, pricing_calculated_at=FIXED_TS)

    # 1. Config immutability
    with pytest.raises(TypeError):
        cfg.deltas[NormalizedSeatType.STANDARD] = 99999  # type: ignore[index]
    with pytest.raises(ValidationError):
        cfg.standard_delta_vnd = 99999  # type: ignore[misc]

    # 2. Result seats tuple immutability
    assert isinstance(res.seats, tuple)
    with pytest.raises(AttributeError):
        res.seats.append(res.seats[0])  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        res.seats[0] = res.seats[0]  # type: ignore[index]

    # 3. Result warnings tuple immutability
    assert isinstance(res.warnings, tuple)
    with pytest.raises(AttributeError):
        res.warnings.append(PricingWarning(code="X", message="Y"))  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        res.warnings[0] = PricingWarning(code="X", message="Y")  # type: ignore[index]

    # 4. Result sweet_box_pairs tuple immutability
    assert isinstance(res.sweet_box_pairs, tuple)
    with pytest.raises(AttributeError):
        res.sweet_box_pairs.append(res.sweet_box_pairs[0])  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        res.sweet_box_pairs[0] = res.sweet_box_pairs[0]  # type: ignore[index]

    # 5. Result applied_deltas immutability (FrozenDict)
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        res.applied_deltas["STANDARD"] = 99999
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        res.applied_deltas.pop("STANDARD")
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        res.applied_deltas.update({"STANDARD": 99999})
    with pytest.raises(TypeError, match="FrozenDict is immutable"):
        del res.applied_deltas["STANDARD"]

    # 6. Sweet Box pair seat_ids tuple immutability
    pair = res.sweet_box_pairs[0]
    assert isinstance(pair.seat_ids, tuple)
    with pytest.raises(TypeError):
        pair.seat_ids[0] = "MUTATED"  # type: ignore[index]

    # 7. PricedSeat frozen immutability
    seat = res.seats[0]
    with pytest.raises(ValidationError):
        seat.selling_price = 500000  # type: ignore[misc]


def test_configuration_snapshot_consistency_and_historical_immutability() -> None:
    """Tests 30 & 31: One config snapshot used consistently; new config never mutates old result."""
    service = PricingService()
    seatmap = make_seatmap(
        [
            make_norm_seat(seat_id="S1", column=0, seat_type=NormalizedSeatType.STANDARD, original_price=79000),
            make_norm_seat(seat_id="V1", column=1, seat_type=NormalizedSeatType.VIP, original_price=95000),
        ]
    )

    cfg_v1 = make_config(version=1, standard=10000, vip=15000, sweet_box=20000)
    res_v1 = service.calculate_seatmap(seatmap, cfg_v1, pricing_calculated_at=FIXED_TS)
    v1_dump = res_v1.model_dump()

    # Create a new configuration version with different deltas
    cfg_v2 = make_config(version=2, standard=25000, vip=30000, sweet_box=40000)
    res_v2 = service.calculate_seatmap(seatmap, cfg_v2, pricing_calculated_at=FIXED_TS)

    assert all(s.pricing_version == 1 for s in res_v1.seats)
    assert all(s.pricing_version == 2 for s in res_v2.seats)
    assert res_v1.model_dump() == v1_dump
    assert res_v1.seats[0].selling_price == 89000
    assert res_v2.seats[0].selling_price == 104000


# ---------------------------------------------------------------------------
# Diagnostics Tests (32 - 34)
# ---------------------------------------------------------------------------


def test_diagnostics_and_warnings_for_mixed_seatmap() -> None:
    """Tests 32, 33 & 34: Diagnostics accurately count mixed seat states and warnings identify seats."""
    service = PricingService()
    seats = [
        make_norm_seat(seat_id="STD_OK", column=0, seat_type=NormalizedSeatType.STANDARD, status=NormalizedSeatStatus.AVAILABLE, original_price=79000),
        make_norm_seat(seat_id="VIP_SOLD", column=1, seat_type=NormalizedSeatType.VIP, status=NormalizedSeatStatus.SOLD, original_price=95000),
        make_norm_seat(seat_id="UNK_STAT", column=2, seat_type=NormalizedSeatType.STANDARD, status=NormalizedSeatStatus.UNKNOWN, original_price=79000),
        make_norm_seat(seat_id="UNK_TYPE", column=3, seat_type=NormalizedSeatType.UNKNOWN, status=NormalizedSeatStatus.AVAILABLE, original_price=79000),
        make_norm_seat(seat_id="NO_PRICE", column=4, seat_type=NormalizedSeatType.STANDARD, status=NormalizedSeatStatus.AVAILABLE, original_price=None),
        make_norm_seat(seat_id="NEG_PRICE", column=5, seat_type=NormalizedSeatType.STANDARD, status=NormalizedSeatStatus.AVAILABLE, original_price=5000),
        make_norm_seat(seat_id="SB_1", column=6, seat_type=NormalizedSeatType.SWEET_BOX, status=NormalizedSeatStatus.AVAILABLE, original_price=151000, couple_code="10", combo=2),
        make_norm_seat(seat_id="SB_2", column=7, seat_type=NormalizedSeatType.SWEET_BOX, status=NormalizedSeatStatus.AVAILABLE, original_price=151000, couple_code="10", combo=2),
        make_norm_seat(seat_id="SB_ORPH", column=8, seat_type=NormalizedSeatType.SWEET_BOX, status=NormalizedSeatStatus.AVAILABLE, original_price=151000, couple_code="11", combo=2),
    ]
    cfg = make_config(standard=-10000, vip=15000, sweet_box=20000)
    res = service.calculate_seatmap(make_seatmap(seats), cfg, pricing_calculated_at=FIXED_TS)

    d = res.diagnostics
    assert d.total_seats == 9
    assert d.priced_seats == 6  # STD_OK, VIP_SOLD, UNK_STAT, SB_1, SB_2, SB_ORPH
    assert d.unpriced_seats == 3  # UNK_TYPE, NO_PRICE, NEG_PRICE
    assert d.available_seats == 7
    assert d.sold_seats == 1
    assert d.unknown_status_seats == 1
    assert d.unknown_type_seats == 1
    assert d.missing_original_price_seats == 1
    assert d.invalid_negative_price_seats == 1
    assert d.sweet_box_seats == 3
    assert d.valid_sweet_box_pairs == 1
    assert d.incomplete_sweet_box_pairs == 1

    warn_by_code = {w.code: w for w in res.warnings}
    assert warn_by_code["UNKNOWN_SEAT_TYPE"].seat_id == "UNK_TYPE"
    assert warn_by_code["MISSING_ORIGINAL_PRICE"].seat_id == "NO_PRICE"
    assert warn_by_code["NEGATIVE_SELLING_PRICE"].seat_id == "NEG_PRICE"
    assert warn_by_code["INCOMPLETE_SWEET_BOX_PAIR"].couple_code == "11"


# ---------------------------------------------------------------------------
# PostgreSQL Persistence & Alembic Migration Tests (35 - 39)
# ---------------------------------------------------------------------------


@pytest.mark.integration
@pytest.mark.asyncio
async def test_pricing_config_persistence_and_alembic_in_isolated_schema(
    tmp_path: Path,
) -> None:
    """Tests 35-39: Alembic upgrade/downgrade and transactional single-active persistence in isolated schema."""
    settings = get_settings()
    schema_name = "pricing_test_tmp"
    manager = DatabaseManager(settings.DATABASE_URL)

    try:
        async with manager.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await manager.dispose()

    # Configure Alembic to run our actual alembic/versions migrations inside schema_name
    repo_root = Path(__file__).resolve().parent.parent
    versions_src = repo_root / "alembic" / "versions"
    versions_dst = tmp_path / "versions"
    versions_dst.mkdir(parents=True, exist_ok=True)
    for mig in versions_src.glob("*.py"):
        (versions_dst / mig.name).write_text(mig.read_text(encoding="utf-8"), encoding="utf-8")

    (tmp_path / "script.py.mako").write_text(
        (repo_root / "alembic" / "script.py.mako").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    (tmp_path / "env.py").write_text(
        f'''import asyncio
from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_engine_from_config
from app.core.config import get_settings
from app.db.base import Base
import app.db.models

config = context.config

def do_run(connection):
    connection.execute(text('SET search_path TO "{schema_name}"'))
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        version_table_schema="{schema_name}",
    )
    with context.begin_transaction():
        context.run_migrations()

async def run_async():
    section = config.get_section(config.config_ini_section, {{}})
    section["sqlalchemy.url"] = get_settings().DATABASE_URL
    connectable = async_engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run)
        await connection.commit()
    await connectable.dispose()

asyncio.run(run_async())
''',
        encoding="utf-8",
    )

    cfg = Config()
    cfg.set_main_option("script_location", str(tmp_path))

    test_mgr = DatabaseManager(settings.DATABASE_URL)
    repo = PricingConfigRepository()

    try:
        # 39a. Upgrade real migration in isolated schema
        await asyncio.to_thread(command.upgrade, cfg, "head")

        # 35. Create initial global pricing configuration (v1)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            v1 = await repo.set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="Initial v1",
            )
            await session.commit()

        assert v1.pricing_version == 1
        assert v1.is_active is True
        assert v1.standard_delta_vnd == 10000

        # 36. Update active configuration transactionally (v2 and v3)
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            v2 = await repo.set_active_config(
                session,
                standard_delta_vnd=12000,
                vip_delta_vnd=18000,
                sweet_box_delta_vnd=25000,
                description="Updated v2",
            )
            await session.commit()

        assert v2.pricing_version == 2
        assert v2.is_active is True

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            v3 = await repo.set_active_config(
                session,
                standard_delta_vnd=15000,
                vip_delta_vnd=20000,
                sweet_box_delta_vnd=30000,
                description="Updated v3",
            )
            await session.commit()

        assert v3.pricing_version == 3
        assert v3.is_active is True

        # Verify historical v1, v2 are retained and inactive while v3 is sole active version
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            active = await repo.get_active_config(session)
            hist_v1 = await repo.get_config_by_version(session, 1)
            hist_v2 = await repo.get_config_by_version(session, 2)
            hist_v3 = await repo.get_config_by_version(session, 3)
            missing = await repo.get_config_by_version(session, 999)
            active_rows = (
                await session.execute(
                    select(PricingConfigRecord).where(PricingConfigRecord.is_active.is_(True))
                )
            ).scalars().all()

            # Verify invalid versions are rejected
            for bad_v in (0, -1, "v1", True, False):
                with pytest.raises(ValueError):
                    await repo.get_config_by_version(session, bad_v)  # type: ignore[arg-type]

        assert active is not None and active.pricing_version == 3
        assert hist_v1 is not None and hist_v1.pricing_version == 1 and hist_v1.is_active is False
        assert hist_v2 is not None and hist_v2.pricing_version == 2 and hist_v2.is_active is False
        assert hist_v3 is not None and hist_v3.pricing_version == 3 and hist_v3.is_active is True
        assert missing is None
        assert hist_v1.standard_delta_vnd == v1.standard_delta_vnd
        assert hist_v2.standard_delta_vnd == 12000
        assert hist_v3.standard_delta_vnd == 15000
        assert len(active_rows) == 1

        # Transaction rollback safety: rolled back config change does not increment version
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            aborted = await repo.set_active_config(
                session,
                standard_delta_vnd=50000,
                vip_delta_vnd=60000,
                sweet_box_delta_vnd=70000,
                description="Will rollback",
            )
            assert aborted.pricing_version == 4
            await session.rollback()

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            active_after_rollback = await repo.get_active_config(session)
            assert active_after_rollback is not None
            assert active_after_rollback.pricing_version == 3
            assert active_after_rollback.standard_delta_vnd == 15000

        # 37. Database partial unique index rejects duplicate active versions
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            dup_active = PricingConfigRecord(
                pricing_version=99,
                pricing_model="DELTA",
                currency="VND",
                standard_delta_vnd=0,
                vip_delta_vnd=0,
                sweet_box_delta_vnd=0,
                is_active=True,
                effective_at=FIXED_TS,
                created_at=FIXED_TS,
            )
            session.add(dup_active)
            with pytest.raises(IntegrityError):
                await session.flush()
            await session.rollback()

        # 38. Concurrent reads observe one consistent active configuration
        async def read_once() -> PricingConfig | None:
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                return await repo.get_active_config(s)

        concurrent_snapshots = await asyncio.gather(*(read_once() for _ in range(8)))
        assert all(
            snap is not None
            and snap.pricing_version == 3
            and snap.standard_delta_vnd == 15000
            for snap in concurrent_snapshots
        )

        # 39b. Downgrade real migration in isolated schema
        await asyncio.to_thread(command.downgrade, cfg, "base")

        async with test_mgr.engine.connect() as conn:
            res = await conn.execute(
                text(f"SELECT to_regclass('{schema_name}.pricing_configs')")
            )
            assert res.scalar_one() is None

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
