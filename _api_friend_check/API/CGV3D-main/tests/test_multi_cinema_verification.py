"""Tests for the Multi-Cinema Live Verification Runner (Sprint 1A.8).

Validates:
- CLI argument parsing and validation.
- Cinema selection (explicit IDs, unmatched detection, automatic regional round-robin).
- Schedule verification and session extraction.
- Error isolation across cinemas.
- Seat-map diagnostics and Sweet Box integrity checks.
- Snapshot round-trip validation.
- Deep recursive secret redaction.
- Overall status classification.
- Optional live multi-cinema verification (opt-in via ENABLE_LIVE_CGV_TESTS).
"""

from collections.abc import Sequence
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import httpx
import pytest

from app.core.config import Settings
from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVConnectionError,
    CGVUpstreamError,
)
from app.integrations.cgv.models import (
    CinemaDetail,
    CinemaListResponse,
    CinemaSchedule,
    CinemaScheduleResponse,
    CityGroup,
    Language,
    Movie,
    Seat,
    SeatMapResponse,
    SeatRow,
    Session,
)
from app.integrations.cgv.normalized_models import (
    NormalizedCinema,
    NormalizedSeatMap,
    NormalizedSeatPosition,
    NormalizedSeatRow,
    NormalizedSeatStatus,
    NormalizedSeatType,
    NormalizedShowtime,
    SeatIdentitySource,
    SeatMapDiagnostics,
)
from app.integrations.cgv.normalizer import CGVNormalizer
from app.services.pricing.models import (
    PricingConfig,
    PricingModel,
)
from app.services.pricing.service import PricingService
from app.services.snapshots.models import (
    CGVSourceSnapshot,
    PricingSnapshot,
    SnapshotBundle,
    SnapshotSourceType,
)
from scripts.verify_multi_cinema import (
    MultiCinemaVerifier,
    VIETNAM_TIMEZONE_NAME,
    VIETNAM_TZ,
    build_arg_parser,
    deep_redact,
    get_default_target_date,
    get_vietnam_now,
    parse_cinemas_list,
    parse_cli_date,
    print_terminal_summary,
)


def make_dummy_settings() -> Settings:
    return Settings(
        _env_file=None,
        CGV_EMAIL="",
        CGV_PASSWORD="",
        APP_NAME="CGV Multi-Cinema Test",
        APP_ENV="test",
        DEBUG=False,
        DATABASE_URL="postgresql+asyncpg://test:test@localhost:5432/cgv_test",
        CORS_ORIGINS="http://localhost:5173",
        LOG_LEVEL="INFO",
    )


def sample_normalized_cinemas() -> list[NormalizedCinema]:
    return [
        NormalizedCinema(
            cinema_id="006",
            cinema_code="006",
            cinema_name="CGV Ba Trieu",
            address="Ha Noi",
            city="Ha Noi",
            latitude="21.01",
            longitude="105.85",
            is_gerp=True,
        ),
        NormalizedCinema(
            cinema_id="007",
            cinema_code="007",
            cinema_name="CGV Mipec",
            address="Ha Noi",
            city="Ha Noi",
            latitude="21.00",
            longitude="105.82",
            is_gerp=True,
        ),
        NormalizedCinema(
            cinema_id="009",
            cinema_code="009",
            cinema_name="CGV Hung Vuong",
            address="Ho Chi Minh",
            city="Ho Chi Minh",
            latitude="10.75",
            longitude="106.66",
            is_gerp=True,
        ),
        NormalizedCinema(
            cinema_id="010",
            cinema_code="010",
            cinema_name="CGV Crescent Mall",
            address="Ho Chi Minh",
            city="Ho Chi Minh",
            latitude="10.72",
            longitude="106.71",
            is_gerp=True,
        ),
        NormalizedCinema(
            cinema_id="012",
            cinema_code="012",
            cinema_name="CGV Vincom Da Nang",
            address="Da Nang",
            city="Da Nang",
            latitude="16.06",
            longitude="108.22",
            is_gerp=True,
        ),
    ]


