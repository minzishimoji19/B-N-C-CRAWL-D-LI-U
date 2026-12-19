"""Read-only static cinema room layout configuration endpoints."""

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import JSONResponse

from app.api.dependencies import get_response_meta
from app.schemas.common import ErrorDetail, ErrorResponse
from app.schemas.room_layouts import (
    StaticRoomLayoutApiResponse,
    StaticRoomLayoutListApiResponse,
    StaticRoomLayoutListData,
    StaticRoomLayoutResolutionApiResponse,
)
from app.services.rooms.static_layouts import (
    get_static_room_layout_by_id,
    list_static_room_layouts,
    resolve_static_room_layout,
)

router = APIRouter(prefix="/room-layouts", tags=["room-layouts"])


@router.get(
    "",
    response_model=StaticRoomLayoutListApiResponse,
    summary="List all configured static cinema room layouts",
)
async def get_room_layouts(request: Request) -> StaticRoomLayoutListApiResponse:
    """Return static room layout presets without querying live seat availability."""
    items = list_static_room_layouts()
    return StaticRoomLayoutListApiResponse(
        data=StaticRoomLayoutListData(items=items, total=len(items)),
        meta=get_response_meta(request),
    )


@router.get(
    "/resolve",
    response_model=StaticRoomLayoutResolutionApiResponse,
    summary="Resolve static room layout configuration for a selected showtime room/format",
)
async def resolve_room_layout(
    request: Request,
    cinema_id: str | None = Query(default=None, max_length=64),
    room_name: str | None = Query(default=None, max_length=128),
    format_name: str | None = Query(default=None, max_length=128),
) -> StaticRoomLayoutResolutionApiResponse:
    """Deterministically resolve the static auditorium layout for a showtime."""
    resolved = resolve_static_room_layout(
        cinema_id=cinema_id,
        room_name=room_name,
        format_name=format_name,
    )
    return StaticRoomLayoutResolutionApiResponse(
        data=resolved,
        meta=get_response_meta(request),
    )


@router.get(
    "/{layout_id}",
    response_model=StaticRoomLayoutApiResponse,
    summary="Retrieve a static cinema room layout by layout_id",
    responses={
        404: {"model": ErrorResponse, "description": "Static room layout not found"},
    },
)
async def get_room_layout(
    request: Request,
    layout_id: str,
) -> StaticRoomLayoutApiResponse | JSONResponse:
    """Return a single static room layout preset by identifier."""
    layout = get_static_room_layout_by_id(layout_id)
    if layout is None:
        err = ErrorResponse(
            error=ErrorDetail(
                code="ROOM_LAYOUT_NOT_FOUND",
                message=f"Static room layout '{layout_id}' was not found.",
            ),
            meta=get_response_meta(request),
        )
        return JSONResponse(
            status_code=status.HTTP_404_NOT_FOUND,
            content=err.model_dump(),
        )
    return StaticRoomLayoutApiResponse(
        data=layout,
        meta=get_response_meta(request),
    )
