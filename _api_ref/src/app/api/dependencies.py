"""FastAPI dependency injection providers for CGV integration, normalizer, and SnapshotService."""

import hmac
import re
from uuid import uuid4

from fastapi import Header, HTTPException, Request, status

from app.assets.service import RoomAssetService
from app.core.config import Settings, get_settings
from app.db.session import get_db
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.normalizer import CGVNormalizer
from app.integrations.cgv.session import CGVSessionManager
from app.schemas.common import ResponseMeta
from app.services.booking_requests.operator_service import BookingRequestOperatorService
from app.services.booking_requests.service import BookingRequestService
from app.services.pricing.repository import PricingConfigRepository
from app.services.pricing.service import PricingService
from app.services.publication_service import PublicationService
from app.services.quotes.repository import QuoteRepository
from app.services.quotes.service import QuoteService
from app.services.room_mapping_service import RoomMappingService
from app.services.room_resolution_service import RoomResolutionService
from app.services.room_service import RoomService
from app.services.rooms.resolution import CGVRoomResolutionService
from app.services.rooms.schedule_bridge import CGVScheduleBridge, CinemaScheduleCache
from app.services.snapshots.repository import SnapshotRepository
from app.services.snapshots.service import SnapshotService
from app.services.viewer_service import ViewerService
from app.storage.base import AssetStorageProvider
from app.storage.factory import get_storage_provider
from app.validation.glb_validator import GLBValidator

_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def get_request_id(request: Request) -> str:
    """Return or assign a safe correlation request ID on request.state."""
    existing = getattr(request.state, "request_id", None)
    if isinstance(existing, str) and existing:
        return existing

    header_val = request.headers.get("X-Request-ID", "").strip()
    if header_val and _SAFE_REQUEST_ID_RE.match(header_val):
        req_id = header_val
    else:
        req_id = str(uuid4())

    request.state.request_id = req_id
    return req_id


def get_response_meta(request: Request) -> ResponseMeta:
    """Build standard ResponseMeta for the current request."""
    return ResponseMeta(request_id=get_request_id(request))


def get_cgv_adapter(request: Request) -> CGVAdapter:
    """Return the application-scoped CGVAdapter instance."""
    adapter: CGVAdapter | None = getattr(request.app.state, "cgv_adapter", None)
    if adapter is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        adapter = CGVAdapter(settings)
        request.app.state.cgv_adapter = adapter
    return adapter


def get_cgv_session_manager(request: Request) -> CGVSessionManager:
    """Return the application-scoped CGVSessionManager instance."""
    mgr: CGVSessionManager | None = getattr(
        request.app.state, "cgv_session_manager", None
    )
    if mgr is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        adapter = get_cgv_adapter(request)
        mgr = CGVSessionManager(adapter, settings)
        request.app.state.cgv_session_manager = mgr
    return mgr


def get_cgv_normalizer(request: Request) -> CGVNormalizer:
    """Return the stateless CGVNormalizer instance."""
    normalizer: CGVNormalizer | None = getattr(
        request.app.state, "cgv_normalizer", None
    )
    if normalizer is None:
        normalizer = CGVNormalizer()
        request.app.state.cgv_normalizer = normalizer
    return normalizer


def get_room_service(request: Request) -> RoomService:
    """Return the application-scoped RoomService instance."""
    svc: RoomService | None = getattr(request.app.state, "room_service", None)
    if svc is None:
        svc = RoomService()
        request.app.state.room_service = svc
    return svc


def get_publication_service(request: Request) -> PublicationService:
    """Return the application-scoped PublicationService instance."""
    svc: PublicationService | None = getattr(
        request.app.state, "publication_service", None
    )
    if svc is None:
        svc = PublicationService()
        request.app.state.publication_service = svc
    return svc


