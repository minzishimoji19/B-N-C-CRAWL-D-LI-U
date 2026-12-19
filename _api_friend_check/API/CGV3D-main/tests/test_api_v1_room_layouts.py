"""Unit tests for static cinema room layout APIs and legacy route removal."""

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def make_test_settings() -> Settings:
    return Settings(
        APP_ENV="test",
        CGV_API_BASE_URL="https://example.invalid/cgv",
        APP_SECRET_KEY="test-secret-key-for-unit-tests",
        DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/cgv3d_test",
    )


def test_list_and_get_static_room_layouts() -> None:
    """GET /api/v1/room-layouts and /{layout_id} return configured static presets."""
    app = create_app(custom_settings=make_test_settings())

    with TestClient(app) as client:
        list_resp = client.get("/api/v1/room-layouts")
        assert list_resp.status_code == 200
        list_body = list_resp.json()
        assert list_body["meta"]["request_id"]
        items = list_body["data"]["items"]
        assert list_body["data"]["total"] == len(items) == 3
        layout_ids = {item["layout_id"] for item in items}
        assert layout_ids == {"standard-auditorium", "imax-large", "boutique-vip"}

        detail_resp = client.get("/api/v1/room-layouts/imax-large")
        assert detail_resp.status_code == 200
        detail_data = detail_resp.json()["data"]
        assert detail_data["layout_id"] == "imax-large"
        assert detail_data["total_seats"] == 432
        assert detail_data["dimensions"]["row_count"] == 18
        assert detail_data["dimensions"]["seats_per_row"] == 24

        missing_resp = client.get("/api/v1/room-layouts/non-existent-room")
        assert missing_resp.status_code == 404
        assert missing_resp.json()["error"]["code"] == "ROOM_LAYOUT_NOT_FOUND"


def test_resolve_static_room_layout_rules() -> None:
    """GET /api/v1/room-layouts/resolve maps format/room hints deterministically."""
    app = create_app(custom_settings=make_test_settings())

    with TestClient(app) as client:
        default_resp = client.get(
            "/api/v1/room-layouts/resolve?cinema_id=006&room_name=Cinema%203&format_name=2D"
        )
        assert default_resp.status_code == 200
        default_data = default_resp.json()["data"]
        assert default_data["matched_rule"] == "DEFAULT_STANDARD"
        assert default_data["layout"]["layout_id"] == "standard-auditorium"

        imax_resp = client.get(
            "/api/v1/room-layouts/resolve?cinema_id=006&room_name=IMAX%20Laser&format_name=IMAX%203D"
        )
        assert imax_resp.status_code == 200
        imax_data = imax_resp.json()["data"]
        assert imax_data["matched_rule"] == "LARGE_FORMAT_KEYWORD"
        assert imax_data["layout"]["layout_id"] == "imax-large"

        vip_resp = client.get(
            "/api/v1/room-layouts/resolve?cinema_id=006&room_name=Gold%20Class%201&format_name=GOLDCLASS"
        )
        assert vip_resp.status_code == 200
        vip_data = vip_resp.json()["data"]
        assert vip_data["matched_rule"] == "BOUTIQUE_KEYWORD"
        assert vip_data["layout"]["layout_id"] == "boutique-vip"


def test_removed_snapshot_quote_and_booking_routes_return_404() -> None:
    """Customer flow no longer exposes snapshot, quote, or booking-request endpoints."""
    app = create_app(custom_settings=make_test_settings())

    with TestClient(app) as client:
        assert (
            client.post(
                "/api/v1/seatmap-snapshots",
                json={"cinema_id": "006", "session_id": "123", "show_date": "2026-11-23"},
            ).status_code
            == 404
        )
        assert (
            client.get(
                "/api/v1/seatmap-snapshots/latest?cinema_id=006&session_id=123&show_date=2026-11-23"
            ).status_code
            == 404
        )
        assert client.post("/api/v1/quotes", json={}).status_code == 404
        assert client.get("/api/v1/admin/quotes").status_code == 404
        assert client.post("/api/v1/booking-requests", json={}).status_code == 404
        assert client.get("/api/v1/admin/booking-requests").status_code == 404
