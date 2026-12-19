"""Unit tests for SnapshotService orchestration, immutability, error handling, and safety."""

from datetime import datetime, timedelta, timezone
import logging
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from pydantic import ValidationError
import pytest
from sqlalchemy.exc import OperationalError

from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVRequestTimeoutError,
)
from app.integrations.cgv.models import SeatMapResponse
from app.integrations.cgv.normalized_models import (
    NormalizedSeatMap,
    NormalizedSeatStatus,
    NormalizedSeatType,
)
from app.integrations.cgv.normalizer import CGVNormalizer
from app.services.pricing.models import PricingConfig, PricingModel
from app.services.pricing.service import PricingService
from app.services.snapshots import (
    CGVSourceSnapshot,
    PricingConfigNotFoundError,
    PricingSnapshot,
    SnapshotBundle,
    SnapshotNormalizationError,
    SnapshotNotFoundError,
    SnapshotPersistenceError,
    SnapshotPricingError,
    SnapshotService,
    SnapshotSourceType,
)

T0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 11, 23, 10, 1, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 11, 23, 10, 5, 0, tzinfo=timezone.utc)


def make_raw_seatmap_response() -> SeatMapResponse:
    """Create a realistic raw CGV SeatMapResponse with Standard, VIP, Sweet Box, and unpriced seats."""
    return SeatMapResponse(
        data=[
            {
                "label": "A",
                "seats": [
                    {
                        "id": "1",
                        "areacode": "00100101",
                        "areanumber": "00100101",
                        "seat_type_name": "Standard",
                        "seat_type_color": "#ab9c90",
                        "status": "Empty",
                        "price": 79000,
                        "real_price": 79000,
                        "price_u22": 70000,
                        "name": "Standard",
                        "combo": 1,
                        "couple_code": None,
                    },
                    {
                        "id": "2",
                        "areacode": "00100201",
                        "areanumber": "00100201",
                        "seat_type_name": "VIP",
                        "seat_type_color": "#f0a000",
                        "status": "Sold",
                        "price": 95000,
                        "real_price": 95000,
                        "price_u22": 70000,
                        "name": "Standard",
                        "combo": 1,
                        "couple_code": None,
                    },
                    {
                        "id": "3",
                        "areacode": "00100301",
                        "areanumber": "00100301",
                        "seat_type_name": "Standard",
                        "seat_type_color": "#ab9c90",
                        "status": "MysteryStatus",
                        "price": None,
                        "real_price": None,
                        "price_u22": None,
                        "name": "Standard",
                        "combo": 1,
                        "couple_code": None,
                    },
                ],
            },
            {
                "label": "L",
                "seats": [
                    {
                        "id": "8",
                        "areacode": "01200401",
                        "areanumber": "01200401",
                        "seat_type_name": "Sweet Box",
                        "seat_type_color": "#da1b68",
                        "status": "Empty",
                        "price": 302000,
                        "real_price": 151000,
                        "price_u22": 192000,
                        "name": "Standard",
                        "combo": 2,
                        "couple_code": "82",
                    },
                    {
                        "id": "7",
                        "areacode": "01200501",
                        "areanumber": "01200501",
                        "seat_type_name": "Sweet Box",
                        "seat_type_color": "#da1b68",
                        "status": "Empty",
                        "price": 302000,
                        "real_price": 151000,
                        "price_u22": 192000,
                        "name": "Standard",
                        "combo": 2,
                        "couple_code": "82",
                    },
                ],
            },
        ]
    )


def make_mock_session() -> MagicMock:
    """Create a mock AsyncSession supporting async context managers for begin/begin_nested."""
    session = MagicMock()
    session.in_transaction.return_value = False

    tx_cm = MagicMock()
    tx_cm.__aenter__ = AsyncMock(return_value=tx_cm)
    tx_cm.__aexit__ = AsyncMock(return_value=False)
    session.begin.return_value = tx_cm
    session.begin_nested.return_value = tx_cm
    return session


def make_pricing_config(
    version: int = 1,
    standard: int = 10000,
    vip: int = 15000,
    sweet_box: int = 20000,
) -> PricingConfig:
    return PricingConfig(
        pricing_version=version,
        standard_delta_vnd=standard,
        vip_delta_vnd=vip,
        sweet_box_delta_vnd=sweet_box,
        effective_at=T0,
    )