def sample_bundle(
    cinema_id: str = "006",
    session_id: str = "15383134",
    show_date: str = "2026-11-23",
) -> SnapshotBundle:
    raw_map = SeatMapResponse(
        data=[
            SeatRow(
                label="A",
                seats=[
                    Seat(id="A1", col="1", row="A", seat_type_name="Standard", status="Empty", price=100000, real_price=100000, combo=1),
                    Seat(id="A2", col="2", row="A", seat_type_name="VIP", status="Empty", price=120000, real_price=120000, combo=1),
                ],
            ),
            SeatRow(
                label="B",
                seats=[
                    Seat(id="B1", col="1", row="B", seat_type_name="Sweet Box", status="Empty", price=300000, real_price=150000, combo=2, couple_code="82"),
                    Seat(id="B2", col="2", row="B", seat_type_name="Sweet Box", status="Empty", price=300000, real_price=150000, combo=2, couple_code="82"),
                    Seat(id=None, col="3", row="B", combo=0),
                ],
            ),
        ]
    )
    normalizer = CGVNormalizer()
    seatmap = normalizer.normalize_seatmap(
        raw_map,
        cinema_id=cinema_id,
        session_id=session_id,
        show_date=show_date,
    )
    pricing_config = PricingConfig(
        pricing_version=1,
        standard_delta_vnd=20000,
        vip_delta_vnd=25000,
        sweet_box_delta_vnd=30000,
        effective_at=datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc),
    )
    now = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
    pricing_res = PricingService().calculate_seatmap(
        seatmap, pricing_config, pricing_calculated_at=now
    )
    src_id = uuid4()
    source_snap = CGVSourceSnapshot(
        snapshot_id=src_id,
        cinema_id=cinema_id,
        session_id=session_id,
        show_date=show_date,
        retrieved_at=now,
        created_at=now,
        seatmap=seatmap,
        diagnostics=seatmap.diagnostics,
    )
    price_snap = PricingSnapshot(
        pricing_snapshot_id=uuid4(),
        source_snapshot_id=src_id,
        pricing_version=1,
        pricing_model=pricing_res.pricing_model,
        currency="VND",
        source_type=SnapshotSourceType.CGV_FETCH,
        applied_deltas=pricing_res.applied_deltas,
        pricing_calculated_at=now,
        created_at=now,
        pricing_result=pricing_res,
        diagnostics=pricing_res.diagnostics,
    )
    return SnapshotBundle(source_snapshot=source_snap, pricing_snapshot=price_snap)


# ==============================================================================
# 1. CLI Argument Parsing and Validation Tests
# ==============================================================================


def test_cli_argument_parsing_defaults() -> None:
    parser = build_arg_parser()
    args = parser.parse_args([])

    assert isinstance(args.date, date)
    assert args.max_cinemas == 5
    assert args.cinemas is None
    assert args.max_seatmap_attempts == 10
    assert args.delay == 1.0
    assert args.dry_run is False
    assert args.output is None
    assert args.api_base_url is None


def test_cli_argument_parsing_explicit() -> None:
    parser = build_arg_parser()
    args = parser.parse_args([
        "--date", "2026-11-23",
        "--max-cinemas", "3",
        "--cinemas", "006,009",
        "--max-seatmap-attempts", "2",
        "--delay", "0.5",
        "--dry-run",
        "--output", "test_report.json",
        "--api-base-url", "http://127.0.0.1:8000",
    ])

    assert args.date == date(2026, 11, 23)
    assert args.max_cinemas == 3
    assert args.cinemas == "006,009"
    assert args.max_seatmap_attempts == 2
    assert args.delay == 0.5
    assert args.dry_run is True
    assert args.output == "test_report.json"
    assert args.api_base_url == "http://127.0.0.1:8000"


def test_cli_argument_validation_invalid_dates() -> None:
    with pytest.raises(Exception):
        parse_cli_date("2026/11/23")
    with pytest.raises(Exception):
        parse_cli_date("20261123")
    with pytest.raises(Exception):
        parse_cli_date("not-a-date")
    with pytest.raises(Exception):
        parse_cli_date("2026-02-31")


