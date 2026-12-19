"""Comprehensive API unit and PostgreSQL integration tests for Sprint 1A.7 endpoints."""

import asyncio
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import text

from app.api.dependencies import (
    get_cgv_adapter,
    get_cgv_normalizer,
    get_db,
    get_snapshot_service,
)
from app.core.config import Settings, get_settings
from app.db.session import DatabaseManager
from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVConnectionError,
    CGVRequestTimeoutError,
    CGVUpstreamError,
)
from app.integrations.cgv.models import (
    CinemaListResponse,
    CinemaScheduleResponse,
    MovieListResponse,
    MovieScheduleResponse,
    SeatMapResponse,
)
from app.integrations.cgv.normalizer import CGVNormalizer
from app.main import create_app
from app.services.pricing import PricingConfig, PricingConfigRepository, PricingService
from app.services.snapshots import (
    CGVSourceSnapshot,
    PricingConfigNotFoundError,
    PricingSnapshot,
    SnapshotBundle,
    SnapshotNormalizationError,
    SnapshotNotFoundError,
    SnapshotPersistenceError,
    SnapshotPricingError,
    SnapshotRepository,
    SnapshotService,
    SnapshotSourceType,
)

T0 = datetime(2026, 11, 23, 10, 0, 0, tzinfo=timezone.utc)
T1 = datetime(2026, 11, 23, 10, 1, 0, tzinfo=timezone.utc)
T2 = datetime(2026, 11, 23, 10, 5, 0, tzinfo=timezone.utc)


def make_test_settings() -> Settings:
    return Settings(
        _env_file=None,
        APP_NAME="CGV 3D API Test",
        APP_ENV="test",
        DEBUG=False,
        API_V1_PREFIX="/api/v1",
        DATABASE_URL="postgresql+asyncpg://testuser:testpass@localhost:5432/cgv_test",
        CORS_ORIGINS="http://localhost:5173",
        LOG_LEVEL="INFO",
    )


def sample_cinema_list_response() -> CinemaListResponse:
    return CinemaListResponse(
        data=[
            {
                "name": "Ha Noi",
                "cinemas": [
                    {
                        "id": "006",
                        "name": "CGV Vincom Ba Trieu",
                        "address": "191 Ba Trieu",
                        "code": "CGV006",
                        "is_gerp": True,
                        "specials": [
                            {
                                "id": 10,
                                "code": "IMAX",
                                "title": None,  # Nullable upstream field
                                "small_image": "s.png",
                                "main_image": "m.png",
                            }
                        ],
                        "latitude": "21.011",
                        "longitude": "105.849",
                    }
                ],
            }
        ]
    )


def sample_movie_list_response() -> MovieListResponse:
    return MovieListResponse(
        data=[
            {
                "id": "101",
                "sku": "MOV_101",
                "category_id": 1,
                "name": "Dune: Part Two",
                "thumbnail": "https://example.com/poster.jpg",
                "movie_trailer": None,  # Nullable upstream field
                "movie_event": "",
                "category": "Sci-Fi",
                "release_date": None,  # Nullable upstream field
                "rating_code": "T16",
                "is_sneakshow": False,
                "is_new": True,
                "position": 1,
                "movie_endtime": 166,
                "is_booking": True,
                "is_gerp": False,
                "rating_icon": "t16.png",
                "showing_date": "2026-11-23",
                "codes": "IMAX,3D",
            }
        ]
    )


def _sample_language_dict() -> dict:
    return {
        "name": "2D Phụ Đề Việt",
        "name_color": "#000000",
        "code": "2D",
        "cinema_type": "2D",
        "service_link": "",
        "sessions": [
            {
                "id": 15383158,
                "cinema_id": "006",
                "time": "19:30",
                "room": "Cinema 3",
                "cinox_endtime": "22:16",
                "remaining_seats": 105,
                "showing_type": "Standard",
                "sub_type": "2D",
                "code": "S1",
                "showing_date_time": "2026-11-23 19:30:00",
                "theater": "Cinema 3",
                "is_booking": True,
            }
        ],
    }


def sample_cinema_schedule_response() -> CinemaScheduleResponse:
    return CinemaScheduleResponse(
        data=[
            {
                "date": "2026-11-23",
                "movies": [
                    {
                        "id": "101",
                        "thumbnail": "https://example.com/poster.jpg",
                        "name": "Dune: Part Two",
                        "sku": "MOV_101",
                        "movie_endtime": 166,
                        "rating_code": "T16",
                        "rating_icon": "t16.png",
                        "languages": [_sample_language_dict()],
                    }
                ],
            }
        ]
    )


