"""Top-level API v1 router registration.

Exposes read-only cinema, movie, showtime, and static 3D room layout / asset APIs.
Real-time seatmap snapshot, quote, and database booking-request endpoints are
intentionally excluded from the static 3D seat selection + direct Zalo booking flow.
"""

from fastapi import APIRouter

from app.api.routes.cinemas import router as cinemas_router
from app.api.routes.health import db_router as db_health_router
from app.api.routes.health import router as health_router
from app.api.routes.movies import router as movies_router
from app.api.routes.room_assets import router as room_assets_router
from app.api.routes.room_layouts import router as room_layouts_router
from app.api.routes.room_mappings import router as room_mappings_router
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