def test_parse_cinemas_list() -> None:
    assert parse_cinemas_list(None) is None
    assert parse_cinemas_list("") is None
    assert parse_cinemas_list("  ") is None
    assert parse_cinemas_list("006, 009 , 012") == ["006", "009", "012"]
    assert parse_cinemas_list("006") == ["006"]


# ==============================================================================
# 2. Cinema Selection Logic Tests
# ==============================================================================


def test_cinema_selection_automatic_regional_diversity() -> None:
    settings = make_dummy_settings()
    verifier = MultiCinemaVerifier(settings=settings)
    cinemas = sample_normalized_cinemas()

    # Max 3 cinemas: should pick from Ha Noi (006), Ho Chi Minh (009), Da Nang (012)
    selected, unmatched = verifier.select_cinemas(cinemas, max_cinemas=3)
    assert len(selected) == 3
    assert unmatched == []

    selected_cities = {c.city for c in selected}
    assert "Ha Noi" in selected_cities
    assert "Ho Chi Minh" in selected_cities
    assert "Da Nang" in selected_cities


def test_cinema_selection_explicit_ids() -> None:
    settings = make_dummy_settings()
    verifier = MultiCinemaVerifier(settings=settings)
    cinemas = sample_normalized_cinemas()

    selected, unmatched = verifier.select_cinemas(
        cinemas, max_cinemas=5, requested_ids=["009", "006"]
    )
    assert len(selected) == 2
    assert selected[0].cinema_id == "009"
    assert selected[1].cinema_id == "006"
    assert unmatched == []


def test_cinema_selection_explicit_with_unmatched() -> None:
    settings = make_dummy_settings()
    verifier = MultiCinemaVerifier(settings=settings)
    cinemas = sample_normalized_cinemas()

    selected, unmatched = verifier.select_cinemas(
        cinemas, max_cinemas=5, requested_ids=["006", "999", "UNKNOWN"]
    )
    assert len(selected) == 1
    assert selected[0].cinema_id == "006"
    assert unmatched == ["999", "UNKNOWN"]


# ==============================================================================
# 3. Secret Redaction Test
# ==============================================================================


def test_deep_redact_sensitive_information() -> None:
    payload = {
        "cinema_id": "006",
        "cinema_name": "CGV Ba Trieu",
        "auth": {
            "password": "super_secret_password",
            "u_token": "u_token_xyz_123",
            "access_token": "bearer_abc_456",
            "secret_key": "hmac_key_789",
        },
        "nested_list": [
            {"token": "tok_1", "name": "item1"},
            {"api_key": "key_2", "name": "item2"},
        ],
        "safe_number": 120000,
        "safe_bool": True,
    }

    redacted = deep_redact(payload)

    assert redacted["cinema_id"] == "006"
    assert redacted["cinema_name"] == "CGV Ba Trieu"
    assert redacted["safe_number"] == 120000
    assert redacted["safe_bool"] is True

    # Check sensitive values were redacted
    assert redacted["auth"]["password"] == "[REDACTED]"
    assert redacted["auth"]["u_token"] == "[REDACTED]"
    assert redacted["auth"]["access_token"] == "[REDACTED]"
    assert redacted["auth"]["secret_key"] == "[REDACTED]"
    assert redacted["nested_list"][0]["token"] == "[REDACTED]"
    assert redacted["nested_list"][1]["api_key"] == "[REDACTED]"
    assert redacted["nested_list"][0]["name"] == "item1"


