"""Mocked unit tests (and opt-in live smoke test) for CGVAdapter & CGVSessionManager."""

import asyncio
import logging
import os
from urllib.parse import parse_qs

import httpx
import pytest

from app.core.config import Settings
from app.integrations.cgv import (
    CGVAdapter,
    CGVAuthenticationError,
    CGVConfigurationError,
    CGVConnectionError,
    CGVRequestTimeoutError,
    CGVResponseError,
    CGVSessionManager,
    CGVUpstreamError,
)
from cgv_mcp import server as legacy_server


def make_cgv_settings(**overrides) -> Settings:
    """Create isolated Settings for CGV integration tests without reading .env."""
    defaults = {
        "APP_NAME": "CGV 3D Test API",
        "APP_ENV": "test",
        "DEBUG": False,
        "API_V1_PREFIX": "/api/v1",
        "DATABASE_URL": "postgresql+asyncpg://testuser:testpass@localhost:5432/cgv3d_test",
        "CORS_ORIGINS": "http://localhost:5173",
        "LOG_LEVEL": "INFO",
        "CGV_BASE_API_URL": "https://cgv.test.local/en",
        "CGV_USER_AGENT": "CGVTestAgent/1.0",
        "CGV_X_DEVICE": "iOS_18.3_2.9.4",
        "CGV_SIGNATURE_SECRET_KEY": "test_hmac_secret_key",
        "CGV_EMAIL": "operator@example.com",
        "CGV_PASSWORD": "super_secret_password",
    }
    defaults.update(overrides)
    return Settings(_env_file=None, **defaults)


def sample_login_payload(*, token: str = "tok_abc123", entity_id: str = "998877") -> dict:
    """Return a minimal valid LoginResponse payload matching cgv_mcp.models.LoginData."""
    return {
        "data": {
            "access_token": token,
            "entity_id": entity_id,
            "member_id": "M123",
            "member_card_number": "10002000",
            "member_level": "VIP",
            "total_spend_in_year": 1000000,
            "total_spend_last_year": "500000",
            "current_year": "2026",
            "reference_site": None,
            "fav_region_id": "1",
            "info_available_point": 10,
            "info_expiring_point": 0,
            "info_expected_point": 0,
            "info_total_saving_point": 10,
            "info_total_spend_point": 0,
            "usersessionid": "sess_1",
            "fullname": "Operator User",
            "telephone": "0901234567",
            "email": "operator@example.com",
            "referral_code": "",
            "gender": "M",
            "info_grades": [],
            "avatar": "",
            "is_u22": 0,
            "remain_refund": 0,
            "u22_url": "",
            "info_member_cards": [],
            "partnercard_goto": "",
            "partnercard_title": "",
            "partnercard_icon": "",
        },
        "errors": None,
    }


def sample_seatmap_payload() -> dict:
    """Return a minimal valid SeatMapResponse payload with nullable fields."""
    return {
        "data": [
            {
                "label": "A",
                "seats": [
                    {"id": None, "col": "", "row": ""},
                    {
                        "id": "1",
                        "col": "",
                        "row": "",
                        "seat_type_name": "Standard",
                        "seat_type_color": "#ab9c90",
                        "areanumber": "00100101",
                        "status": "Empty",
                        "ticket_type_code": "01",
                        "price": 79000,
                        "real_price": 79000,
                        "price_u22": 70000,
                        "combo": 1,
                        "couple_code": None,
                    },
                ],
            }
        ],
        "errors": None,
    }


# ---------------------------------------------------------------------------
# Adapter Tests
# ---------------------------------------------------------------------------


def test_hmac_signature_matches_legacy_cgv_mcp(monkeypatch: pytest.MonkeyPatch) -> None:
    """CGVAdapter.generate_signature matches cgv_mcp.server.generate_signature."""
    settings = make_cgv_settings()
    adapter = CGVAdapter(settings)

    monkeypatch.setattr(legacy_server, "X_DEVICE", settings.CGV_X_DEVICE)
    expected = legacy_server.generate_signature(
        "00615383134998877",
        secret_key=settings.CGV_SIGNATURE_SECRET_KEY,
    )
    actual = adapter.generate_signature("00615383134998877")
    assert actual == expected


def test_missing_signature_secret_fails_safely() -> None:
    """Signed CGV operations raise CGVConfigurationError if signing key is missing."""
    settings = make_cgv_settings(CGV_SIGNATURE_SECRET_KEY="")
    adapter = CGVAdapter(settings)
    with pytest.raises(CGVConfigurationError, match="CGV_SIGNATURE_SECRET_KEY"):
        adapter.generate_signature("test")