def get_room_resolution_service(request: Request) -> RoomResolutionService:
    """Return the application-scoped RoomResolutionService instance."""
    svc: RoomResolutionService | None = getattr(
        request.app.state, "room_resolution_service", None
    )
    if svc is None:
        svc = RoomResolutionService()
        request.app.state.room_resolution_service = svc
    return svc


def get_room_mapping_service(request: Request) -> RoomMappingService:
    """Return the application-scoped RoomMappingService instance."""
    svc: RoomMappingService | None = getattr(
        request.app.state, "room_mapping_service", None
    )
    if svc is None:
        svc = RoomMappingService()
        request.app.state.room_mapping_service = svc
    return svc


def get_cgv_schedule_cache(request: Request) -> CinemaScheduleCache:
    """Return the application-scoped bounded LRU TTL CinemaScheduleCache."""
    cache: CinemaScheduleCache | None = getattr(
        request.app.state, "cgv_schedule_cache", None
    )
    if cache is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        cache = CinemaScheduleCache(
            enabled=settings.CGV_SCHEDULE_CACHE_ENABLED,
            ttl_seconds=settings.CGV_SCHEDULE_CACHE_TTL_SECONDS,
            max_entries=settings.CGV_SCHEDULE_CACHE_MAX_ENTRIES,
        )
        request.app.state.cgv_schedule_cache = cache
    return cache


def get_cgv_schedule_bridge(request: Request) -> CGVScheduleBridge:
    """Return the application-scoped CGVScheduleBridge."""
    bridge: CGVScheduleBridge | None = getattr(
        request.app.state, "cgv_schedule_bridge", None
    )
    if bridge is None:
        bridge = CGVScheduleBridge(
            adapter=get_cgv_adapter(request),
            cache=get_cgv_schedule_cache(request),
        )
        request.app.state.cgv_schedule_bridge = bridge
    return bridge


def get_cgv_room_resolution_service(request: Request) -> CGVRoomResolutionService:
    """Return the application-scoped CGVRoomResolutionService."""
    svc: CGVRoomResolutionService | None = getattr(
        request.app.state, "cgv_room_resolution_service", None
    )
    if svc is None:
        svc = CGVRoomResolutionService()
        request.app.state.cgv_room_resolution_service = svc
    return svc


def get_snapshot_service(request: Request) -> SnapshotService:
    """Return the application-scoped SnapshotService instance."""
    svc: SnapshotService | None = getattr(request.app.state, "snapshot_service", None)
    if svc is None:
        svc = SnapshotService(
            session_manager=get_cgv_session_manager(request),
            normalizer=get_cgv_normalizer(request),
            pricing_service=PricingService(),
            pricing_config_repo=PricingConfigRepository(),
            snapshot_repo=SnapshotRepository(),
            room_resolution_service=get_room_resolution_service(request),
            schedule_bridge=get_cgv_schedule_bridge(request),
            cgv_room_resolution_service=get_cgv_room_resolution_service(request),
        )
        request.app.state.snapshot_service = svc
    return svc


def get_asset_storage_provider(request: Request) -> AssetStorageProvider:
    """Return the application-scoped AssetStorageProvider instance."""
    provider: AssetStorageProvider | None = getattr(
        request.app.state, "asset_storage_provider", None
    )
    if provider is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        provider = get_storage_provider(settings)
        request.app.state.asset_storage_provider = provider
    return provider


def get_room_asset_service(request: Request) -> RoomAssetService:
    """Return the application-scoped RoomAssetService instance."""
    svc: RoomAssetService | None = getattr(
        request.app.state, "room_asset_service", None
    )
    if svc is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        provider = get_asset_storage_provider(request)
        validator = GLBValidator(
            max_file_size_bytes=settings.STORAGE_MAX_ASSET_SIZE_BYTES,
            max_json_chunk_bytes=settings.VALIDATION_MAX_JSON_CHUNK_BYTES,
        )
        svc = RoomAssetService(
            storage_provider=provider,
            glb_validator=validator,
        )
        request.app.state.room_asset_service = svc
    return svc