def test_snapshot_bundle_rejects_mismatched_source_and_pricing_snapshots() -> None:
    """SnapshotBundle refuses to pair a PricingSnapshot with a different CGVSourceSnapshot."""
    normalizer = CGVNormalizer()
    seatmap = normalizer.normalize_seatmap(
        make_raw_seatmap_response(),
        cinema_id="006",
        session_id="15383134",
        show_date="2026-11-23",
    )
    pricing_res = PricingService().calculate_seatmap(
        seatmap, make_pricing_config(1), pricing_calculated_at=T1
    )

    src_id = uuid4()
    other_src_id = uuid4()

    source_snap = CGVSourceSnapshot(
        snapshot_id=src_id,
        cinema_id="006",
        session_id="15383134",
        show_date="2026-11-23",
        retrieved_at=T0,
        created_at=T0,
        seatmap=seatmap,
        diagnostics=seatmap.diagnostics,
    )
    pricing_snap = PricingSnapshot(
        pricing_snapshot_id=uuid4(),
        source_snapshot_id=other_src_id,
        pricing_version=1,
        pricing_model=pricing_res.pricing_model,
        currency="VND",
        source_type=SnapshotSourceType.CGV_FETCH,
        applied_deltas=pricing_res.applied_deltas,
        pricing_calculated_at=T1,
        created_at=T1,
        pricing_result=pricing_res,
        diagnostics=pricing_res.diagnostics,
    )

    with pytest.raises(ValidationError, match="does not match"):
        SnapshotBundle(source_snapshot=source_snap, pricing_snapshot=pricing_snap)


def test_cgv_source_snapshot_deep_immutability_and_defensive_copying() -> None:
    """Proves outer model, nested collections, and nested models are deeply immutable, and defensive copying holds."""
    normalizer = CGVNormalizer()
    raw = make_raw_seatmap_response()
    seatmap = normalizer.normalize_seatmap(
        raw, cinema_id="006", session_id="15383134", show_date="2026-11-23"
    )
    src_id = uuid4()
    snapshot = CGVSourceSnapshot(
        snapshot_id=src_id,
        cinema_id="006",
        session_id="15383134",
        show_date="2026-11-23",
        retrieved_at=T0,
        created_at=T0,
        seatmap=seatmap,
        diagnostics=seatmap.diagnostics,
    )

    # A. Outer model immutability
    with pytest.raises(ValidationError):
        snapshot.cinema_id = "007"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        snapshot.retrieved_at = T1  # type: ignore[misc]
    with pytest.raises(ValidationError):
        snapshot.seatmap = seatmap  # type: ignore[misc]
    with pytest.raises(ValidationError):
        snapshot.diagnostics = seatmap.diagnostics  # type: ignore[misc]

    # B. Collection immutability (rows, seats, positions, warnings)
    assert isinstance(snapshot.seatmap.rows, tuple)
    assert isinstance(snapshot.seatmap.seats, tuple)
    assert isinstance(snapshot.seatmap.rows[0].positions, tuple)
    assert isinstance(snapshot.seatmap.diagnostics.warnings, tuple)

    with pytest.raises(AttributeError):
        snapshot.seatmap.rows.clear()  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        snapshot.seatmap.rows.append(snapshot.seatmap.rows[0])  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        snapshot.seatmap.rows[0] = snapshot.seatmap.rows[0]  # type: ignore[index]

    with pytest.raises(AttributeError):
        snapshot.seatmap.seats.clear()  # type: ignore[attr-defined]
    with pytest.raises(AttributeError):
        snapshot.seatmap.seats.append(snapshot.seatmap.seats[0])  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        snapshot.seatmap.seats[0] = snapshot.seatmap.seats[0]  # type: ignore[index]

    with pytest.raises(AttributeError):
        snapshot.seatmap.rows[0].positions.clear()  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        snapshot.seatmap.rows[0].positions[0] = snapshot.seatmap.rows[0].positions[0]  # type: ignore[index]

    with pytest.raises(AttributeError):
        snapshot.seatmap.diagnostics.warnings.clear()  # type: ignore[attr-defined]
    with pytest.raises(TypeError):
        snapshot.seatmap.diagnostics.warnings[0] = snapshot.seatmap.diagnostics.warnings[0]  # type: ignore[index]

    # C. Nested model immutability
    seat = snapshot.seatmap.seats[0]
    with pytest.raises(ValidationError):
        seat.status = NormalizedSeatStatus.SOLD  # type: ignore[misc]
    with pytest.raises(ValidationError):
        seat.original_price = 999999  # type: ignore[misc]
    with pytest.raises(ValidationError):
        seat.seat_id = "HACKED"  # type: ignore[misc]
    with pytest.raises(ValidationError):
        seat.seat_type = NormalizedSeatType.VIP  # type: ignore[misc]

    row_pos = snapshot.seatmap.rows[0].positions[0]
    with pytest.raises(ValidationError):
        row_pos.status = NormalizedSeatStatus.SOLD  # type: ignore[misc]

    row = snapshot.seatmap.rows[0]
    with pytest.raises(ValidationError):
        row.row_label = "Z"  # type: ignore[misc]

    with pytest.raises(ValidationError):
        snapshot.seatmap.diagnostics.real_seat_count = 999  # type: ignore[misc]

    # D. Defensive copying
    input_seats = list(seatmap.seats)
    input_rows = list(seatmap.rows)
    custom_sm = NormalizedSeatMap(
        cinema_id="006",
        session_id="1",
        show_date="2026-11-23",
        rows=input_rows,
        seats=input_seats,
    )
    custom_snap = CGVSourceSnapshot(
        snapshot_id=uuid4(),
        cinema_id="006",
        session_id="1",
        show_date="2026-11-23",
        retrieved_at=T0,
        created_at=T0,
        seatmap=custom_sm,
        diagnostics=custom_sm.diagnostics,
    )
    orig_seat_count = len(custom_snap.seatmap.seats)
    orig_row_count = len(custom_snap.seatmap.rows)

    # Mutate the input lists outside the snapshot
    input_seats.clear()
    input_rows.clear()
    assert len(input_seats) == 0
    assert len(input_rows) == 0

    # The snapshot remains completely unaffected
    assert len(custom_snap.seatmap.seats) == orig_seat_count
    assert len(custom_snap.seatmap.rows) == orig_row_count