@pytest.mark.asyncio
async def test_adapter_read_only_endpoints_headers_params_and_models() -> None:
    """CGVAdapter sends verified paths, methods, headers, params, and parses nullables."""
    recorded: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        recorded.append(request)
        path = request.url.path
        if path == "/en/api/cinema/list":
            return httpx.Response(
                200,
                json={
                    "data": [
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
                },
            )
        if path == "/en/api/movie/listSneakShow":
            return httpx.Response(
                200,
                json={
                    "data": [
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
                },
            )
        if path == "/en/cinemas/catalog_mobile/movieSchedules/sku/26028100/date/23112026":
            return httpx.Response(200, json={"data": [{"date": "2026-11-23", "locations": []}]})
        if path == "/en/cinemas/catalog_mobile/siteschedules/id/006/date/23112026":
            return httpx.Response(200, json={"data": [{"date": "2026-11-23", "movies": []}]})
        if path == "/en/api/ticket/seatmap":
            return httpx.Response(200, json=sample_seatmap_payload())
        return httpx.Response(404, json={"error": "unexpected"})

    transport = httpx.MockTransport(handler)
    settings = make_cgv_settings()
    async with httpx.AsyncClient(transport=transport) as client:
        adapter = CGVAdapter(settings, client=client)

        cinemas = await adapter.get_cinema_list()
        movies = await adapter.get_movie_list()
        m_sched = await adapter.get_movie_schedules("26028100", "23112026")
        c_sched = await adapter.get_cinema_schedules("006", "23112026")
        seatmap = await adapter.get_seatmap("006", "998877", "tok_abc123", "20261123", "15383134")

    assert cinemas.data[0].cinemas[0].specials[0].title is None
    assert movies.data[0].movie_trailer is None
    assert movies.data[0].release_date is None
    assert m_sched.data[0].date == "2026-11-23"
    assert c_sched.data[0].date == "2026-11-23"
    assert seatmap.data is not None and seatmap.data[0].seats[0].id is None

    assert [r.method for r in recorded] == ["GET", "GET", "GET", "GET", "POST"]
    for req in recorded:
        assert req.headers["User-Agent"] == settings.CGV_USER_AGENT

    seatmap_req = recorded[4]
    assert seatmap_req.headers["U-Token"] == "tok_abc123"
    assert seatmap_req.headers["X-Device"] == settings.CGV_X_DEVICE
    assert seatmap_req.headers["Content-Type"] == "application/x-www-form-urlencoded"
    form = parse_qs(seatmap_req.content.decode("utf-8"))
    assert form["date"] == ["20261123"]
    assert form["cinema_id"] == ["006"]
    assert form["customer_id"] == ["998877"]
    assert form["session_id"] == ["15383134"]
    assert form["signature"] == [adapter.generate_signature("00615383134998877")]


@pytest.mark.asyncio
async def test_adapter_retry_policy_max_three_attempts_on_transient_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Transient 503 errors retry at most twice (3 total attempts) and succeed on attempt 3."""
    sleep_calls: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleep_calls.append(delay)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)

    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts < 3:
            return httpx.Response(503, json={"error": "busy"})
        return httpx.Response(200, json={"data": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        adapter = CGVAdapter(make_cgv_settings(), client=client)
        res = await adapter.get_cinema_list()

    assert res.data == []
    assert attempts == 3
    assert len(sleep_calls) == 2
    assert 0.4 <= sleep_calls[0] <= 0.6
    assert 1.3 <= sleep_calls[1] <= 1.7

    # Exhausting all 3 attempts raises CGVUpstreamError
    attempts = 0
    sleep_calls.clear()

    def always_503(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        return httpx.Response(503, json={"error": "down"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(always_503)) as client:
        adapter = CGVAdapter(make_cgv_settings(), client=client)
        with pytest.raises(CGVUpstreamError) as exc_info:
            await adapter.get_cinema_list()
        assert exc_info.value.status_code == 503

    assert attempts == 3


@pytest.mark.asyncio
async def test_adapter_does_not_retry_non_retryable_errors_or_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """4xx client errors, invalid JSON, HTML pages, and login() fail on attempt 1."""
    sleep_mock_called = False

    async def fail_if_slept(_: float) -> None:
        nonlocal sleep_mock_called
        sleep_mock_called = True

    monkeypatch.setattr(asyncio, "sleep", fail_if_slept)

    # 1. HTTP 404 -> no retry
    calls = 0

    def handle_404(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(404, json={"error": "not found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle_404)) as client:
        adapter = CGVAdapter(make_cgv_settings(), client=client)
        with pytest.raises(CGVUpstreamError) as exc_info:
            await adapter.get_cinema_list()
        assert exc_info.value.status_code == 404
    assert calls == 1

    # 2. Cloudflare / HTML response -> CGVUpstreamError, no retry
    calls = 0

    def handle_html(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            text="<html><body>Attention Required!</body></html>",
            headers={"content-type": "text/html"},
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle_html)) as client:
        adapter = CGVAdapter(make_cgv_settings(), client=client)
        with pytest.raises(CGVUpstreamError):
            await adapter.get_movie_list()
    assert calls == 1

    # 3. Malformed JSON -> CGVResponseError, no retry
    calls = 0

    def handle_bad_json(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, text="not-json", headers={"content-type": "application/json"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle_bad_json)) as client:
        adapter = CGVAdapter(make_cgv_settings(), client=client)
        with pytest.raises(CGVResponseError):
            await adapter.get_movie_list()
    assert calls == 1

    # 4. Non-idempotent login() on 503 -> never retried
    calls = 0

    def handle_login_503(_: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(503, json={"error": "unavailable"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handle_login_503)) as client:
        adapter = CGVAdapter(make_cgv_settings(), client=client)
        with pytest.raises(CGVUpstreamError):
            await adapter.login("operator@example.com", "pw")
    assert calls == 1
    assert sleep_mock_called is False


@pytest.mark.asyncio
async def test_adapter_timeout_and_connection_error_mapping(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Timeouts map to CGVRequestTimeoutError and network errors to CGVConnectionError."""
    async def no_sleep(_: float) -> None:
        return None

    monkeypatch.setattr(asyncio, "sleep", no_sleep)

    async def slow_handler(_: httpx.Request) -> httpx.Response:
        await asyncio.sleep(0.2)
        return httpx.Response(200, json={"data": []})

    # Real per-attempt asyncio.timeout triggers CGVRequestTimeoutError
    # Restore real asyncio.sleep briefly or use httpx.ReadTimeout
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("read timed out", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(timeout_handler)) as client:
        adapter = CGVAdapter(make_cgv_settings(), client=client)
        with pytest.raises(CGVRequestTimeoutError):
            await adapter.get_cinema_list()

    def connect_err_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("dns failed", request=request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(connect_err_handler)) as client:
        adapter = CGVAdapter(make_cgv_settings(), client=client)
        with pytest.raises(CGVConnectionError):
            await adapter.get_cinema_list()


@pytest.mark.asyncio
async def test_adapter_http_client_cleanup() -> None:
    """Owned AsyncClient is closed on aclose(); injected client is not closed."""
    adapter_owned = CGVAdapter(make_cgv_settings())
    assert not adapter_owned._client.is_closed
    await adapter_owned.aclose()
    assert adapter_owned._client.is_closed

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as ext:
        adapter_injected = CGVAdapter(make_cgv_settings(), client=ext)
        await adapter_injected.aclose()
        assert not ext.is_closed


# ---------------------------------------------------------------------------
# Session Manager Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_session_manager_login_reuse_and_concurrency() -> None:
    """Concurrent get_session() calls trigger only one login and reuse the session."""
    login_calls = 0

    async def handler(request: httpx.Request) -> httpx.Response:
        nonlocal login_calls
        if request.url.path == "/en/api/customer/login":
            login_calls += 1
            await asyncio.sleep(0.02)
            return httpx.Response(
                200,
                json=sample_login_payload(token="secret_tok_1", entity_id="cust_42"),
            )
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        settings = make_cgv_settings()
        adapter = CGVAdapter(settings, client=client)
        manager = CGVSessionManager(adapter, settings)

        sessions = await asyncio.gather(*(manager.get_session() for _ in range(10)))
        reused = await manager.get_session()

    assert login_calls == 1
    assert all(s.u_token == "secret_tok_1" and s.customer_id == "cust_42" for s in sessions)
    assert reused.u_token == "secret_tok_1"
    assert manager.has_active_session is True
    assert manager.authenticated_at is not None


@pytest.mark.asyncio
async def test_session_manager_missing_and_invalid_credentials() -> None:
    """Missing credentials raise CGVConfigurationError; invalid credentials raise CGVAuthenticationError."""
    missing_settings = make_cgv_settings(CGV_EMAIL="", CGV_PASSWORD="")
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200))) as client:
        mgr_missing = CGVSessionManager(CGVAdapter(missing_settings, client=client), missing_settings)
        with pytest.raises(CGVConfigurationError, match="CGV_EMAIL"):
            await mgr_missing.get_session()

    def invalid_login(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"data": None, "errors": [{"code": 401, "detail": "Invalid email or password"}]},
        )

    settings = make_cgv_settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(invalid_login)) as client:
        mgr_invalid = CGVSessionManager(CGVAdapter(settings, client=client), settings)
        with pytest.raises(CGVAuthenticationError):
            await mgr_invalid.get_session()
        assert mgr_invalid.has_active_session is False