# ==============================================================================
# 4. Seat-Map Diagnostics and Snapshot Verification Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_seatmap_diagnostics_calculation() -> None:
    settings = make_dummy_settings()
    mock_db = MagicMock()
    mock_session = AsyncMock()
    mock_db.session_factory.return_value.__aenter__.return_value = mock_session

    bundle = sample_bundle("006", "15383134", "2026-11-23")

    mock_snapshot_svc = MagicMock()
    mock_snapshot_svc.fetch_and_create_snapshot = AsyncMock(return_value=bundle)
    mock_snapshot_svc.get_snapshot = AsyncMock(return_value=bundle)
    mock_snapshot_svc.get_latest_snapshot_for_showtime = AsyncMock(return_value=bundle)

    verifier = MultiCinemaVerifier(
        settings=settings,
        db_manager=mock_db,
        snapshot_service=mock_snapshot_svc,
    )

    diag = await verifier.verify_seatmap_and_snapshot(
        cinema_id="006",
        session_id="15383134",
        show_date_iso="2026-11-23",
    )

    assert diag["total_seats"] == 5
    assert diag["active_seats"] == 4
    assert diag["placeholder_seats"] == 1
    assert diag["status_breakdown"]["AVAILABLE"] == 4
    assert diag["type_breakdown"]["STANDARD"] == 1
    assert diag["type_breakdown"]["VIP"] == 1
    assert diag["type_breakdown"]["SWEET_BOX"] == 2
    assert diag["pricing_intact"] is True
    assert diag["sweetbox_count"] == 2
    assert diag["sweetbox_pairs_valid"] is True
    assert diag["source_snapshot_id"] == str(bundle.source_snapshot.snapshot_id)
    assert diag["pricing_snapshot_id"] == str(bundle.pricing_snapshot.pricing_snapshot_id)
    assert diag["roundtrip_verified"] is True


# ==============================================================================
# 5. Full Workflow Execution & Error Isolation Tests
# ==============================================================================


@pytest.mark.asyncio
async def test_workflow_dry_run_mode() -> None:
    settings = make_dummy_settings()
    mock_adapter = MagicMock()
    mock_adapter.get_cinema_list = AsyncMock(
        return_value=CinemaListResponse(
            data=[
                CityGroup(
                    name="Ha Noi",
                    cinemas=[
                        CinemaDetail(
                            id="006",
                            code="006",
                            name="CGV Ba Trieu",
                            address="Ha Noi",
                            latitude="21.01",
                            longitude="105.85",
                            is_gerp=True,
                            specials=[],
                        )
                    ],
                )
            ]
        )
    )

    verifier = MultiCinemaVerifier(
        settings=settings,
        adapter=mock_adapter,
    )

    report = await verifier.execute(
        target_date=date(2026, 11, 23),
        max_cinemas=5,
        dry_run=True,
    )

    assert report["overall_summary"]["status"] == "NOT_RUN"
    assert report["catalog_summary"]["total_cinemas_found"] == 1
    assert len(report["cinemas"]) == 1
    assert report["cinemas"][0]["status"] == "SKIPPED"
    assert report["overall_summary"]["total_schedules_checked"] == 0
    assert report["overall_summary"]["total_seatmaps_attempted"] == 0


