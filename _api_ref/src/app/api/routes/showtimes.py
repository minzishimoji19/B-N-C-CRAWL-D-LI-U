"""Read-only CGV showtime endpoints by cinema and by movie."""

from fastapi import APIRouter, Depends, Query, Request

from app.api.dependencies import (
    get_cgv_adapter,
    get_cgv_normalizer,
    get_response_meta,
)
from app.api.errors import APIValidationError
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.normalizer import CGVNormalizer
from app.schemas.catalog import (
    ShowtimeListApiResponse,
    ShowtimeListData,
    ShowtimeSchema,
)
from app.schemas.common import (
    ErrorResponse,
    parse_strict_iso_date,
    validate_identifier,
)
from app.services.snapshots.exceptions import SnapshotNormalizationError

router = APIRouter(prefix="/showtimes", tags=["showtimes"])


def _validate_and_format_cgv_schedule_date(raw_date: str) -> tuple[str, str]:
    """Validate strict YYYY-MM-DD date and return (iso_date_str, cgv_ddmmyyyy_str)."""
    try:
        parsed = parse_strict_iso_date(raw_date, "date")
    except ValueError as exc:
        raise APIValidationError(str(exc)) from exc
    return parsed.isoformat(), parsed.strftime("%d%m%Y")


def _validate_id(raw_id: str, field_name: str) -> str:
    try:
        return validate_identifier(raw_id, field_name)
    except ValueError as exc:
        raise APIValidationError(str(exc)) from exc


@router.get(
    "/by-cinema/{cinema_id}",
    response_model=ShowtimeListApiResponse,
    summary="Retrieve showtimes for a cinema on a specific ISO date",
    responses={
        422: {"model": ErrorResponse, "description": "Invalid cinema_id or date"},
        502: {"model": ErrorResponse, "description": "Upstream CGV or normalization error"},
        503: {"model": ErrorResponse, "description": "Upstream CGV unavailable"},
    },
)
async def list_showtimes_by_cinema(
    request: Request,
    cinema_id: str,
    date: str = Query(..., description="Show date in YYYY-MM-DD format"),
    adapter: CGVAdapter = Depends(get_cgv_adapter),
    normalizer: CGVNormalizer = Depends(get_cgv_normalizer),
) -> ShowtimeListApiResponse:
    """Fetch and normalize showtimes for a single cinema on the requested date."""
    clean_cinema_id = _validate_id(cinema_id, "cinema_id")
    iso_date, cgv_date = _validate_and_format_cgv_schedule_date(date)

    raw_response = await adapter.get_cinema_schedules(
        cinema_id=clean_cinema_id, date=cgv_date
    )
    try:
        normalized = normalizer.normalize_cinema_schedules(
            raw_response, cinema_id=clean_cinema_id
        )
    except Exception as exc:
        raise SnapshotNormalizationError(
            f"Failed to normalize cinema schedules for cinema_id={clean_cinema_id}."
        ) from exc

    items = [ShowtimeSchema.from_normalized(s) for s in normalized]
    return ShowtimeListApiResponse(
        data=ShowtimeListData(items=items, total=len(items), query_date=iso_date),
        meta=get_response_meta(request),
    )


@router.get(
    "/by-movie/{movie_id}",
    response_model=ShowtimeListApiResponse,
    summary="Retrieve showtimes for a movie on a specific ISO date",
    responses={
        422: {"model": ErrorResponse, "description": "Invalid movie_id or date"},
        502: {"model": ErrorResponse, "description": "Upstream CGV or normalization error"},
        503: {"model": ErrorResponse, "description": "Upstream CGV unavailable"},
    },
)
async def list_showtimes_by_movie(
    request: Request,
    movie_id: str,
    date: str = Query(..., description="Show date in YYYY-MM-DD format"),
    adapter: CGVAdapter = Depends(get_cgv_adapter),
    normalizer: CGVNormalizer = Depends(get_cgv_normalizer),
) -> ShowtimeListApiResponse:
    """Fetch and normalize showtimes for a single movie on the requested date."""
    clean_movie_id = _validate_id(movie_id, "movie_id")
    iso_date, cgv_date = _validate_and_format_cgv_schedule_date(date)

    raw_response = await adapter.get_movie_schedules(
        sku=clean_movie_id, date=cgv_date
    )
    try:
        normalized = normalizer.normalize_movie_schedules(
            raw_response, movie_id=clean_movie_id, movie_sku=clean_movie_id
        )
    except Exception as exc:
        raise SnapshotNormalizationError(
            f"Failed to normalize movie schedules for movie_id={clean_movie_id}."
        ) from exc

    items = [ShowtimeSchema.from_normalized(s) for s in normalized]
    return ShowtimeListApiResponse(
        data=ShowtimeListData(items=items, total=len(items), query_date=iso_date),
        meta=get_response_meta(request),
    )