@pytest.mark.asyncio
async def test_session_manager_auth_expiry_single_recovery_and_no_infinite_loop() -> None:
    """Auth expiry triggers at most 1 re-login + 1 retry, and stops if still rejected."""
    login_count = 0
    seatmap_count = 0

    def handler_recover_once(request: httpx.Request) -> httpx.Response:
        nonlocal login_count, seatmap_count
        if request.url.path == "/en/api/customer/login":
            login_count += 1
            return httpx.Response(
                200,
                json=sample_login_payload(token=f"tok_{login_count}", entity_id="cust_1"),
            )
        if request.url.path == "/en/api/ticket/seatmap":
            seatmap_count += 1
            if request.headers.get("U-Token") == "tok_1":
                return httpx.Response(
                    200,
                    json={"data": None, "errors": [{"code": 401, "detail": "Token expired"}]},
                )
            return httpx.Response(200, json=sample_seatmap_payload())
        return httpx.Response(404)

    settings = make_cgv_settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_recover_once)) as client:
        mgr = CGVSessionManager(CGVAdapter(settings, client=client), settings)
        res = await mgr.get_seatmap_with_session("006", "20261123", "15383134")

    assert res.data is not None
    assert login_count == 2
    assert seatmap_count == 2

    # If refreshed token is also rejected, fail without infinite re-login loop
    login_count = 0
    seatmap_count = 0

    def handler_always_401(request: httpx.Request) -> httpx.Response:
        nonlocal login_count, seatmap_count
        if request.url.path == "/en/api/customer/login":
            login_count += 1
            return httpx.Response(
                200,
                json=sample_login_payload(token=f"tok_{login_count}", entity_id="cust_1"),
            )
        if request.url.path == "/en/api/ticket/seatmap":
            seatmap_count += 1
            return httpx.Response(401, json={"error": "unauthorized"})
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler_always_401)) as client:
        mgr2 = CGVSessionManager(CGVAdapter(settings, client=client), settings)
        with pytest.raises(CGVAuthenticationError):
            await mgr2.get_seatmap_with_session("006", "20261123", "15383134")

    assert login_count == 2
    assert seatmap_count == 2