@pytest.mark.asyncio
async def test_workflow_error_isolation_across_cinemas() -> None:
    """If one cinema fails schedule retrieval, subsequent cinemas still run."""
    settings = make_dummy_settings()
    mock_adapter = MagicMock()
    mock_adapter.get_cinema_list = AsyncMock(
        return_value=CinemaListResponse(
            data=[
                CityGroup(
                    name="Ha Noi",
                    cinemas=[
                        CinemaDetail(
                            id="006",
                            code="006",
                            name="CGV Ba Trieu",
                            address="Ha Noi",
                            latitude="21.01",
                            longitude="105.85",
                            is_gerp=True,
                            specials=[],
                        ),
                        CinemaDetail(
                            id="007",
                            code="007",
                            name="CGV Mipec",
                            address="Ha Noi",
                            latitude="21.00",
                            longitude="105.82",
                            is_gerp=True,
                            specials=[],
                        ),
                    ],
                )
            ]
        )
    )

    # 006 throws UpstreamError, 007 returns empty schedule
    mock_adapter.get_cinema_schedules = AsyncMock(
        side_effect=[
            CGVUpstreamError("CGV 500 Internal Error", status_code=500),
            CinemaScheduleResponse(data=[]),
        ]
    )

    mock_db = MagicMock()
    mock_db.check_connection = AsyncMock()

    verifier = MultiCinemaVerifier(
        settings=settings,
        db_manager=mock_db,
        adapter=mock_adapter,
    )
    verifier.ensure_active_pricing_config = AsyncMock()

    report = await verifier.execute(
        target_date=date(2026, 11, 23),
        max_cinemas=2,
        delay_seconds=0.0,
    )

    # Overall should be PARTIAL_SUCCESS because cinema 007 succeeded
    assert report["overall_summary"]["status"] == "PARTIAL_SUCCESS"
    assert report["overall_summary"]["cinemas_tested"] == 2
    assert report["overall_summary"]["cinemas_succeeded"] == 1

    # Cinema 006 failed
    assert report["cinemas"][0]["cinema_id"] == "006"
    assert report["cinemas"][0]["status"] in ("FAILURE", "LIVE_FAILURE")
    assert report["cinemas"][0]["schedule_status"] == "LIVE_FAILURE"
    assert "CGVUpstreamError" in report["cinemas"][0]["error"]

    # Cinema 007 succeeded
    assert report["cinemas"][1]["cinema_id"] == "007"
    assert report["cinemas"][1]["status"] in ("SUCCESS", "LIVE_SUCCESS")


@pytest.mark.asyncio
async def test_workflow_attempt_limit_enforced() -> None:
    """Global ceiling on seat maps is strictly enforced."""
    settings = make_dummy_settings()
    mock_adapter = MagicMock()
    mock_adapter.get_cinema_list = AsyncMock(
        return_value=CinemaListResponse(
            data=[
                CityGroup(
                    name="Ha Noi",
                    cinemas=[
                        CinemaDetail(
                            id="006",
                            code="006",
                            name="CGV Ba Trieu",
                            address="Ha Noi",
                            latitude="21.01",
                            longitude="105.85",
                            is_gerp=True,
                            specials=[],
                        )
                    ],
                )
            ]
        )
    )

    # 3 sessions available
    mock_adapter.get_cinema_schedules = AsyncMock(
        return_value=CinemaScheduleResponse(
            data=[
                CinemaSchedule(
                    date="2026-11-23",
                    movies=[
                        Movie(
                            id="101",
                            sku="SKU101",
                            name="Test Movie",
                            thumbnail="thumb.jpg",
                            movie_endtime=120,
                            rating_code="P",
                            rating_icon="p.png",
                            languages=[
                                Language(
                                    code="VN",
                                    name="2D",
                                    name_color="#000",
                                    cinema_type="STANDARD",
                                    service_link="",
                                    sessions=[
                                        Session(id=1, cinema_id="006", time="10:00", cinox_endtime="12:00", room="1", theater="T1", is_booking=True, code="C1", remaining_seats=50, sub_type="2D", showing_date_time="2026-11-23 10:00", showing_type="2D"),
                                        Session(id=2, cinema_id="006", time="13:00", cinox_endtime="15:00", room="1", theater="T1", is_booking=True, code="C2", remaining_seats=50, sub_type="2D", showing_date_time="2026-11-23 13:00", showing_type="2D"),
                                        Session(id=3, cinema_id="006", time="16:00", cinox_endtime="18:00", room="1", theater="T1", is_booking=True, code="C3", remaining_seats=50, sub_type="2D", showing_date_time="2026-11-23 16:00", showing_type="2D"),
                                    ],
                                )
                            ],
                        )
                    ],
                )
            ]
        )
    )

    mock_db = MagicMock()
    mock_db.check_connection = AsyncMock()

    verifier = MultiCinemaVerifier(
        settings=settings,
        db_manager=mock_db,
        adapter=mock_adapter,
    )
    verifier.ensure_active_pricing_config = AsyncMock()
    verifier.has_operator_credentials = MagicMock(return_value=True)
    verifier.verify_seatmap_and_snapshot = AsyncMock(
        return_value={
            "total_seats": 100,
            "active_seats": 90,
            "placeholder_seats": 10,
            "status_breakdown": {"AVAILABLE": 90},
            "type_breakdown": {"STANDARD": 90},
            "pricing_intact": True,
            "sweetbox_count": 0,
            "sweetbox_pairs_valid": True,
            "source_snapshot_id": str(uuid4()),
            "pricing_snapshot_id": str(uuid4()),
            "roundtrip_verified": True,
        }
    )

    # Set max_seatmap_attempts to 2 (fewer than the 3 available sessions)
    report = await verifier.execute(
        target_date=date(2026, 11, 23),
        max_cinemas=1,
        max_seatmap_attempts=2,
        delay_seconds=0.0,
    )

    assert report["overall_summary"]["total_seatmaps_attempted"] == 2
    assert report["overall_summary"]["total_seatmaps_succeeded"] == 2
    assert len(report["cinemas"][0]["sessions"]) == 2