@pytest.mark.asyncio
async def test_fetch_and_create_snapshot_orchestration_and_single_config_read() -> None:
    """Fetches once, reads active pricing config once, calculates Sweet Box & unpriced seats accurately."""
    session_mgr = MagicMock()
    session_mgr.get_seatmap_with_session = AsyncMock(
        return_value=make_raw_seatmap_response()
    )

    config_v1 = make_pricing_config(version=1, standard=10000, vip=15000, sweet_box=20000)
    pricing_config_repo = MagicMock()
    pricing_config_repo.get_active_config = AsyncMock(return_value=config_v1)

    src_id = uuid4()
    price_id = uuid4()
    snapshot_repo = MagicMock()

    async def fake_create_source(session, **kwargs):
        return CGVSourceSnapshot(
            snapshot_id=src_id,
            cinema_id=kwargs["cinema_id"],
            session_id=kwargs["session_id"],
            show_date=kwargs["show_date"],
            retrieved_at=kwargs["retrieved_at"],
            created_at=kwargs["retrieved_at"],
            seatmap=kwargs["seatmap"],
            diagnostics=kwargs["seatmap"].diagnostics,
        )

    async def fake_create_pricing(session, **kwargs):
        pr = kwargs["pricing_result"]
        return PricingSnapshot(
            pricing_snapshot_id=price_id,
            source_snapshot_id=kwargs["source_snapshot_id"],
            pricing_version=pr.pricing_version,
            pricing_model=pr.pricing_model,
            currency=pr.currency,
            source_type=kwargs["source_type"],
            applied_deltas=pr.applied_deltas,
            pricing_calculated_at=pr.pricing_calculated_at,
            created_at=pr.pricing_calculated_at,
            pricing_result=pr,
            diagnostics=pr.diagnostics,
        )

    snapshot_repo.create_source_snapshot = AsyncMock(side_effect=fake_create_source)
    snapshot_repo.create_pricing_snapshot = AsyncMock(side_effect=fake_create_pricing)

    service = SnapshotService(
        session_manager=session_mgr,
        normalizer=CGVNormalizer(),
        pricing_service=PricingService(),
        pricing_config_repo=pricing_config_repo,
        snapshot_repo=snapshot_repo,
    )

    mock_session = make_mock_session()
    bundle = await service.fetch_and_create_snapshot(
        mock_session,
        cinema_id="006",
        session_id="15383134",
        show_date="2026-11-23",
        retrieved_at=T0,
        pricing_calculated_at=T1,
    )

    # Upstream fetched once, pricing config read once
    session_mgr.get_seatmap_with_session.assert_awaited_once_with(
        cinema_id="006", date="2026-11-23", session_id="15383134"
    )
    pricing_config_repo.get_active_config.assert_awaited_once_with(mock_session)

    # Timestamps and source type
    assert bundle.source_snapshot_id == src_id
    assert bundle.pricing_snapshot_id == price_id
    assert bundle.retrieved_at == T0
    assert bundle.pricing_calculated_at == T1
    assert bundle.pricing_version == 1
    assert bundle.source_type == SnapshotSourceType.CGV_FETCH

    # Verify pricing correctness: Standard, VIP, Unknown/Unpriced, Sweet Box pair
    seats_by_id = {s.seat_id: s for s in bundle.pricing_snapshot.pricing_result.seats}
    assert seats_by_id["00100101"].selling_price == 89000  # 79k + 10k
    assert seats_by_id["00100201"].selling_price == 110000  # 95k + 15k
    assert seats_by_id["00100201"].is_selectable is False  # SOLD

    # Unknown status & missing original price remain unknown and unpriced
    unknown_seat = seats_by_id["00100301"]
    assert unknown_seat.seat_status == NormalizedSeatStatus.UNKNOWN
    assert unknown_seat.original_price is None
    assert unknown_seat.selling_price is None
    assert unknown_seat.is_priced is False
    assert unknown_seat.is_selectable is False

    # Sweet Box pair: per-seat 151k + 20k = 171k; pair total 342k
    assert seats_by_id["01200401"].selling_price == 171000
    assert seats_by_id["01200501"].selling_price == 171000
    pair = bundle.pricing_snapshot.pricing_result.sweet_box_pairs[0]
    assert pair.original_pair_price == 302000
    assert pair.pair_delta == 40000
    assert pair.selling_pair_price == 342000

    # Deep immutability on returned bundle
    with pytest.raises(ValidationError):
        bundle.source_snapshot = bundle.source_snapshot  # type: ignore[misc]
    with pytest.raises(TypeError):
        bundle.pricing_snapshot.applied_deltas["STANDARD"] = 99999


