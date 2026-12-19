"""Seat-map snapshot creation and read-only retrieval endpoints."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_response_meta,
    get_snapshot_service,
    get_viewer_service,
)
from app.api.errors import APIValidationError
from app.schemas.common import (
    ErrorResponse,
    parse_strict_iso_date,
    validate_identifier,
)
from app.schemas.seatmap_snapshots import (
    CreateSeatMapSnapshotRequest,
    SeatMapSnapshotApiResponse,
    SeatMapSnapshotData,
)
from app.schemas.viewer import ViewerApiResponse
from app.services.snapshots.exceptions import SnapshotNotFoundError
from app.services.snapshots.service import SnapshotService
from app.services.viewer_service import ViewerService

router = APIRouter(prefix="/seatmap-snapshots", tags=["seatmap-snapshots"])


@router.post(
    "",
    response_model=SeatMapSnapshotApiResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Fetch fresh CGV seat map and persist immutable source + pricing snapshots",
    responses={
        422: {"model": ErrorResponse, "description": "Invalid request body"},
        500: {"model": ErrorResponse, "description": "Pricing or persistence failure"},
        502: {"model": ErrorResponse, "description": "Upstream CGV or normalization failure"},
        503: {"model": ErrorResponse, "description": "CGV unavailable or pricing config missing"},
    },
)
async def create_seatmap_snapshot(
    request: Request,
    payload: CreateSeatMapSnapshotRequest,
    db: AsyncSession = Depends(get_db),
    snapshot_service: SnapshotService = Depends(get_snapshot_service),
) -> SeatMapSnapshotApiResponse:
    """Create a fresh seat-map source snapshot and initial pricing snapshot via SnapshotService."""
    kwargs: dict[str, str] = {
        "cinema_id": payload.cinema_id,
        "session_id": payload.session_id,
        "show_date": payload.show_date,
    }
    if payload.cgv_room_label is not None:
        kwargs["cgv_room_label"] = payload.cgv_room_label

    bundle = await snapshot_service.fetch_and_create_snapshot(db, **kwargs)
    return SeatMapSnapshotApiResponse(
        data=SeatMapSnapshotData.from_bundle(bundle),
        meta=get_response_meta(request),
    )


@router.get(
    "/latest",
    response_model=SeatMapSnapshotApiResponse,
    summary="Retrieve the latest persisted seat-map snapshot for a showtime without calling CGV",
    responses={
        404: {"model": ErrorResponse, "description": "No persisted snapshot found for showtime"},
        422: {"model": ErrorResponse, "description": "Invalid query parameters"},
        500: {"model": ErrorResponse, "description": "Database persistence error"},
    },
)
async def get_latest_seatmap_snapshot(
    request: Request,
    cinema_id: str = Query(..., description="Cinema identifier"),
    session_id: str = Query(..., description="Showtime session identifier"),
    show_date: str = Query(..., description="Show date in YYYY-MM-DD format"),
    db: AsyncSession = Depends(get_db),
    snapshot_service: SnapshotService = Depends(get_snapshot_service),
) -> SeatMapSnapshotApiResponse:
    """Lookup the latest persisted snapshot for (cinema_id, session_id, show_date). Never calls CGV."""
    try:
        clean_cinema_id = validate_identifier(cinema_id, "cinema_id")
        clean_session_id = validate_identifier(session_id, "session_id")
        clean_show_date = parse_strict_iso_date(show_date, "show_date").isoformat()
    except ValueError as exc:
        raise APIValidationError(str(exc)) from exc

    bundle = await snapshot_service.get_latest_snapshot_for_showtime(
        db,
        cinema_id=clean_cinema_id,
        session_id=clean_session_id,
        show_date=clean_show_date,
    )
    if bundle is None:
        raise SnapshotNotFoundError(
            f"No persisted seat-map snapshot found for cinema_id={clean_cinema_id}, "
            f"session_id={clean_session_id}, show_date={clean_show_date}."
        )

    return SeatMapSnapshotApiResponse(
        data=SeatMapSnapshotData.from_bundle(bundle),
        meta=get_response_meta(request),
    )


@router.get(
    "/{snapshot_id}",
    response_model=SeatMapSnapshotApiResponse,
    summary="Retrieve a persisted seat-map snapshot by source snapshot UUID without calling CGV",
    responses={
        404: {"model": ErrorResponse, "description": "Snapshot not found"},
        422: {"model": ErrorResponse, "description": "Invalid UUID format"},
        500: {"model": ErrorResponse, "description": "Database persistence error"},
    },
)
async def get_seatmap_snapshot(
    request: Request,
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    snapshot_service: SnapshotService = Depends(get_snapshot_service),
) -> SeatMapSnapshotApiResponse:
    """Retrieve a previously persisted source snapshot and its latest applicable pricing snapshot."""
    bundle = await snapshot_service.get_snapshot(
        db, source_snapshot_id=snapshot_id
    )
    return SeatMapSnapshotApiResponse(
        data=SeatMapSnapshotData.from_bundle(bundle),
        meta=get_response_meta(request),
    )


@router.get(
    "/{snapshot_id}/viewer",
    response_model=ViewerApiResponse,
    summary="Retrieve the complete read-only 3D viewer and 2D fallback descriptor for a persisted snapshot",
    responses={
        404: {"model": ErrorResponse, "description": "Snapshot not found"},
        422: {"model": ErrorResponse, "description": "Invalid UUID format"},
        500: {"model": ErrorResponse, "description": "Database persistence error"},
    },
)
async def get_seatmap_snapshot_viewer(
    request: Request,
    response: Response,
    snapshot_id: UUID,
    db: AsyncSession = Depends(get_db),
    viewer_service: ViewerService = Depends(get_viewer_service),
) -> ViewerApiResponse:
    """Return historical room resolution, authorized 3D asset capability URL, seat anchors, and 2D fallback."""
    viewer_data = await viewer_service.get_viewer_descriptor(
        db, source_snapshot_id=snapshot_id
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    return ViewerApiResponse(
        data=viewer_data,
        meta=get_response_meta(request),
    )
