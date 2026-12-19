"""Level A Unit Tests for Room Registry domain models, validation, and label normalization."""

from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.exceptions.room_exceptions import AnchorValidationError
from app.services.publication_service import PublicationService
from app.services.room_resolution_service import normalize_room_label
from app.services.room_service import RoomService, _validate_quaternion
from app.services.rooms.models import (
    AssetFormat,
    CinemaRoom,
    FrozenJsonDict,
    MappingConfidence,
    ModelVersionStatus,
    RoomModel,
    RoomModelPublication,
    RoomModelVersion,
    RoomResolutionResult,
    RoomResolutionStatus,
    RoomSeatAnchor,
    RoomSeatMapping,
    ScreenType,
    SeatTypeHint,
    SnapshotRoomContext,
)


def test_frozen_json_dict_immutability() -> None:
    """FrozenJsonDict rejects all in-place mutation operations."""
    d = FrozenJsonDict({"axes": "Y_UP_RIGHT_HANDED", "unit": "METERS"})
    assert d["axes"] == "Y_UP_RIGHT_HANDED"

    with pytest.raises(TypeError, match="immutable"):
        d["axes"] = "Z_UP"
    with pytest.raises(TypeError, match="immutable"):
        del d["axes"]
    with pytest.raises(TypeError, match="immutable"):
        d.pop("axes")
    with pytest.raises(TypeError, match="immutable"):
        d.update({"extra": 1})
    with pytest.raises(TypeError, match="immutable"):
        d.clear()
    with pytest.raises(TypeError, match="immutable"):
        d.setdefault("extra", 1)


def test_domain_models_are_frozen_and_timezone_aware() -> None:
    """All Room Registry domain models enforce frozen=True and UTC timestamps."""
    naive_dt = datetime(2026, 11, 23, 10, 0, 0)
    room_id = uuid4()
    model_id = uuid4()
    ver_id = uuid4()
    anchor_id = uuid4()
    pub_id = uuid4()
    snap_id = uuid4()

    room = CinemaRoom(
        id=room_id,
        cinema_id="014",
        room_code="cinema-1",
        display_name="Cinema 1",
        cgv_room_label="Cinema 1",
        screen_type=ScreenType.STANDARD,
        created_at=naive_dt,
        updated_at=naive_dt,
    )
    assert room.created_at.tzinfo == timezone.utc
    with pytest.raises(ValidationError):
        room.display_name = "Changed"  # type: ignore[misc]

    model = RoomModel(
        id=model_id,
        room_id=room_id,
        name="Twin 1",
        created_at=naive_dt,
        updated_at=naive_dt,
    )
    with pytest.raises(ValidationError):
        model.name = "Changed"  # type: ignore[misc]

    ver = RoomModelVersion(
        id=ver_id,
        room_model_id=model_id,
        room_id=room_id,
        version_number=1,
        status=ModelVersionStatus.DRAFT,
        asset_uri="s3://bucket/room.glb",
        asset_format=AssetFormat.GLB,
        asset_file_size_bytes=1024,
        asset_sha256="a" * 64,
        coordinate_system=FrozenJsonDict({"axes": "Y_UP_RIGHT_HANDED"}),
        created_at=naive_dt,
    )
    with pytest.raises(ValidationError):
        ver.status = ModelVersionStatus.VALIDATED  # type: ignore[misc]

    anchor = RoomSeatAnchor(
        id=anchor_id,
        model_version_id=ver_id,
        anchor_key="A-01",
        row_label="A",
        seat_label="1",
        position_x=1.0,
        position_y=0.0,
        position_z=5.0,
        created_at=naive_dt,
    )
    with pytest.raises(ValidationError):
        anchor.position_x = 2.0  # type: ignore[misc]

    mapping = RoomSeatMapping(
        id=uuid4(),
        model_version_id=ver_id,
        anchor_id=anchor_id,
        cgv_areacode="00100101",
        cgv_row_label="A",
        cgv_seat_number="1",
        mapping_confidence=MappingConfidence.VERIFIED,
        created_at=naive_dt,
    )
    with pytest.raises(ValidationError):
        mapping.cgv_areacode = "999"  # type: ignore[misc]

    pub = RoomModelPublication(
        id=pub_id,
        room_id=room_id,
        model_version_id=ver_id,
        is_current=True,
        published_by="op",
        publication_reason="init",
        validation_summary=FrozenJsonDict({"valid": True}),
        effective_from=naive_dt,
        created_at=naive_dt,
    )
    with pytest.raises(ValidationError):
        pub.is_current = False  # type: ignore[misc]

    ctx = SnapshotRoomContext(
        id=uuid4(),
        source_snapshot_id=snap_id,
        cinema_id="014",
        session_id="1001",
        show_date="2026-11-23",
        cgv_room_label="Cinema 1",
        resolved_room_id=room_id,
        resolved_model_version_id=ver_id,
        publication_id=pub_id,
        resolution_status=RoomResolutionStatus.RESOLVED,
        created_at=naive_dt,
    )
    res_with_model = RoomResolutionResult(
        context=ctx, room=room, model_version=ver, publication=pub
    )
    assert res_with_model.has_3d_model is True

    ctx_no_model = SnapshotRoomContext(
        id=uuid4(),
        source_snapshot_id=snap_id,
        cinema_id="014",
        session_id="1001",
        show_date="2026-11-23",
        cgv_room_label="Cinema 1",
        resolved_room_id=room_id,
        resolved_model_version_id=None,
        publication_id=None,
        resolution_status=RoomResolutionStatus.RESOLVED,
        created_at=naive_dt,
    )
    res_without_model = RoomResolutionResult(context=ctx_no_model, room=room)
    assert res_without_model.has_3d_model is False


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Cinema 1", "cinema 1"),
        ("  Cinema 1  ", "cinema 1"),
        ("CINEMA\t\n\u00a0  1", "cinema 1"),
        ("Rạp   2 -   Starium", "rạp 2 - starium"),
        ("GOLD   CLASS   01", "gold class 01"),
        ("", ""),
        ("   \t\n  ", ""),
        (None, ""),
    ],
)
def test_normalize_room_label_parametrized(raw: str | None, expected: str) -> None:
    """Verify deterministic whitespace and Unicode case-folding normalization."""
    assert normalize_room_label(raw) == expected