def sample_movie_schedule_response() -> MovieScheduleResponse:
    return MovieScheduleResponse(
        data=[
            {
                "date": "2026-11-23",
                "locations": [
                    {
                        "city_id": "1",
                        "name": "Ha Noi",
                        "cinemas": [
                            {
                                "id": "006",
                                "name": "CGV Vincom Ba Trieu",
                                "latitude": "21.011",
                                "longitude": "105.849",
                                "languages": [_sample_language_dict()],
                            }
                        ],
                    }
                ],
            }
        ]
    )


def sample_seatmap_response() -> SeatMapResponse:
    """Seat map containing a layout placeholder, Standard, VIP (Sold), Unknown/Unpriced, and a Sweet Box pair."""
    return SeatMapResponse(
        data=[
            {
                "label": "A",
                "seats": [
                    {
                        # Layout placeholder gap at column 0
                        "id": None,
                        "areacode": None,
                        "status": None,
                        "seat_type_name": None,
                        "price": None,
                        "real_price": None,
                    },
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
                        "status": "UnknownStatus",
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


def make_sample_bundle(
    *,
    source_snapshot_id=None,
    pricing_snapshot_id=None,
    pricing_version: int = 1,
    source_type: SnapshotSourceType = SnapshotSourceType.CGV_FETCH,
) -> SnapshotBundle:
    src_id = source_snapshot_id or uuid4()
    prc_id = pricing_snapshot_id or uuid4()
    normalizer = CGVNormalizer()
    seatmap = normalizer.normalize_seatmap(
        sample_seatmap_response(),
        cinema_id="006",
        session_id="15383158",
        show_date="2026-11-23",
    )
    cfg = PricingConfig(
        pricing_version=pricing_version,
        standard_delta_vnd=10000,
        vip_delta_vnd=15000,
        sweet_box_delta_vnd=20000,
        effective_at=T0,
    )
    pricing_result = PricingService().calculate_seatmap(
        seatmap, cfg, pricing_calculated_at=T1
    )
    source_snap = CGVSourceSnapshot(
        snapshot_id=src_id,
        cinema_id="006",
        session_id="15383158",
        show_date="2026-11-23",
        retrieved_at=T0,
        created_at=T0,
        seatmap=seatmap,
        diagnostics=seatmap.diagnostics,
    )
    pricing_snap = PricingSnapshot(
        pricing_snapshot_id=prc_id,
        source_snapshot_id=src_id,
        pricing_version=pricing_version,
        pricing_model=pricing_result.pricing_model,
        currency=pricing_result.currency,
        source_type=source_type,
        applied_deltas=pricing_result.applied_deltas,
        pricing_calculated_at=T1,
        created_at=T1,
        pricing_result=pricing_result,
        diagnostics=pricing_result.diagnostics,
    )
    return SnapshotBundle(
        source_snapshot=source_snap, pricing_snapshot=pricing_snap
    )


# ---------------------------------------------------------------------------
# Catalog Endpoints Tests
# ---------------------------------------------------------------------------


def test_cinema_and_movie_catalog_endpoints_success_empty_and_nullables() -> None:
    """GET /api/v1/cinemas and GET /api/v1/movies return typed normalized data and handle empty lists."""
    app = create_app(custom_settings=make_test_settings())
    mock_adapter = MagicMock()
    mock_adapter.get_cinema_list = AsyncMock(return_value=sample_cinema_list_response())
    mock_adapter.get_movie_list = AsyncMock(return_value=sample_movie_list_response())
    app.dependency_overrides[get_cgv_adapter] = lambda: mock_adapter

    with TestClient(app) as client:
        c_resp = client.get("/api/v1/cinemas", headers={"X-Request-ID": "req-cinema-1"})
        m_resp = client.get("/api/v1/movies", headers={"X-Request-ID": "req-movie-1"})

    assert c_resp.status_code == 200
    c_json = c_resp.json()
    assert c_json["meta"]["request_id"] == "req-cinema-1"
    assert c_json["data"]["total"] == 1
    cinema = c_json["data"]["items"][0]
    assert cinema["cinema_id"] == "006"
    assert cinema["cinema_code"] == "CGV006"
    assert cinema["cinema_name"] == "CGV Vincom Ba Trieu"
    assert cinema["city"] == "Ha Noi"
    assert cinema["specials"][0]["code"] == "IMAX"
    assert cinema["specials"][0]["title"] is None

    assert m_resp.status_code == 200
    m_json = m_resp.json()
    assert m_json["meta"]["request_id"] == "req-movie-1"
    assert m_json["data"]["total"] == 1
    movie = m_json["data"]["items"][0]
    assert movie["movie_id"] == "101"
    assert movie["sku"] == "MOV_101"
    assert movie["title"] == "Dune: Part Two"
    assert movie["release_date"] is None
    assert movie["trailer"] is None
    assert movie["duration_minutes"] == 166

    # Empty catalog lists return 200 with empty items
    mock_adapter.get_cinema_list = AsyncMock(return_value=CinemaListResponse(data=[]))
    mock_adapter.get_movie_list = AsyncMock(return_value=MovieListResponse(data=[]))
    with TestClient(app) as client:
        assert client.get("/api/v1/cinemas").json()["data"] == {"items": [], "total": 0}
        assert client.get("/api/v1/movies").json()["data"] == {"items": [], "total": 0}


def test_catalog_error_mapping_upstream_and_normalization() -> None:
    """Catalog endpoints map upstream CGV errors and normalization failures safely without stack traces."""
    app = create_app(custom_settings=make_test_settings())
    mock_adapter = MagicMock()
    app.dependency_overrides[get_cgv_adapter] = lambda: mock_adapter

    # Upstream 502 error
    mock_adapter.get_cinema_list = AsyncMock(
        side_effect=CGVUpstreamError("HTTP 500 with token=SECRET_TOKEN", status_code=500)
    )
    with TestClient(app) as client:
        resp = client.get("/api/v1/cinemas")
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "UPSTREAM_CGV_ERROR"
    assert "SECRET_TOKEN" not in resp.text

    # Upstream timeout -> 503
    mock_adapter.get_movie_list = AsyncMock(
        side_effect=CGVRequestTimeoutError("Timed out")
    )
    with TestClient(app) as client:
        resp_t = client.get("/api/v1/movies")
    assert resp_t.status_code == 503
    assert resp_t.json()["error"]["code"] == "UPSTREAM_CGV_TIMEOUT"

    # Normalization failure -> 502
    mock_adapter.get_cinema_list = AsyncMock(return_value=sample_cinema_list_response())
    bad_norm = MagicMock()
    bad_norm.normalize_cinemas.side_effect = RuntimeError("Unexpected structure")
    app.dependency_overrides[get_cgv_normalizer] = lambda: bad_norm
    with TestClient(app) as client:
        resp_n = client.get("/api/v1/cinemas")
    assert resp_n.status_code == 502
    assert resp_n.json()["error"]["code"] == "UPSTREAM_NORMALIZATION_ERROR"
    assert "Unexpected structure" not in resp_n.text

    # Upstream HTTP transport error (e.g., ReadError/TransportError) -> 503
    mock_adapter_transport = MagicMock()
    mock_adapter_transport.get_cinema_list = AsyncMock(
        side_effect=CGVConnectionError("CGV network connection error: ReadError.")
    )
    app.dependency_overrides[get_cgv_adapter] = lambda: mock_adapter_transport
    app.dependency_overrides.pop(get_cgv_normalizer, None)
    with TestClient(app) as client:
        resp_conn = client.get("/api/v1/cinemas")
    assert resp_conn.status_code == 503
    assert resp_conn.json()["error"]["code"] == "UPSTREAM_CGV_UNAVAILABLE"

    # Unhandled generic error caught by top-level Exception handler -> 500 with ErrorResponse
    mock_adapter_unhandled = MagicMock()
    mock_adapter_unhandled.get_cinema_list = AsyncMock(
        side_effect=KeyError("unexpected_missing_internal_key")
    )
    app.dependency_overrides[get_cgv_adapter] = lambda: mock_adapter_unhandled
    with TestClient(app, raise_server_exceptions=False) as client:
        resp_500 = client.get("/api/v1/cinemas")
    assert resp_500.status_code == 500
    err_json = resp_500.json()
    assert err_json["error"]["code"] == "INTERNAL_SERVER_ERROR"
    assert "error" in err_json
    assert "meta" in err_json
    assert "unexpected_missing_internal_key" not in resp_500.text


# ---------------------------------------------------------------------------
# Showtime Endpoints Tests
# ---------------------------------------------------------------------------


def test_showtimes_by_cinema_and_by_movie_date_conversion_and_validation() -> None:
    """Showtime endpoints validate ISO YYYY-MM-DD, convert to DDMMYYYY for CGV, and handle empty schedules."""
    app = create_app(custom_settings=make_test_settings())
    mock_adapter = MagicMock()
    mock_adapter.get_cinema_schedules = AsyncMock(
        return_value=sample_cinema_schedule_response()
    )
    mock_adapter.get_movie_schedules = AsyncMock(
        return_value=sample_movie_schedule_response()
    )
    app.dependency_overrides[get_cgv_adapter] = lambda: mock_adapter

    with TestClient(app) as client:
        # 1. Showtimes by cinema
        c_resp = client.get("/api/v1/showtimes/by-cinema/006?date=2026-11-23")
        assert c_resp.status_code == 200
        mock_adapter.get_cinema_schedules.assert_awaited_once_with(
            cinema_id="006", date="23112026"
        )
        c_data = c_resp.json()["data"]
        assert c_data["total"] == 1
        assert c_data["query_date"] == "2026-11-23"
        assert c_data["items"][0]["session_id"] == "15383158"
        assert c_data["items"][0]["cinema_id"] == "006"
        assert c_data["items"][0]["movie_id"] == "101"
        assert c_data["items"][0]["movie_title"] == "Dune: Part Two"

        # 2. Showtimes by movie
        m_resp = client.get("/api/v1/showtimes/by-movie/MOV_101?date=2026-11-23")
        assert m_resp.status_code == 200
        mock_adapter.get_movie_schedules.assert_awaited_once_with(
            sku="MOV_101", date="23112026"
        )
        m_data = m_resp.json()["data"]
        assert m_data["total"] == 1
        assert m_data["items"][0]["session_id"] == "15383158"
        assert m_data["items"][0]["cinema_id"] == "006"
        assert m_data["items"][0]["movie_sku"] == "MOV_101"

        # 3. Empty schedule returns 200 with empty items
        mock_adapter.get_cinema_schedules = AsyncMock(
            return_value=CinemaScheduleResponse(data=[])
        )
        empty_resp = client.get("/api/v1/showtimes/by-cinema/006?date=2026-11-23")
        assert empty_resp.status_code == 200
        assert empty_resp.json()["data"]["items"] == []
        assert empty_resp.json()["data"]["total"] == 0

        # 4. Invalid or missing dates return HTTP 422
        for bad_date in ("23-11-2026", "2026/11/23", "2026-02-30", "invalid", "2026-1-1"):
            r1 = client.get(f"/api/v1/showtimes/by-cinema/006?date={bad_date}")
            r2 = client.get(f"/api/v1/showtimes/by-movie/MOV_101?date={bad_date}")
            assert r1.status_code == 422
            assert r1.json()["error"]["code"] == "VALIDATION_ERROR"
            assert r2.status_code == 422

        missing_date = client.get("/api/v1/showtimes/by-cinema/006")
        assert missing_date.status_code == 422
        assert missing_date.json()["error"]["code"] == "VALIDATION_ERROR"

        # 5. Invalid identifier rejected with HTTP 422
        bad_id = client.get("/api/v1/showtimes/by-cinema/bad$id!?date=2026-11-23")
        assert bad_id.status_code == 422
        assert bad_id.json()["error"]["code"] == "VALIDATION_ERROR"


# ---------------------------------------------------------------------------
# Seat-Map Snapshot Endpoints Removed From Customer Flow
# ---------------------------------------------------------------------------


def test_seatmap_snapshot_endpoints_are_unmounted_in_static_customer_flow() -> None:
    """Customer flow no longer mounts POST/GET /api/v1/seatmap-snapshots endpoints."""
    app = create_app(custom_settings=make_test_settings())
    mock_adapter = MagicMock()
    mock_adapter.get_seatmap = AsyncMock(
        side_effect=AssertionError("Static customer flow must NEVER call CGV seatmap")
    )
    app.dependency_overrides[get_cgv_adapter] = lambda: mock_adapter

    with TestClient(app) as client:
        assert (
            client.post(
                "/api/v1/seatmap-snapshots",
                json={"cinema_id": "006", "session_id": "15383158", "show_date": "2026-11-23"},
            ).status_code
            == 404
        )
        assert client.get(f"/api/v1/seatmap-snapshots/{uuid4()}").status_code == 404
        assert (
            client.get(
                "/api/v1/seatmap-snapshots/latest?cinema_id=006&session_id=15383158&show_date=2026-11-23"
            ).status_code
            == 404
        )

    mock_adapter.get_seatmap.assert_not_awaited()