# ==============================================================================
# 6. REST API Endpoint Verification Test
# ==============================================================================


@pytest.mark.asyncio
async def test_verify_api_endpoints_mocked() -> None:
    settings = make_dummy_settings()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/health":
            return httpx.Response(200, json={"status": "healthy"})
        elif path == "/api/v1/cinemas":
            return httpx.Response(200, json={"data": [], "meta": {"request_id": "r1"}})
        elif path == "/api/v1/movies":
            return httpx.Response(200, json={"data": [], "meta": {"request_id": "r2"}})
        elif "/showtimes/by-cinema/006" in path:
            return httpx.Response(200, json={"data": [], "meta": {"request_id": "r3"}})
        return httpx.Response(404, json={"detail": "Not found"})

    transport = httpx.MockTransport(handler)

    verifier = MultiCinemaVerifier(settings=settings)
    with patch("httpx.AsyncClient", return_value=httpx.AsyncClient(transport=transport, base_url="http://test")):
        res = await verifier.verify_api_endpoints(
            api_base_url="http://test",
            sample_cinema_id="006",
            target_date_iso="2026-11-23",
        )

    assert res["endpoints_tested"] >= 4
    assert res["endpoints_succeeded"] >= 4


def test_terminal_summary_printer() -> None:
    """Ensure print_terminal_summary runs without errors on a complete report."""
    report = {
        "metadata": {
            "generated_at": "2026-11-23T10:00:00Z",
            "target_date": "2026-11-23",
            "parameters": {"max_cinemas": 2, "max_seatmap_attempts": 2, "delay_seconds": 1.0, "dry_run": False},
            "environment": {"python_version": "3.13.0", "platform": "win32"},
        },
        "catalog_summary": {"total_cinemas_found": 10, "total_cities": 3},
        "cinemas": [
            {
                "cinema_id": "006",
                "cinema_name": "CGV Ba Trieu",
                "city": "Ha Noi",
                "status": "SUCCESS",
                "schedule": {"sessions_found": 5, "movies_count": 2},
                "seatmaps_attempted": 1,
                "seatmaps_succeeded": 1,
            }
        ],
        "overall_summary": {
            "status": "SUCCESS",
            "cinemas_tested": 1,
            "cinemas_succeeded": 1,
            "total_schedules_checked": 1,
            "total_seatmaps_attempted": 1,
            "total_seatmaps_succeeded": 1,
            "warnings": ["Warning 1"],
            "errors": [],
        },
    }
    # Simply call function to verify no exceptions
    print_terminal_summary(report)


# ==============================================================================
# 7. Timezone & Acceptance Classification Tests (Sprint 1A.8.1)
# ==============================================================================


def test_vietnam_timezone_date_resolution() -> None:
    """Verify Asia/Ho_Chi_Minh timezone awareness and default date resolution."""
    vn_now = get_vietnam_now()
    assert vn_now.tzinfo is not None
    assert str(vn_now.tzinfo) == "Asia/Ho_Chi_Minh" or VIETNAM_TIMEZONE_NAME in str(vn_now.tzinfo)

    default_date = get_default_target_date()
    assert isinstance(default_date, date)
    assert default_date == vn_now.date()

    # CLI parser defaults to Vietnam date
    parser = build_arg_parser()
    args = parser.parse_args([])
    assert args.date == default_date


