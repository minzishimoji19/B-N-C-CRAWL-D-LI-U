"""Top-level API v1 router registration.

Exposes read-only cinema, movie, showtime, and static 3D room layout / asset APIs.
Seatmap snapshot endpoints are exposed for the optional delayed seat-sync flow.
Quote and database booking-request endpoints remain intentionally excluded from
the static 3D seat selection + direct Zalo booking flow until their customer
workflow is explicitly enabled.
"""

from fastapi import APIRouter

from app.api.routes.cinemas import router as cinemas_router
from app.api.routes.health import db_router as db_health_router
from app.api.routes.health import router as health_router
from app.api.routes.movies import router as movies_router
from app.api.routes.room_assets import router as room_assets_router
from app.api.routes.room_layouts import router as room_layouts_router
from app.api.routes.room_mappings import router as room_mappings_router
from app.api.routes.seatmap_snapshots import router as seatmap_snapshots_router
from app.api.routes.browser_seat_captures import router as browser_seat_captures_router
from app.api.routes.showtimes import router as showtimes_router

api_router = APIRouter()
api_router.include_router(health_router)
api_router.include_router(db_health_router)
api_router.include_router(cinemas_router)
api_router.include_router(movies_router)
api_router.include_router(showtimes_router)
api_router.include_router(room_layouts_router)
api_router.include_router(room_assets_router)
api_router.include_router(room_mappings_router)
api_router.include_router(seatmap_snapshots_router)
api_router.include_router(browser_seat_captures_router)