def get_viewer_service(request: Request) -> ViewerService:
    """Return the application-scoped ViewerService instance."""
    svc: ViewerService | None = getattr(request.app.state, "viewer_service", None)
    if svc is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        provider = get_asset_storage_provider(request)
        svc = ViewerService(
            settings=settings,
            storage_provider=provider,
        )
        request.app.state.viewer_service = svc
    return svc


def verify_admin_api_key(
    request: Request,
    x_admin_api_key: str | None = Header(default=None, alias="X-Admin-Api-Key"),
) -> None:
    """Fail-closed administrative authorization guard using constant-time key comparison."""
    settings: Settings = (
        getattr(request.app.state, "settings", None) or get_settings()
    )
    expected = settings.ADMIN_API_KEY.strip()
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={
                "code": "ADMIN_AUTH_NOT_CONFIGURED",
                "message": "Administrative authentication is not configured; access denied.",
            },
        )
    if not x_admin_api_key or not hmac.compare_digest(
        x_admin_api_key.strip(), expected
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail={
                "code": "ADMIN_UNAUTHORIZED",
                "message": "Valid administrative credentials are required.",
            },
        )


_QUOTE_RATE_LIMIT_BUCKET: dict[str, list[float]] = {}
_QUOTE_RATE_LIMIT_MAX = 30
_QUOTE_RATE_LIMIT_WINDOW_SECS = 60.0


def rate_limit_quote_creation(request: Request) -> None:
    """Sliding-window IP rate limiter for public quote creation."""
    import time
    client_ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    timestamps = _QUOTE_RATE_LIMIT_BUCKET.setdefault(client_ip, [])
    cutoff = now - _QUOTE_RATE_LIMIT_WINDOW_SECS
    _QUOTE_RATE_LIMIT_BUCKET[client_ip] = [t for t in timestamps if t > cutoff]
    if len(_QUOTE_RATE_LIMIT_BUCKET[client_ip]) >= _QUOTE_RATE_LIMIT_MAX:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail={
                "code": "RATE_LIMIT_EXCEEDED",
                "message": "Too many quote requests created. Please wait before trying again.",
            },
        )
    _QUOTE_RATE_LIMIT_BUCKET[client_ip].append(now)


def get_quote_service(request: Request) -> QuoteService:
    """Return the application-scoped QuoteService instance."""
    svc: QuoteService | None = getattr(request.app.state, "quote_service", None)
    if svc is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        svc = QuoteService(settings=settings)
        request.app.state.quote_service = svc
    return svc


def get_booking_request_service(request: Request) -> BookingRequestService:
    """Return the application-scoped BookingRequestService instance."""
    svc: BookingRequestService | None = getattr(
        request.app.state, "booking_request_service", None
    )
    if svc is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        svc = BookingRequestService(settings=settings)
        request.app.state.booking_request_service = svc
    return svc


def get_booking_request_operator_service(
    request: Request,
) -> BookingRequestOperatorService:
    """Return the application-scoped BookingRequestOperatorService instance."""
    svc: BookingRequestOperatorService | None = getattr(
        request.app.state, "booking_request_operator_service", None
    )
    if svc is None:
        settings: Settings = (
            getattr(request.app.state, "settings", None) or get_settings()
        )
        svc = BookingRequestOperatorService(settings=settings)
        request.app.state.booking_request_operator_service = svc
    return svc


__all__ = [
    "get_asset_storage_provider",
    "get_booking_request_operator_service",
    "get_booking_request_service",
    "get_cgv_adapter",
    "get_cgv_normalizer",
    "get_cgv_session_manager",
    "get_db",
    "get_publication_service",
    "get_quote_service",
    "get_request_id",
    "get_response_meta",
    "get_room_asset_service",
    "get_room_mapping_service",
    "get_room_resolution_service",
    "get_room_service",
    "get_snapshot_service",
    "get_viewer_service",
    "rate_limit_quote_creation",
    "verify_admin_api_key",
]
