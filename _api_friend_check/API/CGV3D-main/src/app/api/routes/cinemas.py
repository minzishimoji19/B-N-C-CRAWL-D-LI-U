"""Read-only CGV cinema catalog endpoint."""

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import (
    get_cgv_adapter,
    get_cgv_normalizer,
    get_response_meta,
)
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.normalizer import CGVNormalizer
from app.schemas.catalog import (
    CinemaListApiResponse,
    CinemaListData,
    CinemaSchema,
)
from app.schemas.common import ErrorResponse
from app.services.snapshots.exceptions import SnapshotNormalizationError

router = APIRouter(tags=["catalog"])


@router.get(
    "/cinemas",
    response_model=CinemaListApiResponse,
    summary="Retrieve normalized CGV cinema catalog",
    responses={
        502: {"model": ErrorResponse, "description": "Upstream CGV or normalization error"},
        503: {"model": ErrorResponse, "description": "Upstream CGV unavailable"},
    },
)
async def list_cinemas(
    request: Request,
    adapter: CGVAdapter = Depends(get_cgv_adapter),
    normalizer: CGVNormalizer = Depends(get_cgv_normalizer),
) -> CinemaListApiResponse:
    """Fetch and normalize the read-only CGV cinema catalog."""
    raw_response = await adapter.get_cinema_list()
    try:
        normalized = normalizer.normalize_cinemas(raw_response)
        items = [CinemaSchema.from_normalized(c) for c in normalized]
    except Exception as exc:
        raise SnapshotNormalizationError("Failed to normalize CGV cinema catalog.") from exc

    return CinemaListApiResponse(
        data=CinemaListData(items=items, total=len(items)),
        meta=get_response_meta(request),
    )