@pytest.mark.parametrize(
    ("qx", "qy", "qz", "qw", "should_pass"),
    [
        (0.0, 0.0, 0.0, 1.0, True),
        (0.0, 0.7071, 0.0, 0.7071, True),
        (0.5, 0.5, 0.5, 0.5, True),
        (0.0, 0.0, 0.0, 0.0, False),
        (1.0, 1.0, 1.0, 1.0, False),
        (0.0, 0.0, 0.0, 1.05, False),
    ],
)
def test_quaternion_validation_unit_norm(
    qx: float, qy: float, qz: float, qw: float, should_pass: bool
) -> None:
    """Verify _validate_quaternion accepts unit quaternions and rejects non-unit ones."""
    if should_pass:
        _validate_quaternion(qx, qy, qz, qw)
    else:
        with pytest.raises(AnchorValidationError, match="normalized"):
            _validate_quaternion(qx, qy, qz, qw)


@pytest.mark.asyncio
async def test_room_service_and_publication_service_input_validation() -> None:
    """Verify input validation before any database mutation occurs."""
    room_svc = RoomService()
    pub_svc = PublicationService()
    mock_session = AsyncMock()

    with pytest.raises(ValueError, match="GLB"):
        await room_svc.create_model_version(
            mock_session,
            room_model_id=uuid4(),
            asset_uri="s3://b/scene.gltf",
            asset_file_size_bytes=100,
            asset_sha256="a" * 64,
            coordinate_system={},
            asset_format="GLTF",  # type: ignore[arg-type]
        )

    with pytest.raises(ValueError, match="> 0"):
        await room_svc.create_model_version(
            mock_session,
            room_model_id=uuid4(),
            asset_uri="s3://b/scene.glb",
            asset_file_size_bytes=0,
            asset_sha256="a" * 64,
            coordinate_system={},
        )

    with pytest.raises(ValueError, match="64-character"):
        await room_svc.create_model_version(
            mock_session,
            room_model_id=uuid4(),
            asset_uri="s3://b/scene.glb",
            asset_file_size_bytes=100,
            asset_sha256="not-a-sha256",
            coordinate_system={},
        )

    with pytest.raises(ValueError, match="empty"):
        await room_svc.create_model_version(
            mock_session,
            room_model_id=uuid4(),
            asset_uri="   ",
            asset_file_size_bytes=100,
            asset_sha256="a" * 64,
            coordinate_system={},
        )

    with pytest.raises(ValueError, match="published_by"):
        await pub_svc.publish_version(
            mock_session,
            room_id=uuid4(),
            model_version_id=uuid4(),
            published_by="   ",
            publication_reason="valid reason",
        )

    with pytest.raises(ValueError, match="publication_reason"):
        await pub_svc.publish_version(
            mock_session,
            room_id=uuid4(),
            model_version_id=uuid4(),
            published_by="operator",
            publication_reason="   ",
        )