@pytest.mark.asyncio
async def test_no_token_or_credential_leakage_in_logs_repr_or_exceptions(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Tokens, customer_id, email, and passwords never appear in logs, repr, or exceptions."""
    caplog.set_level(logging.DEBUG)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/en/api/customer/login":
            return httpx.Response(
                200,
                json=sample_login_payload(
                    token="ULTRA_SECRET_UTOKEN_XYZ",
                    entity_id="SECRET_ENTITY_999",
                ),
            )
        return httpx.Response(401, text="Bearer ULTRA_SECRET_UTOKEN_XYZ rejected")

    settings = make_cgv_settings()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        mgr = CGVSessionManager(CGVAdapter(settings, client=client), settings)
        session = await mgr.get_session()
        assert "ULTRA_SECRET_UTOKEN_XYZ" not in repr(session)
        assert "SECRET_ENTITY_999" not in repr(session)

        with pytest.raises(CGVAuthenticationError) as exc_info:
            await mgr.get_seatmap_with_session("006", "20261123", "15383134")

    combined = caplog.text + str(exc_info.value)
    assert "ULTRA_SECRET_UTOKEN_XYZ" not in combined
    assert "SECRET_ENTITY_999" not in combined
    assert "super_secret_password" not in combined
    assert "operator@example.com" not in combined


# ---------------------------------------------------------------------------
# Opt-in Live Smoke Test (Never runs during default pytest)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    os.getenv("RUN_CGV_LIVE_SMOKE") != "1",
    reason="Opt-in live CGV smoke test; set RUN_CGV_LIVE_SMOKE=1 to execute.",
)
@pytest.mark.asyncio
async def test_opt_in_live_cgv_read_only_catalog_smoke() -> None:
    """Read-only smoke test for public cinema/movie list endpoints."""
    from app.core.config import get_settings

    async with CGVAdapter(get_settings()) as adapter:
        cinemas = await adapter.get_cinema_list()
        movies = await adapter.get_movie_list()
        assert len(cinemas.data) > 0
        assert len(movies.data) > 0
