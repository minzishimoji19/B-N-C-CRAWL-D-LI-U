"""Administrative GLB asset upload, inspection, and capability-authorized delivery routes."""

from collections.abc import AsyncIterator
import json
import re
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Header, Query, Request, UploadFile, status
from fastapi.responses import Response, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import (
    get_asset_storage_provider,
    get_db,
    get_response_meta,
    get_room_asset_service,
    verify_admin_api_key,
)
from app.api.errors import APIValidationError
from app.assets.delivery import authorize_asset_delivery
from app.assets.service import RoomAssetService
from app.core.config import Settings, get_settings
from app.exceptions.room_exceptions import ModelVersionNotFoundError, RoomModelNotFoundError
from app.repositories.publication_repository import PublicationRepository
from app.repositories.room_model_repository import RoomModelRepository
from app.schemas.room_assets import (
    AdminAssetInspectionData,
    AdminAssetInspectionResponse,
    AdminAssetUploadData,
    AdminAssetUploadResponse,
    GLBValidationSummaryDTO,
    PublicationSummaryDTO,
    ValidationIssueDTO,
)
from app.storage.base import AssetStorageProvider

router = APIRouter(tags=["room-assets"])

_ALLOWED_UPLOAD_CONTENT_TYPES = {
    "",
    "model/gltf-binary",
    "application/octet-stream",
    "application/gltf-binary",
}
_DEFAULT_COORDINATE_SYSTEM: dict[str, Any] = {
    "up": "+Y",
    "forward": "-Z",
    "unit": "meter",
}
_SINGLE_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _parse_single_byte_range(
    range_header: str, total_size: int
) -> tuple[int, int] | None:
    """Parse an HTTP Range header ('bytes=start-end').

    Returns (start, end) inclusive, or raises APIValidationError on malformed syntax,
    or returns None if the range is unsatisfiable (HTTP 416).
    """
    cleaned = range_header.strip()
    match = _SINGLE_RANGE_RE.match(cleaned)
    if match is None:
        raise APIValidationError(
            "Malformed or unsupported Range header; expected 'bytes=start-end'.",
            code="INVALID_RANGE_HEADER",
        )
    start_str, end_str = match.group(1), match.group(2)
    if not start_str and not end_str:
        raise APIValidationError(
            "Range header must specify start or suffix length.",
            code="INVALID_RANGE_HEADER",
        )

    if total_size == 0:
        return None

    if start_str == "":
        # Suffix byte-range: bytes=-N
        suffix_len = int(end_str)
        if suffix_len <= 0:
            return None
        start = max(0, total_size - suffix_len)
        end = total_size - 1
    else:
        start = int(start_str)
        end = int(end_str) if end_str else (total_size - 1)
        if start >= total_size or end < start:
            return None
        end = min(end, total_size - 1)

    return start, end


