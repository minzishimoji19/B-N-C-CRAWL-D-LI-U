"""Protected administrative HTTP routes for CGV room label mapping management."""

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_db,
    get_response_meta,
    get_room_mapping_service,
    verify_admin_api_key,
)
from app.api.errors import APIValidationError
from app.schemas.common import ErrorResponse, validate_identifier
from app.schemas.room_mappings import (
    AdminRoomMappingListResponse,
    AdminRoomMappingResponse,
    CreateRoomMappingRequest,
    ResolveRoomMappingConflictRequest,
    RoomMappingDTO,
    UpdateRoomMappingStatusRequest,
    VerifyRoomMappingRequest,
)
from app.services.room_mapping_service import RoomMappingService
from app.services.rooms.models import RoomMappingStatus, RoomMappingType

router = APIRouter(
    tags=["admin-room-mappings"],
    dependencies=[Depends(verify_admin_api_key)],
)


@router.get(
    "/admin/cinemas/{cinema_id}/room-mappings",
    response_model=AdminRoomMappingListResponse,
    summary="List CGV room label mappings for a cinema",
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid admin API key"},
        422: {"model": ErrorResponse, "description": "Invalid path or query parameters"},
        503: {"model": ErrorResponse, "description": "Admin auth not configured or DB unavailable"},
    },
)
async def list_cinema_room_mappings(
    request: Request,
    cinema_id: str,
    mapping_status: RoomMappingStatus | None = Query(
        default=None, alias="status", description="Filter by operational mapping status"
    ),
    mapping_type: RoomMappingType | None = Query(
        default=None, description="Filter by mapping provenance type"
    ),
    search: str | None = Query(
        default=None, max_length=128, description="Case-insensitive raw room label substring filter"
    ),
    db: AsyncSession = Depends(get_db),
    mapping_service: RoomMappingService = Depends(get_room_mapping_service),
) -> AdminRoomMappingListResponse:
    """List all CGV room label mappings strictly scoped to the specified cinema."""
    try:
        clean_cinema_id = validate_identifier(cinema_id, "cinema_id")
    except ValueError as exc:
        raise APIValidationError(str(exc)) from exc

    mappings = await mapping_service.list_mappings(
        db,
        cinema_id=clean_cinema_id,
        status=mapping_status,
        mapping_type=mapping_type,
        raw_label_search=search,
    )
    return AdminRoomMappingListResponse(
        data=[RoomMappingDTO.from_domain(m) for m in mappings],
        meta=get_response_meta(request),
    )


@router.post(
    "/admin/cinemas/{cinema_id}/room-mappings",
    response_model=AdminRoomMappingResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Create a manual CGV room label mapping within a cinema",
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid admin API key"},
        404: {"model": ErrorResponse, "description": "Target room not found"},
        409: {"model": ErrorResponse, "description": "Duplicate ACTIVE mapping in cinema"},
        422: {"model": ErrorResponse, "description": "Validation or cross-cinema error"},
    },
)
async def create_cinema_room_mapping(
    request: Request,
    cinema_id: str,
    payload: CreateRoomMappingRequest,
    db: AsyncSession = Depends(get_db),
    mapping_service: RoomMappingService = Depends(get_room_mapping_service),
) -> AdminRoomMappingResponse:
    """Create a manual CGV room label mapping (unverified ALIAS unless verify=True with verified_by)."""
    try:
        clean_cinema_id = validate_identifier(cinema_id, "cinema_id")
    except ValueError as exc:
        raise APIValidationError(str(exc)) from exc

    created = await mapping_service.create_manual_mapping(
        db,
        cinema_id=clean_cinema_id,
        room_id=payload.room_id,
        raw_cgv_room_label=payload.raw_cgv_room_label,
        verify=payload.verify,
        verified_by=payload.verified_by,
        notes=payload.notes,
    )
    return AdminRoomMappingResponse(
        data=RoomMappingDTO.from_domain(created),
        meta=get_response_meta(request),
    )


@router.post(
    "/admin/room-mappings/{mapping_id}/verify",
    response_model=AdminRoomMappingResponse,
    summary="Explicitly verify an existing ACTIVE CGV room mapping",
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid admin API key"},
        404: {"model": ErrorResponse, "description": "Mapping or room not found"},
        409: {"model": ErrorResponse, "description": "Invalid state transition or uniqueness conflict"},
        422: {"model": ErrorResponse, "description": "Invalid verification payload"},
    },
)
async def verify_room_mapping(
    request: Request,
    mapping_id: UUID,
    payload: VerifyRoomMappingRequest,
    db: AsyncSession = Depends(get_db),
    mapping_service: RoomMappingService = Depends(get_room_mapping_service),
) -> AdminRoomMappingResponse:
    """Record explicit administrative verification for an ACTIVE room mapping."""
    updated = await mapping_service.verify_mapping(
        db,
        mapping_id=mapping_id,
        verified_by=payload.verified_by,
        notes=payload.notes,
    )
    return AdminRoomMappingResponse(
        data=RoomMappingDTO.from_domain(updated),
        meta=get_response_meta(request),
    )


@router.post(
    "/admin/room-mappings/{mapping_id}/resolve-conflict",
    response_model=AdminRoomMappingResponse,
    summary="Resolve a CONFLICT CGV room mapping via explicit administrative decision",
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid admin API key"},
        404: {"model": ErrorResponse, "description": "Mapping or target room not found"},
        409: {"model": ErrorResponse, "description": "Mapping not in CONFLICT or active uniqueness conflict"},
        422: {"model": ErrorResponse, "description": "Invalid resolution payload or cross-cinema room"},
    },
)
async def resolve_room_mapping_conflict(
    request: Request,
    mapping_id: UUID,
    payload: ResolveRoomMappingConflictRequest,
    db: AsyncSession = Depends(get_db),
    mapping_service: RoomMappingService = Depends(get_room_mapping_service),
) -> AdminRoomMappingResponse:
    """Resolve a CONFLICT mapping by explicitly selecting a room, deprecating, or suspending."""
    updated = await mapping_service.resolve_conflict(
        db,
        mapping_id=mapping_id,
        action=payload.action,
        resolved_by=payload.resolved_by,
        target_room_id=payload.target_room_id,
        notes=payload.notes,
    )
    return AdminRoomMappingResponse(
        data=RoomMappingDTO.from_domain(updated),
        meta=get_response_meta(request),
    )


@router.post(
    "/admin/room-mappings/{mapping_id}/status",
    response_model=AdminRoomMappingResponse,
    summary="Suspend, deprecate, or safely reactivate a CGV room mapping",
    responses={
        401: {"model": ErrorResponse, "description": "Missing or invalid admin API key"},
        404: {"model": ErrorResponse, "description": "Mapping or room not found"},
        409: {"model": ErrorResponse, "description": "Invalid transition or active uniqueness conflict"},
        422: {"model": ErrorResponse, "description": "Invalid payload or inactive room"},
    },
)
async def update_room_mapping_status(
    request: Request,
    mapping_id: UUID,
    payload: UpdateRoomMappingStatusRequest,
    db: AsyncSession = Depends(get_db),
    mapping_service: RoomMappingService = Depends(get_room_mapping_service),
) -> AdminRoomMappingResponse:
    """Change operational status of a CGV room mapping following strict lifecycle rules."""
    updated = await mapping_service.change_mapping_status(
        db,
        mapping_id=mapping_id,
        target_status=payload.status,
        changed_by=payload.changed_by,
        notes=payload.notes,
    )
    return AdminRoomMappingResponse(
        data=RoomMappingDTO.from_domain(updated),
        meta=get_response_meta(request),
    )