def test_timezone_day_boundary_resolution() -> None:
    """When UTC is late evening, Vietnam (UTC+7) is already the next calendar day."""
    # 2026-11-23 20:00:00 UTC = 2026-11-24 03:00:00 Asia/Ho_Chi_Minh (+07:00)
    utc_dt = datetime(2026, 11, 23, 20, 0, 0, tzinfo=timezone.utc)
    vn_dt = utc_dt.astimezone(VIETNAM_TZ)

    assert utc_dt.date() == date(2026, 11, 23)
    assert vn_dt.date() == date(2026, 11, 24)


@pytest.mark.asyncio
async def test_acceptance_evidence_structure_and_credential_absence() -> None:
    """When credentials are absent, schedules run LIVE but seatmaps are safely marked NOT_RUN."""
    settings = make_dummy_settings()
    mock_adapter = MagicMock()
    mock_adapter.get_cinema_list = AsyncMock(
        return_value=CinemaListResponse(
            data=[
                CityGroup(
                    name="Ha Noi",
                    cinemas=[
                        CinemaDetail(
                            id="006",
                            code="006",
                            name="CGV Ba Trieu",
                            address="Ha Noi",
                            latitude="21.01",
                            longitude="105.85",
                            is_gerp=True,
                            specials=[],
                        )
                    ],
                )
            ]
        )
    )
    mock_adapter.get_cinema_schedules = AsyncMock(
        return_value=CinemaScheduleResponse(
            data=[
                CinemaSchedule(
                    date="2026-11-23",
                    movies=[
                        Movie(
                            id="101",
                            sku="SKU101",
                            name="Movie 1",
                            thumbnail="t.jpg",
                            movie_endtime=120,
                            rating_code="P",
                            rating_icon="p.png",
                            languages=[
                                Language(
                                    code="VN",
                                    name="2D",
                                    name_color="#000",
                                    cinema_type="STANDARD",
                                    service_link="",
                                    sessions=[
                                        Session(id=1, cinema_id="006", time="10:00", cinox_endtime="12:00", room="1", theater="T1", is_booking=True, code="C1", remaining_seats=50, sub_type="2D", showing_date_time="2026-11-23 10:00", showing_type="2D")
                                    ],
                                )
                            ],
                        )
                    ],
                )
            ]
        )
    )

    mock_db = MagicMock()
    mock_db.check_connection = AsyncMock()

    verifier = MultiCinemaVerifier(
        settings=settings,
        db_manager=mock_db,
        adapter=mock_adapter,
    )
    verifier.ensure_active_pricing_config = AsyncMock()

    # Ensure no credentials
    assert not verifier.has_operator_credentials()

    report = await verifier.execute(
        target_date=date(2026, 11, 23),
        max_cinemas=1,
        delay_seconds=0.0,
    )

    cinema_rec = report["cinemas"][0]
    assert cinema_rec["schedule_status"] == "LIVE_SUCCESS"
    assert cinema_rec["actual_session_count"] == 1
    assert cinema_rec["seatmap_status"] == "NOT_RUN"
    assert cinema_rec["normalization_status"] == "NOT_RUN"
    assert cinema_rec["pricing_status"] == "NOT_RUN"
    assert cinema_rec["snapshot_persistence_status"] == "NOT_RUN"
    assert cinema_rec["snapshot_readback_status"] == "NOT_RUN"
    assert cinema_rec["error_category"] == "OPERATOR_CREDENTIALS_MISSING"
    assert "not configured" in cinema_rec["safe_diagnostic_message"]
    assert report["overall_summary"]["status"] == "PARTIAL_SUCCESS"
    assert len(report["overall_summary"]["missing_evidence"]) >= 1