@router.post(
    "/admin/rooms/{room_id}/models/{room_model_id}/assets",
    response_model=AdminAssetUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(verify_admin_api_key)],
)
async def upload_room_model_asset(
    request: Request,
    room_id: UUID,
    room_model_id: UUID,
    file: UploadFile = File(...),
    coordinate_system: str | None = Form(default=None),
    geometry_metadata: str | None = Form(default=None),
    db: AsyncSession = Depends(get_db),
    asset_service: RoomAssetService = Depends(get_room_asset_service),
) -> AdminAssetUploadResponse:
    """Stream-upload, validate, promote, and register a DRAFT GLB room model version."""
    settings: Settings = (
        getattr(request.app.state, "settings", None) or get_settings()
    )

    # Validate file extension & content-type (never trust filename as storage path)
    filename = (file.filename or "").strip()
    if filename and not filename.lower().endswith(".glb"):
        await file.close()
        raise APIValidationError(
            "Uploaded asset file must have a '.glb' extension.",
            code="UNSUPPORTED_FILE_EXTENSION",
        )
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in _ALLOWED_UPLOAD_CONTENT_TYPES:
        await file.close()
        raise APIValidationError(
            f"Unsupported content type '{content_type}'; expected 'model/gltf-binary'.",
            code="UNSUPPORTED_MEDIA_TYPE",
        )

    parsed_coord_sys = dict(_DEFAULT_COORDINATE_SYSTEM)
    if coordinate_system is not None and coordinate_system.strip():
        try:
            loaded = json.loads(coordinate_system)
            if not isinstance(loaded, dict):
                raise ValueError("not a dict")
            parsed_coord_sys = loaded
        except Exception as exc:
            await file.close()
            raise APIValidationError(
                "coordinate_system must be a valid JSON object.",
                code="INVALID_COORDINATE_SYSTEM",
            ) from exc

    parsed_geo_meta: dict[str, Any] | None = None
    if geometry_metadata is not None and geometry_metadata.strip():
        try:
            loaded_meta = json.loads(geometry_metadata)
            if not isinstance(loaded_meta, dict):
                raise ValueError("not a dict")
            parsed_geo_meta = loaded_meta
        except Exception as exc:
            await file.close()
            raise APIValidationError(
                "geometry_metadata must be a valid JSON object.",
                code="INVALID_GEOMETRY_METADATA",
            ) from exc

    # Verify room_model_id belongs to room_id before streaming
    model_repo = RoomModelRepository()
    model = await model_repo.get_model_by_id(db, room_model_id)
    if model is None or model.room_id != room_id:
        await file.close()
        raise RoomModelNotFoundError(
            f"RoomModel {room_model_id} not found for room {room_id}."
        )
    # Close read-only lookup transaction so RoomAssetService owns Phase 3 tx cleanly
    if db.in_transaction():
        await db.rollback()

    chunk_size = settings.STORAGE_CHUNK_SIZE_BYTES

    async def _upload_stream() -> AsyncIterator[bytes]:
        try:
            while True:
                chunk = await file.read(chunk_size)
                if not chunk:
                    break
                yield chunk
        finally:
            await file.close()

    db_mgr = getattr(request.app.state, "db", None)
    verify_factory = db_mgr.session_factory if db_mgr is not None else None

    result = await asset_service.upload_room_model_asset(
        db,
        room_model_id=room_model_id,
        stream=_upload_stream(),
        coordinate_system=parsed_coord_sys,
        geometry_metadata=parsed_geo_meta,
        verify_session_factory=verify_factory,
    )

    val = result.validation
    return AdminAssetUploadResponse(
        data=AdminAssetUploadData(
            version_id=result.version.id,
            room_id=result.version.room_id,
            room_model_id=result.version.room_model_id,
            version_number=result.version.version_number,
            status=result.version.status.value,
            asset_format=result.version.asset_format.value,
            asset_file_size_bytes=result.version.asset_file_size_bytes,
            asset_sha256=result.version.asset_sha256,
            staging_cleaned=result.staging_cleaned,
            validation=GLBValidationSummaryDTO(
                valid=val.valid,
                validation_level=val.validation_level.value,
                detected_glb_version=val.detected_glb_version,
                file_size_bytes=val.file_size_bytes,
                json_chunk_size_bytes=val.json_chunk_size_bytes,
                bin_chunk_size_bytes=val.bin_chunk_size_bytes,
                asset_version=val.asset_version,
                asset_min_version=val.asset_min_version,
                generator=val.generator,
                errors=[
                    ValidationIssueDTO(
                        code=e.code,
                        message=e.message,
                        tier=e.tier.value,
                        offset=e.offset,
                        field=e.field,
                    )
                    for e in val.errors
                ],
                warnings=[
                    ValidationIssueDTO(
                        code=w.code,
                        message=w.message,
                        tier=w.tier.value,
                        offset=w.offset,
                        field=w.field,
                    )
                    for w in val.warnings
                ],
            ),
            warnings=list(result.warnings),
            created_at=result.version.created_at,
        ),
        meta=get_response_meta(request),
    )


