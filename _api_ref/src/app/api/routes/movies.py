"""Read-only CGV movie catalog endpoint."""

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import (
    get_cgv_adapter,
    get_cgv_normalizer,
    get_response_meta,
)
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.normalizer import CGVNormalizer
from app.schemas.catalog import (
    MovieListApiResponse,
    MovieListData,
    MovieSchema,
)
from app.schemas.common import ErrorResponse
from app.services.snapshots.exceptions import SnapshotNormalizationError

router = APIRouter(tags=["catalog"])


@router.get(
    "/movies",
    response_model=MovieListApiResponse,
    summary="Retrieve normalized CGV movie catalog",
    responses={
        502: {"model": ErrorResponse, "description": "Upstream CGV or normalization error"},
        503: {"model": ErrorResponse, "description": "Upstream CGV unavailable"},
    },
)
async def list_movies(
    request: Request,
    adapter: CGVAdapter = Depends(get_cgv_adapter),
    normalizer: CGVNormalizer = Depends(get_cgv_normalizer),
) -> MovieListApiResponse:
    """Fetch and normalize the read-only CGV movie catalog."""
    raw_response = await adapter.get_movie_list()
    try:
        normalized = normalizer.normalize_movies(raw_response)
    except Exception as exc:
        raise SnapshotNormalizationError("Failed to normalize CGV movie catalog.") from exc

    items = [MovieSchema.from_normalized(m) for m in normalized]
    return MovieListApiResponse(
        data=MovieListData(items=items, total=len(items)),
        meta=get_response_meta(request),
    )