@pytest.mark.asyncio
async def test_refresh_pricing_never_calls_cgv_and_preserves_retrieved_at() -> None:
    """refresh_pricing reuses existing source snapshot, preserves retrieved_at, and never calls CGV."""
    session_mgr = MagicMock()
    session_mgr.get_seatmap_with_session = AsyncMock(
        side_effect=AssertionError("CGV API must NEVER be called during pricing refresh")
    )

    normalizer = CGVNormalizer()
    seatmap = normalizer.normalize_seatmap(
        make_raw_seatmap_response(),
        cinema_id="006",
        session_id="15383134",
        show_date="2026-11-23",
    )
    src_id = uuid4()
    existing_source = CGVSourceSnapshot(
        snapshot_id=src_id,
        cinema_id="006",
        session_id="15383134",
        show_date="2026-11-23",
        retrieved_at=T0,
        created_at=T0,
        seatmap=seatmap,
        diagnostics=seatmap.diagnostics,
    )

    config_v2 = make_pricing_config(version=2, standard=20000, vip=25000, sweet_box=30000)
    pricing_config_repo = MagicMock()
    pricing_config_repo.get_active_config = AsyncMock(return_value=config_v2)

    new_price_id = uuid4()
    snapshot_repo = MagicMock()
    snapshot_repo.get_source_snapshot = AsyncMock(return_value=existing_source)

    async def fake_create_pricing(session, **kwargs):
        pr = kwargs["pricing_result"]
        return PricingSnapshot(
            pricing_snapshot_id=new_price_id,
            source_snapshot_id=kwargs["source_snapshot_id"],
            pricing_version=pr.pricing_version,
            pricing_model=pr.pricing_model,
            currency=pr.currency,
            source_type=kwargs["source_type"],
            applied_deltas=pr.applied_deltas,
            pricing_calculated_at=pr.pricing_calculated_at,
            created_at=pr.pricing_calculated_at,
            pricing_result=pr,
            diagnostics=pr.diagnostics,
        )

    snapshot_repo.create_pricing_snapshot = AsyncMock(side_effect=fake_create_pricing)

    service = SnapshotService(
        session_manager=session_mgr,
        normalizer=normalizer,
        pricing_service=PricingService(),
        pricing_config_repo=pricing_config_repo,
        snapshot_repo=snapshot_repo,
    )

    bundle = await service.refresh_pricing(
        make_mock_session(),
        source_snapshot_id=src_id,
        pricing_calculated_at=T2,
    )

    session_mgr.get_seatmap_with_session.assert_not_called()
    pricing_config_repo.get_active_config.assert_awaited_once()
    assert bundle.source_snapshot_id == src_id
    assert bundle.retrieved_at == T0  # Preserved!
    assert bundle.pricing_calculated_at == T2  # Updated!
    assert bundle.pricing_version == 2
    assert bundle.source_type == SnapshotSourceType.PRICING_REFRESH
    seats_by_id = {s.seat_id: s for s in bundle.pricing_snapshot.pricing_result.seats}
    assert seats_by_id["00100101"].selling_price == 99000  # 79k + 20k
    assert seats_by_id["01200401"].selling_price == 181000  # 151k + 30k