@pytest.mark.asyncio
async def test_full_live_verification_criteria_met() -> None:
    """When credentials are present and >= 3 cinemas return live seatmaps, status is FULL_LIVE_VERIFICATION."""
    settings = make_dummy_settings()
    settings.CGV_EMAIL = "op@test.com"
    settings.CGV_PASSWORD = "pass"

    cinemas_list = [
        CinemaDetail(id=f"00{i}", code=f"00{i}", name=f"CGV {i}", address=f"City {i}", latitude="1.0", longitude="1.0", is_gerp=True, specials=[])
        for i in range(1, 6)
    ]
    city_groups = [
        CityGroup(name=f"City {i}", cinemas=[cinemas_list[i - 1]])
        for i in range(1, 6)
    ]

    mock_adapter = MagicMock()
    mock_adapter.get_cinema_list = AsyncMock(return_value=CinemaListResponse(data=city_groups))
    mock_adapter.get_cinema_schedules = AsyncMock(
        return_value=CinemaScheduleResponse(
            data=[
                CinemaSchedule(
                    date="2026-11-23",
                    movies=[
                        Movie(
                            id="101",
                            sku="SKU101",
                            name="Movie 1",
                            thumbnail="t.jpg",
                            movie_endtime=120,
                            rating_code="P",
                            rating_icon="p.png",
                            languages=[
                                Language(
                                    code="VN",
                                    name="2D",
                                    name_color="#000",
                                    cinema_type="STANDARD",
                                    service_link="",
                                    sessions=[
                                        Session(id=1, cinema_id="001", time="10:00", cinox_endtime="12:00", room="1", theater="T1", is_booking=True, code="C1", remaining_seats=50, sub_type="2D", showing_date_time="2026-11-23 10:00", showing_type="2D")
                                    ],
                                )
                            ],
                        )
                    ],
                )
            ]
        )
    )

    mock_db = MagicMock()
    mock_db.check_connection = AsyncMock()

    verifier = MultiCinemaVerifier(
        settings=settings,
        db_manager=mock_db,
        adapter=mock_adapter,
    )
    verifier.ensure_active_pricing_config = AsyncMock()
    verifier.verify_seatmap_and_snapshot = AsyncMock(
        return_value={
            "total_seats": 50,
            "active_seats": 50,
            "placeholder_seats": 0,
            "status_breakdown": {"AVAILABLE": 50},
            "type_breakdown": {"STANDARD": 50},
            "pricing_intact": True,
            "sweetbox_count": 0,
            "sweetbox_pairs_valid": True,
            "source_snapshot_id": str(uuid4()),
            "pricing_snapshot_id": str(uuid4()),
            "roundtrip_verified": True,
        }
    )

    report = await verifier.execute(
        target_date=date(2026, 11, 23),
        max_cinemas=5,
        max_seatmap_attempts=5,
        delay_seconds=0.0,
    )

    assert report["overall_summary"]["status"] == "FULL_LIVE_VERIFICATION"
    assert report["overall_summary"]["cinemas_tested"] == 5
    assert report["overall_summary"]["cinemas_succeeded"] == 5
    assert report["overall_summary"]["missing_evidence"] == []


# ==============================================================================
# 8. Live Multi-Cinema Integration Smoke Test (Opt-in)
# ==============================================================================


@pytest.mark.skipif(
    not os.getenv("ENABLE_LIVE_CGV_TESTS"),
    reason="Live CGV tests disabled by default. Set ENABLE_LIVE_CGV_TESTS=1 to run.",
)
@pytest.mark.asyncio
async def test_live_multi_cinema_smoke() -> None:
    """Controlled live smoke test against upstream CGV API across 2 cinemas."""
    verifier = MultiCinemaVerifier.create()
    try:
        report = await verifier.execute(
            target_date=datetime.now(timezone.utc).date(),
            max_cinemas=2,
            max_seatmap_attempts=2,
            delay_seconds=1.0,
        )
        assert report["overall_summary"]["status"] in ("SUCCESS", "PARTIAL_SUCCESS")
        assert report["catalog_summary"]["total_cinemas_found"] > 0
    finally:
        await verifier.aclose()