@router.get(
    "/admin/room-model-versions/{version_id}/asset",
    response_model=AdminAssetInspectionResponse,
    dependencies=[Depends(verify_admin_api_key)],
)
async def inspect_room_model_version_asset(
    request: Request,
    version_id: UUID,
    db: AsyncSession = Depends(get_db),
    asset_service: RoomAssetService = Depends(get_room_asset_service),
) -> AdminAssetInspectionResponse:
    """Inspect persisted model version metadata and physical storage consistency."""
    model_repo = RoomModelRepository()
    pub_repo = PublicationRepository()

    version = await model_repo.get_version_by_id(db, version_id)
    if version is None:
        raise ModelVersionNotFoundError(f"RoomModelVersion {version_id} not found.")

    inspection = await asset_service.inspect_version_asset(db, version_id)
    current_pub = await pub_repo.get_current_for_room(db, version.room_id)
    pub_dto: PublicationSummaryDTO | None = None
    if current_pub is not None and current_pub.model_version_id == version.id:
        pub_dto = PublicationSummaryDTO(
            publication_id=current_pub.id,
            is_current=current_pub.is_current,
            effective_from=current_pub.effective_from,
            effective_to=current_pub.effective_to,
        )

    glb_meta = dict(version.geometry_metadata.get("glb_validation", {}))

    return AdminAssetInspectionResponse(
        data=AdminAssetInspectionData(
            version_id=version.id,
            room_id=version.room_id,
            room_model_id=version.room_model_id,
            version_number=version.version_number,
            status=version.status.value,
            exists_in_storage=inspection.exists_in_storage,
            integrity_matches=inspection.integrity_matches,
            db_file_size_bytes=inspection.db_file_size_bytes,
            db_sha256=inspection.db_sha256,
            storage_file_size_bytes=inspection.storage_file_size_bytes,
            storage_sha256=inspection.storage_sha256,
            glb_validation_metadata=glb_meta,
            current_publication=pub_dto,
            created_at=version.created_at,
            validated_at=version.validated_at,
        ),
        meta=get_response_meta(request),
    )


@router.get(
    "/assets/room-model-versions/{version_id}",
)
async def deliver_room_model_asset(
    request: Request,
    version_id: UUID,
    token: str = Query(..., description="Time-limited HMAC-SHA256 capability token."),
    range_header: str | None = Header(default=None, alias="Range"),
    db: AsyncSession = Depends(get_db),
    storage_provider: AssetStorageProvider = Depends(get_asset_storage_provider),
) -> Response:
    """Stream an authorized published or historical room model GLB binary."""
    settings: Settings = (
        getattr(request.app.state, "settings", None) or get_settings()
    )

    authorized = await authorize_asset_delivery(
        db,
        storage_provider=storage_provider,
        version_id=version_id,
        token=token,
        secret=settings.ASSET_CAPABILITY_SECRET,
        max_token_length=settings.ASSET_CAPABILITY_MAX_TOKEN_LENGTH,
    )

    total_size = authorized.file_size_bytes
    base_headers = {
        "Accept-Ranges": "bytes",
        "ETag": f'"{authorized.sha256_hash}"',
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=3600, immutable",
    }

    if range_header is not None:
        parsed_range = _parse_single_byte_range(range_header, total_size)
        if parsed_range is None:
            return Response(
                status_code=status.HTTP_416_RANGE_NOT_SATISFIABLE,
                headers={
                    "Content-Range": f"bytes */{total_size}",
                    "X-Content-Type-Options": "nosniff",
                },
            )
        start, end = parsed_range
        content_length = end - start + 1
        partial_headers = {
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{total_size}",
            "Content-Length": str(content_length),
        }
        return StreamingResponse(
            storage_provider.open_stream(
                authorized.permanent_key,
                byte_start=start,
                byte_end=end,
            ),
            status_code=status.HTTP_206_PARTIAL_CONTENT,
            media_type="model/gltf-binary",
            headers=partial_headers,
        )

    full_headers = {
        **base_headers,
        "Content-Length": str(total_size),
    }
    return StreamingResponse(
        storage_provider.open_stream(authorized.permanent_key),
        status_code=status.HTTP_200_OK,
        media_type="model/gltf-binary",
        headers=full_headers,
    )