@pytest.mark.asyncio
async def test_failure_modes_and_error_classification(caplog: pytest.LogCaptureFixture) -> None:
    """Distinguishes CGV auth/network errors, normalization errors, missing config, pricing errors, and DB errors."""
    caplog.set_level(logging.INFO, logger="app.services.snapshots")

    # 1. CGV authentication error propagates directly and never writes to DB
    session_mgr = MagicMock()
    session_mgr.get_seatmap_with_session = AsyncMock(
        side_effect=CGVAuthenticationError("CGV session rejected")
    )
    snapshot_repo = MagicMock()
    snapshot_repo.create_source_snapshot = AsyncMock()
    pricing_config_repo = MagicMock()
    pricing_config_repo.get_active_config = AsyncMock(return_value=make_pricing_config(1))

    svc = SnapshotService(
        session_manager=session_mgr,
        normalizer=CGVNormalizer(),
        pricing_service=PricingService(),
        pricing_config_repo=pricing_config_repo,
        snapshot_repo=snapshot_repo,
    )
    with pytest.raises(CGVAuthenticationError):
        await svc.fetch_and_create_snapshot(
            make_mock_session(), cinema_id="006", session_id="1", show_date="2026-11-23"
        )
    snapshot_repo.create_source_snapshot.assert_not_awaited()

    # 2. CGV timeout error propagates directly
    session_mgr.get_seatmap_with_session = AsyncMock(
        side_effect=CGVRequestTimeoutError("Timed out")
    )
    with pytest.raises(CGVRequestTimeoutError):
        await svc.fetch_and_create_snapshot(
            make_mock_session(), cinema_id="006", session_id="1", show_date="2026-11-23"
        )

    # 3. Normalization failure wraps cleanly into SnapshotNormalizationError
    session_mgr.get_seatmap_with_session = AsyncMock(return_value=make_raw_seatmap_response())
    bad_normalizer = MagicMock()
    bad_normalizer.normalize_seatmap.side_effect = ValueError("Malformed row payload")
    svc_norm = SnapshotService(
        session_manager=session_mgr,
        normalizer=bad_normalizer,
        pricing_service=PricingService(),
        pricing_config_repo=pricing_config_repo,
        snapshot_repo=snapshot_repo,
    )
    with pytest.raises(SnapshotNormalizationError):
        await svc_norm.fetch_and_create_snapshot(
            make_mock_session(), cinema_id="006", session_id="1", show_date="2026-11-23"
        )
    snapshot_repo.create_source_snapshot.assert_not_awaited()

    # 4. Missing active pricing config falls back to baseline CGV snapshot (Sprint 2.6 decoupling)
    empty_cfg_repo = MagicMock()
    empty_cfg_repo.get_active_config = AsyncMock(return_value=None)
    mock_src_id = uuid4()
    mock_price_id = uuid4()

    async def fake_create_source_baseline(session, **kwargs):
        return CGVSourceSnapshot(
            snapshot_id=mock_src_id,
            cinema_id=kwargs["cinema_id"],
            session_id=kwargs["session_id"],
            show_date=kwargs["show_date"],
            retrieved_at=kwargs["retrieved_at"],
            created_at=kwargs["retrieved_at"],
            seatmap=kwargs["seatmap"],
            diagnostics=kwargs["seatmap"].diagnostics,
        )

    async def fake_create_pricing_baseline(session, **kwargs):
        pr = kwargs["pricing_result"]
        return PricingSnapshot(
            pricing_snapshot_id=mock_price_id,
            source_snapshot_id=kwargs["source_snapshot_id"],
            pricing_version=pr.pricing_version,
            pricing_model=pr.pricing_model,
            currency=pr.currency,
            source_type=kwargs["source_type"],
            applied_deltas=pr.applied_deltas,
            pricing_calculated_at=pr.pricing_calculated_at,
            created_at=pr.pricing_calculated_at,
            pricing_result=pr,
            diagnostics=pr.diagnostics,
        )

    snapshot_repo.create_source_snapshot = AsyncMock(side_effect=fake_create_source_baseline)
    snapshot_repo.create_pricing_snapshot = AsyncMock(side_effect=fake_create_pricing_baseline)
    svc_no_cfg = SnapshotService(
        session_manager=session_mgr,
        normalizer=CGVNormalizer(),
        pricing_service=PricingService(),
        pricing_config_repo=empty_cfg_repo,
        snapshot_repo=snapshot_repo,
    )
    bundle = await svc_no_cfg.fetch_and_create_snapshot(
        make_mock_session(), cinema_id="006", session_id="1", show_date="2026-11-23"
    )
    snapshot_repo.create_source_snapshot.assert_awaited_once()
    assert snapshot_repo.create_pricing_snapshot.call_args[1]["pricing_result"].pricing_model == PricingModel.CGV_BASELINE
    assert bundle.pricing_snapshot.pricing_version is None
    assert bundle.pricing_snapshot.pricing_model == PricingModel.CGV_BASELINE

    # 5. Pricing calculation failure raises SnapshotPricingError
    bad_pricing_svc = MagicMock()
    bad_pricing_svc.calculate_seatmap.side_effect = RuntimeError("Unexpected math error")
    snapshot_repo_5 = MagicMock()
    snapshot_repo_5.create_source_snapshot = AsyncMock()
    svc_bad_price = SnapshotService(
        session_manager=session_mgr,
        normalizer=CGVNormalizer(),
        pricing_service=bad_pricing_svc,
        pricing_config_repo=pricing_config_repo,
        snapshot_repo=snapshot_repo_5,
    )
    with pytest.raises(SnapshotPricingError):
        await svc_bad_price.fetch_and_create_snapshot(
            make_mock_session(), cinema_id="006", session_id="1", show_date="2026-11-23"
        )
    snapshot_repo_5.create_source_snapshot.assert_not_awaited()

    # 6. Database persistence failure raises SnapshotPersistenceError without retrying CGV fetch
    failing_repo = MagicMock()
    failing_repo.create_source_snapshot = AsyncMock(
        side_effect=OperationalError("INSERT", {}, Exception("DB lost"))
    )
    session_mgr.get_seatmap_with_session.reset_mock()
    svc_db_err = SnapshotService(
        session_manager=session_mgr,
        normalizer=CGVNormalizer(),
        pricing_service=PricingService(),
        pricing_config_repo=pricing_config_repo,
        snapshot_repo=failing_repo,
    )
    with pytest.raises(SnapshotPersistenceError):
        await svc_db_err.fetch_and_create_snapshot(
            make_mock_session(), cinema_id="006", session_id="1", show_date="2026-11-23"
        )
    # Critical: DB failure did NOT trigger a duplicate CGV fetch
    session_mgr.get_seatmap_with_session.assert_awaited_once()

    # 7. Snapshot not found on refresh_pricing and get_snapshot
    not_found_repo = MagicMock()
    not_found_repo.get_source_snapshot = AsyncMock(return_value=None)
    not_found_repo.get_pricing_snapshot = AsyncMock(return_value=None)
    svc_nf = SnapshotService(
        session_manager=session_mgr,
        normalizer=CGVNormalizer(),
        pricing_service=PricingService(),
        pricing_config_repo=pricing_config_repo,
        snapshot_repo=not_found_repo,
    )
    missing_id = uuid4()
    with pytest.raises(SnapshotNotFoundError):
        await svc_nf.refresh_pricing(make_mock_session(), source_snapshot_id=missing_id)
    with pytest.raises(SnapshotNotFoundError):
        await svc_nf.get_snapshot(make_mock_session(), source_snapshot_id=missing_id)
    with pytest.raises(SnapshotNotFoundError):
        await svc_nf.get_pricing_snapshot(make_mock_session(), pricing_snapshot_id=missing_id)
    with pytest.raises(SnapshotNotFoundError):
        await svc_nf.list_pricing_snapshots(make_mock_session(), source_snapshot_id=missing_id)
