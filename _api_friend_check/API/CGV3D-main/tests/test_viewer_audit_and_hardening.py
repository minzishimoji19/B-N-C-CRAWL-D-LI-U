"""Focused audit and hardening tests for Sprint 1B.4 3D Viewer Integration.

Covers:
1. Coordinate validation (finite positions, finite quaternions, quaternion norm tolerance).
2. Seat identity & anchor validation (missing areacode, duplicate areacode, inactive anchor,
   cross-version anchor, duplicate anchor assignment).
3. Selectability rules (unmapped real seats in 2D, sold seats, placeholders, unpriced seats).
4. Sweet Box stable identities (seat_identities tuple, exact pair pricing, no double counting).
5. Capability URL security headers (Cache-Control: no-store, Referrer-Policy: no-referrer)
   and logging token redaction (SensitiveTokenFilter).
6. Deterministic ordering of seats, rows, and Sweet Box pairs.
7. O(1) batched query count invariance across different seatmap sizes.
"""

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import logging
from pathlib import Path
import struct
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
import httpx
import pytest
from sqlalchemy import event, text

from app.api.dependencies import get_db
from app.core.config import Settings
from app.core.logging import SensitiveTokenFilter
from app.db.session import DatabaseManager
from app.integrations.cgv.models import CinemaScheduleResponse, SeatMapResponse
from app.integrations.cgv.normalized_models import (
    NormalizedSeatMap,
    NormalizedSeatStatus,
    NormalizedSeatType,
    SeatIdentitySource,
    SeatMapDiagnostics,
)
from app.integrations.cgv.normalizer import CGVNormalizer
from app.main import create_app
from app.repositories.room_mapping_repository import RoomMappingRepository
from app.repositories.snapshot_room_context_repository import (
    SnapshotRoomContextRepository,
)
from app.schemas.viewer import (
    SeatMappingCompleteness,
    ViewerFallbackReason,
    ViewerRenderMode,
    ViewerSeatMappingStatus,
    ViewerSweetBoxPairSchema,
)
from app.services.pricing import PricingConfigRepository, PricingService
from app.services.pricing.models import (
    FrozenDict,
    PricedSeat,
    PricedSweetBoxPair,
    PricingConfig,
    PricingDiagnostics,
    PricingModel,
    PricingResult,
)
from app.services.publication_service import PublicationService
from app.services.room_resolution_service import RoomResolutionService
from app.services.room_service import RoomService
from app.services.rooms.models import (
    CinemaRoom,
    MappingConfidence,
    ModelVersionStatus,
    RoomMappingStatus,
    RoomMappingType,
    RoomModelPublication,
    RoomModelVersion,
    RoomResolutionStatus,
    RoomSeatAnchor,
    RoomSeatMapping,
    ScreenType,
    SeatTypeHint,
    SnapshotRoomContext,
)
from app.services.rooms.normalization import normalize_cgv_room_label
from app.services.rooms.resolution import (
    CGVRoomResolutionResult,
    CGVRoomResolutionService,
    RoomLabelResolutionOutcome,
)
from app.services.rooms.schedule_bridge import CGVScheduleBridge, CinemaScheduleCache
from app.services.snapshots import SnapshotRepository, SnapshotService
from app.services.snapshots.models import (
    CGVSourceSnapshot,
    PricingSnapshot,
    SnapshotSourceType,
)
from app.services.viewer_service import ViewerService
from app.storage.base import PermanentKey, build_permanent_key, build_staging_key
from app.storage.local import LocalStorageProvider

TEST_CAP_SECRET = "audit-hardening-secret-key-must-be-32bytes!"
COORD_SYS = {
    "axes": "Y_UP_RIGHT_HANDED",
    "unit": "METERS",
    "origin": "SCREEN_BOTTOM_CENTER",
}


def _make_valid_glb(payload_tag: bytes = b"v1") -> bytes:
    json_body = b'{"asset":{"version":"2.0","generator":"' + payload_tag + b'"}}'
    while len(json_body) % 4 != 0:
        json_body += b" "
    total_len = 12 + 8 + len(json_body)
    header = struct.pack("<III", 0x46546C67, 2, total_len)
    chunk_hdr = struct.pack("<II", len(json_body), 0x4E4F534A)
    return header + chunk_hdr + json_body


@pytest.fixture
def mock_token():
    with patch(
        "app.services.viewer_service.issue_historical_snapshot_asset_token",
        new=AsyncMock(return_value=(uuid4(), "mock-token-xyz")),
    ):
        yield


def _build_mock_viewer_fixtures(
    *,
    priced_seats: list[PricedSeat],
    sweet_box_pairs: list[PricedSweetBoxPair] | None = None,
    anchors: list[Any] | None = None,
    mappings: list[Any] | None = None,
    model_version_id: UUID | None = None,
    model_version_status: ModelVersionStatus = ModelVersionStatus.VALIDATED,
    pub_effective_offset_minutes: int = -5,
) -> tuple[ViewerService, AsyncMock, UUID]:
    """Helper to assemble a mocked ViewerService with specific test seat & anchor payloads."""
    now = datetime.now(timezone.utc)
    snap_id = uuid4()
    room_id = uuid4()
    model_id = uuid4()
    ver_id = model_version_id or uuid4()
    pub_id = uuid4()

    norm_map = NormalizedSeatMap(
        cinema_id="006",
        session_id="1001",
        show_date="2026-11-23",
        rows=(),
        total_seats=len(priced_seats),
        real_seats=(),
        placeholders=(),
        diagnostics=SeatMapDiagnostics(),
    )

    source_snap = CGVSourceSnapshot(
        snapshot_id=snap_id,
        cinema_id="006",
        session_id="1001",
        show_date="2026-11-23",
        retrieved_at=now,
        created_at=now,
        seatmap=norm_map,
        diagnostics=norm_map.diagnostics,
    )

    prc_result = PricingResult(
        cinema_id="006",
        session_id="1001",
        show_date="2026-11-23",
        pricing_version=1,
        pricing_model=PricingModel.DELTA,
        currency="VND",
        pricing_calculated_at=now,
        seats=tuple(priced_seats),
        sweet_box_pairs=tuple(sweet_box_pairs or []),
        diagnostics=PricingDiagnostics(),
        warnings=(),
    )

    pricing_snap = PricingSnapshot(
        pricing_snapshot_id=uuid4(),
        source_snapshot_id=snap_id,
        pricing_version=1,
        pricing_model=PricingModel.DELTA,
        currency="VND",
        source_type=SnapshotSourceType.CGV_FETCH,
        applied_deltas=FrozenDict({}),
        pricing_calculated_at=now,
        created_at=now,
        pricing_result=prc_result,
        diagnostics=prc_result.diagnostics,
    )

    context = SnapshotRoomContext(
        id=uuid4(),
        source_snapshot_id=snap_id,
        cinema_id="006",
        session_id="1001",
        show_date="2026-11-23",
        resolution_status=RoomResolutionStatus.RESOLVED,
        resolved_room_id=room_id,
        cgv_room_label="Cinema 1",
        resolved_model_version_id=ver_id,
        publication_id=pub_id,
        metadata={},
        created_at=now,
    )

    room = SimpleNamespace(
        id=room_id,
        cinema_id="006",
        room_code="c1",
        display_name="Cinema 1",
        cgv_room_label="Cinema 1",
        screen_type=ScreenType.STANDARD,
    )

    version = SimpleNamespace(
        id=ver_id,
        room_model_id=model_id,
        room_id=room_id,
        version_number=1,
        status=model_version_status,
        asset_uri="models/006/c1/v1.glb",
        asset_file_size_bytes=100,
        asset_sha256="abc",
        coordinate_system=COORD_SYS,
        asset_format="GLB",
    )

    publication = SimpleNamespace(
        id=pub_id,
        room_id=room_id,
        model_version_id=ver_id,
        published_by="ops",
        publication_reason="test",
        effective_from=now + timedelta(minutes=pub_effective_offset_minutes),
        effective_to=None,
    )

    settings = Settings(
        DATABASE_URL="postgresql+asyncpg://mock/db",
        STORAGE_LOCAL_ROOT="./mock",
        ASSET_CAPABILITY_SECRET=TEST_CAP_SECRET,
        ASSET_CAPABILITY_TTL_SECONDS=3600,
    )

    mock_storage = AsyncMock(spec=LocalStorageProvider)
    mock_storage.exists.return_value = True
    meta_mock = MagicMock()
    meta_mock.sha256_hash = "abc"
    meta_mock.file_size_bytes = 100
    mock_storage.get_metadata.return_value = meta_mock

    snap_repo = MagicMock()
    snap_repo.get_source_snapshot = AsyncMock(return_value=source_snap)
    snap_repo.get_latest_pricing_snapshot = AsyncMock(return_value=pricing_snap)

    ctx_repo = MagicMock()
    ctx_repo.get_by_source_snapshot_id = AsyncMock(return_value=context)

    room_repo = MagicMock()
    room_repo.get_by_id = AsyncMock(return_value=room)

    pub_repo = MagicMock()
    pub_repo.get_by_id = AsyncMock(return_value=publication)

    model_repo = MagicMock()
    model_repo.get_version_by_id = AsyncMock(return_value=version)

    anchor_repo = MagicMock()
    anchor_repo.list_by_model_version = AsyncMock(return_value=anchors or [])

    seat_mapping_repo = MagicMock()
    seat_mapping_repo.list_by_model_version = AsyncMock(return_value=mappings or [])

    session = AsyncMock()

    service = ViewerService(
        settings=settings,
        storage_provider=mock_storage,
        snapshot_repo=snap_repo,
        context_repo=ctx_repo,
        room_repo=room_repo,
        model_repo=model_repo,
        publication_repo=pub_repo,
        anchor_repo=anchor_repo,
        seat_mapping_repo=seat_mapping_repo,
    )

    return service, session, snap_id


# ---------------------------------------------------------------------------
# 1. Coordinate Validation Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_coordinate_validation_non_finite_and_denormalized_fallback(mock_token) -> None:
    """Non-finite coordinates or denormalized quaternions must fall back to UNMAPPED."""
    ver_id = uuid4()
    now = datetime.now(timezone.utc)

    # 5 test seats with various transform anomalies
    seats = [
        PricedSeat(
            seat_id="001",
            area_code="001",
            row="A",
            column=1,
            source_order=0,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        PricedSeat(
            seat_id="002",
            area_code="002",
            row="A",
            column=2,
            source_order=1,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        PricedSeat(
            seat_id="003",
            area_code="003",
            row="A",
            column=3,
            source_order=2,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        PricedSeat(
            seat_id="004",
            area_code="004",
            row="A",
            column=4,
            source_order=3,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        PricedSeat(
            seat_id="005",
            area_code="005",
            row="A",
            column=5,
            source_order=4,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
    ]

    anc_valid_id = uuid4()
    anc_nan_pos_id = uuid4()
    anc_inf_pos_id = uuid4()
    anc_nan_rot_id = uuid4()
    anc_denorm_rot_id = uuid4()

    anchors = [
        # Seat 001: Perfectly valid anchor
        SimpleNamespace(
            id=anc_valid_id,
            model_version_id=ver_id,
            anchor_key="A-1",
            row_label="A",
            seat_label="1",
            position_x=1.0,
            position_y=0.2,
            position_z=5.0,
            rotation_quaternion_x=0.0,
            rotation_quaternion_y=0.0,
            rotation_quaternion_z=0.0,
            rotation_quaternion_w=1.0,  # norm = 1.0 (valid)
            is_active=True,
        ),
        # Seat 002: NaN position
        SimpleNamespace(
            id=anc_nan_pos_id,
            model_version_id=ver_id,
            anchor_key="A-2",
            row_label="A",
            seat_label="2",
            position_x=float("nan"),
            position_y=0.2,
            position_z=5.0,
            rotation_quaternion_x=0.0,
            rotation_quaternion_y=0.0,
            rotation_quaternion_z=0.0,
            rotation_quaternion_w=1.0,
            is_active=True,
        ),
        # Seat 003: Inf position
        SimpleNamespace(
            id=anc_inf_pos_id,
            model_version_id=ver_id,
            anchor_key="A-3",
            row_label="A",
            seat_label="3",
            position_x=1.0,
            position_y=float("inf"),
            position_z=5.0,
            rotation_quaternion_x=0.0,
            rotation_quaternion_y=0.0,
            rotation_quaternion_z=0.0,
            rotation_quaternion_w=1.0,
            is_active=True,
        ),
        # Seat 004: NaN quaternion
        SimpleNamespace(
            id=anc_nan_rot_id,
            model_version_id=ver_id,
            anchor_key="A-4",
            row_label="A",
            seat_label="4",
            position_x=1.0,
            position_y=0.2,
            position_z=5.0,
            rotation_quaternion_x=float("nan"),
            rotation_quaternion_y=0.0,
            rotation_quaternion_z=0.0,
            rotation_quaternion_w=1.0,
            is_active=True,
        ),
        # Seat 005: Denormalized quaternion (norm_sq = 4.0 >> 1.02)
        SimpleNamespace(
            id=anc_denorm_rot_id,
            model_version_id=ver_id,
            anchor_key="A-5",
            row_label="A",
            seat_label="5",
            position_x=1.0,
            position_y=0.2,
            position_z=5.0,
            rotation_quaternion_x=0.0,
            rotation_quaternion_y=0.0,
            rotation_quaternion_z=0.0,
            rotation_quaternion_w=2.0,  # norm_sq = 4.0
            is_active=True,
        ),
    ]

    mappings = [
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_valid_id,
            cgv_areacode="001",
            cgv_row_label="A",
            cgv_seat_number="1",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_nan_pos_id,
            cgv_areacode="002",
            cgv_row_label="A",
            cgv_seat_number="2",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_inf_pos_id,
            cgv_areacode="003",
            cgv_row_label="A",
            cgv_seat_number="3",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_nan_rot_id,
            cgv_areacode="004",
            cgv_row_label="A",
            cgv_seat_number="4",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_denorm_rot_id,
            cgv_areacode="005",
            cgv_row_label="A",
            cgv_seat_number="5",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
    ]

    svc, session, snap_id = _build_mock_viewer_fixtures(
        priced_seats=seats,
        anchors=anchors,
        mappings=mappings,
        model_version_id=ver_id,
    )

    data = await svc.get_viewer_descriptor(session, source_snapshot_id=snap_id)

    by_code = {s.area_code: s for s in data.seats}
    assert by_code["001"].mapping_status == ViewerSeatMappingStatus.MAPPED
    assert by_code["001"].anchor_id == anc_valid_id

    # All non-finite or denormalized transforms fell back to UNMAPPED!
    assert by_code["002"].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert by_code["002"].anchor_id is None
    assert by_code["002"].position is None

    assert by_code["003"].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert by_code["003"].anchor_id is None

    assert by_code["004"].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert by_code["004"].anchor_id is None

    assert by_code["005"].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert by_code["005"].anchor_id is None


# ---------------------------------------------------------------------------
# 2. Seat Identity & Anchor Validation Guard Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_seat_identity_and_anchor_guards(mock_token) -> None:
    """Missing areacode -> INVALID_IDENTITY, duplicate areacode -> UNMAPPED for subsequent,
    inactive anchor -> UNMAPPED, cross-version anchor -> UNMAPPED, duplicate anchor -> UNMAPPED.
    """
    ver_id = uuid4()
    other_ver_id = uuid4()
    now = datetime.now(timezone.utc)

    seats = [
        # Seat 1: Missing areacode
        PricedSeat(
            seat_id="fallback_A1",
            area_code="",  # Empty
            row="A",
            column=1,
            source_order=0,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        # Seat 2: Valid areacode "002"
        PricedSeat(
            seat_id="002",
            area_code="002",
            row="A",
            column=2,
            source_order=1,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        # Seat 3: Duplicate areacode "002" (ambiguous!)
        PricedSeat(
            seat_id="002",
            area_code="002",
            row="A",
            column=3,
            source_order=2,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        # Seat 4: Inactive anchor target
        PricedSeat(
            seat_id="004",
            area_code="004",
            row="A",
            column=4,
            source_order=3,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        # Seat 5: Target anchor belongs to other version
        PricedSeat(
            seat_id="005",
            area_code="005",
            row="A",
            column=5,
            source_order=4,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        # Seat 6: Attempts to claim same anchor as Seat 2
        PricedSeat(
            seat_id="006",
            area_code="006",
            row="A",
            column=6,
            source_order=5,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
    ]

    anc_2_id = uuid4()
    anc_inactive_id = uuid4()
    anc_other_ver_id = uuid4()

    anchors = [
        SimpleNamespace(
            id=anc_2_id,
            model_version_id=ver_id,
            anchor_key="A-2",
            row_label="A",
            seat_label="2",
            position_x=2.0,
            position_y=0.2,
            position_z=5.0,
            rotation_quaternion_x=0.0,
            rotation_quaternion_y=0.0,
            rotation_quaternion_z=0.0,
            rotation_quaternion_w=1.0,
            is_active=True,
        ),
        SimpleNamespace(
            id=anc_inactive_id,
            model_version_id=ver_id,
            anchor_key="A-4",
            row_label="A",
            seat_label="4",
            position_x=4.0,
            position_y=0.2,
            position_z=5.0,
            rotation_quaternion_x=0.0,
            rotation_quaternion_y=0.0,
            rotation_quaternion_z=0.0,
            rotation_quaternion_w=1.0,
            is_active=False,  # INACTIVE!
        ),
        SimpleNamespace(
            id=anc_other_ver_id,
            model_version_id=other_ver_id,  # OTHER VERSION!
            anchor_key="A-5",
            row_label="A",
            seat_label="5",
            position_x=5.0,
            position_y=0.2,
            position_z=5.0,
            rotation_quaternion_x=0.0,
            rotation_quaternion_y=0.0,
            rotation_quaternion_z=0.0,
            rotation_quaternion_w=1.0,
            is_active=True,
        ),
    ]

    mappings = [
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_2_id,
            cgv_areacode="002",
            cgv_row_label="A",
            cgv_seat_number="2",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_inactive_id,
            cgv_areacode="004",
            cgv_row_label="A",
            cgv_seat_number="4",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_other_ver_id,
            cgv_areacode="005",
            cgv_row_label="A",
            cgv_seat_number="5",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
        # Mapping for 006 also points to anc_2_id (duplicate anchor assignment!)
        SimpleNamespace(
            id=uuid4(),
            model_version_id=ver_id,
            anchor_id=anc_2_id,
            cgv_areacode="006",
            cgv_row_label="A",
            cgv_seat_number="6",
            mapping_confidence=MappingConfidence.VERIFIED,
        ),
    ]

    svc, session, snap_id = _build_mock_viewer_fixtures(
        priced_seats=seats,
        anchors=anchors,
        mappings=mappings,
        model_version_id=ver_id,
    )

    data = await svc.get_viewer_descriptor(session, source_snapshot_id=snap_id)
    ret_seats = data.seats

    # Seat 1: Missing areacode -> INVALID_IDENTITY
    assert ret_seats[0].mapping_status == ViewerSeatMappingStatus.INVALID_IDENTITY

    # Seat 2: First occurrence of 002 -> MAPPED to anc_2_id
    assert ret_seats[1].mapping_status == ViewerSeatMappingStatus.MAPPED
    assert ret_seats[1].anchor_id == anc_2_id

    # Seat 3: Second occurrence of 002 (duplicate areacode) -> UNMAPPED (never steals anchor!)
    assert ret_seats[2].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert ret_seats[2].anchor_id is None

    # Seat 4: Inactive anchor -> UNMAPPED
    assert ret_seats[3].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert ret_seats[3].anchor_id is None

    # Seat 5: Cross-version anchor -> UNMAPPED
    assert ret_seats[4].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert ret_seats[4].anchor_id is None

    # Seat 6: Duplicate anchor assignment -> UNMAPPED
    assert ret_seats[5].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert ret_seats[5].anchor_id is None


# ---------------------------------------------------------------------------
# 3. Selectability Semantics Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_selectability_semantics_unmapped_real_seat_remains_selectable(mock_token) -> None:
    """Real unmapped seats remain selectable in 2D if priced & available.
    Placeholders, sold seats, and unpriced seats are not selectable.
    """
    now = datetime.now(timezone.utc)
    seats = [
        # Available + priced standard seat, but has no 3D anchor
        PricedSeat(
            seat_id="001",
            area_code="001",
            row="A",
            column=1,
            source_order=0,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        # Sold seat
        PricedSeat(
            seat_id="002",
            area_code="002",
            row="A",
            column=2,
            source_order=1,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.SOLD,
            is_priced=True,
            is_selectable=False,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        # Unpriced seat
        PricedSeat(
            seat_id="003",
            area_code="003",
            row="A",
            column=3,
            source_order=2,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=False,
            is_selectable=False,
            original_price=None,
            applicable_delta=None,
            selling_price=None,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
    ]

    # No anchors or mappings -> everything is UNMAPPED
    svc, session, snap_id = _build_mock_viewer_fixtures(
        priced_seats=seats, anchors=[], mappings=[]
    )

    data = await svc.get_viewer_descriptor(session, source_snapshot_id=snap_id)

    # Seat 1: UNMAPPED, but still selectable in 2D!
    assert data.seats[0].mapping_status == ViewerSeatMappingStatus.UNMAPPED
    assert data.seats[0].is_selectable is True

    # Seat 2: Sold -> not selectable
    assert data.seats[1].is_selectable is False

    # Seat 3: Unpriced -> not selectable
    assert data.seats[2].is_selectable is False


# ---------------------------------------------------------------------------
# 4. Sweet Box Stable Identities & Exact Pricing Preservation
# ---------------------------------------------------------------------------


def test_sweet_box_schema_and_exact_pricing_preservation() -> None:
    """ViewerSweetBoxPairSchema must expose seat_identities tuple alongside seat_ids
    and preserve exact pair pricing without recalculation or double counting.
    """
    pair = ViewerSweetBoxPairSchema(
        couple_code="SB-01",
        seat_ids=("00100201", "00100202"),
        original_pair_price=240000,
        pair_delta=40000,
        selling_pair_price=280000,
        currency="VND",
        mapped_seat_count=2,
        all_seats_mapped=True,
    )
    # seat_identities populated automatically via model validator
    assert pair.seat_identities == ("00100201", "00100202")
    assert pair.selling_pair_price == pair.original_pair_price + pair.pair_delta
    assert pair.selling_pair_price == 280000


# ---------------------------------------------------------------------------
# 5. Sensitive Token Logging Filter Test
# ---------------------------------------------------------------------------


def test_sensitive_token_logging_filter() -> None:
    """SensitiveTokenFilter must scrub capability tokens from log records."""
    flt = SensitiveTokenFilter()

    # Log record with token in msg
    rec = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="",
        lineno=1,
        msg="GET /api/v1/assets/room-model-versions/123?token=secret12345 HTTP/1.1",
        args=(),
        exc_info=None,
    )
    flt.filter(rec)
    assert "secret12345" not in rec.msg
    assert "token=[REDACTED]" in rec.msg

    # Log record with token in args
    rec_args = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname="",
        lineno=1,
        msg="Issued capability URL: %s",
        args=("/assets/v1?token=supersecret&other=val",),
        exc_info=None,
    )
    flt.filter(rec_args)
    assert "supersecret" not in rec_args.args[0]
    assert "token=[REDACTED]&other=val" in rec_args.args[0]


# ---------------------------------------------------------------------------
# 6. Deterministic Ordering Test
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deterministic_ordering_of_seats_and_sweetbox_pairs(mock_token) -> None:
    """Seats and sweet box pairs must be sorted deterministically."""
    now = datetime.now(timezone.utc)

    # Shuffled input order
    seats = [
        PricedSeat(
            seat_id="002",
            area_code="002",
            row="A",
            column=2,
            source_order=1,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        PricedSeat(
            seat_id="001",
            area_code="001",
            row="A",
            column=1,
            source_order=0,
            seat_type=NormalizedSeatType.STANDARD,
            seat_status=NormalizedSeatStatus.AVAILABLE,
            is_priced=True,
            is_selectable=True,
            original_price=79000,
            applicable_delta=10000,
            selling_price=89000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
    ]

    sb_pairs = [
        PricedSweetBoxPair(
            couple_code="SB-02",
            seat_ids=("004", "005"),
            original_pair_price=200000,
            pair_delta=40000,
            selling_pair_price=240000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
        PricedSweetBoxPair(
            couple_code="SB-01",
            seat_ids=("001", "002"),
            original_pair_price=200000,
            pair_delta=40000,
            selling_pair_price=240000,
            currency="VND",
            pricing_version=1,
            pricing_model=PricingModel.DELTA,
            pricing_calculated_at=now,
        ),
    ]

    svc, session, snap_id = _build_mock_viewer_fixtures(
        priced_seats=seats, sweet_box_pairs=sb_pairs, anchors=[], mappings=[]
    )

    data = await svc.get_viewer_descriptor(session, source_snapshot_id=snap_id)

    # Seats sorted by source_order: seat 001 (order 0) before 002 (order 1)
    assert [s.seat_identity for s in data.seats] == ["001", "002"]

    # Sweet box pairs sorted by couple_code: SB-01 before SB-02
    assert [p.couple_code for p in data.sweet_box_pairs] == ["SB-01", "SB-02"]


# ---------------------------------------------------------------------------
# 7. PostgreSQL Integration: Query Count Invariance & Security Headers
# ---------------------------------------------------------------------------


def _prepare_alembic_config(tmp_path: Path, schema_name: str) -> Config:
    repo_root = Path(__file__).resolve().parent.parent
    versions_src = repo_root / "alembic" / "versions"
    versions_dst = tmp_path / "versions"
    versions_dst.mkdir(parents=True, exist_ok=True)
    for mig in versions_src.glob("*.py"):
        (versions_dst / mig.name).write_text(
            mig.read_text(encoding="utf-8"), encoding="utf-8"
        )

    (tmp_path / "script.py.mako").write_text(
        (repo_root / "alembic" / "script.py.mako").read_text(encoding="utf-8"),
        encoding="utf-8",
    )

    (tmp_path / "env.py").write_text(
        f'''import asyncio
from alembic import context
from sqlalchemy import pool, text
from sqlalchemy.ext.asyncio import async_engine_from_config
from app.core.config import get_settings
from app.db.base import Base
import app.db.models

config = context.config

def do_run(connection):
    connection.execute(text('SET search_path TO "{schema_name}"'))
    context.configure(
        connection=connection,
        target_metadata=Base.metadata,
        version_table_schema="{schema_name}",
    )
    with context.begin_transaction():
        context.run_migrations()

async def run_async():
    section = config.get_section(config.config_ini_section, {{}})
    section["sqlalchemy.url"] = get_settings().DATABASE_URL
    connectable = async_engine_from_config(section, prefix="sqlalchemy.", poolclass=pool.NullPool)
    async with connectable.connect() as connection:
        await connection.run_sync(do_run)
        await connection.commit()
    await connectable.dispose()

asyncio.run(run_async())
''',
        encoding="utf-8",
    )

    cfg = Config()
    cfg.set_main_option("script_location", str(tmp_path))
    return cfg


async def _write_permanent_glb(
    storage: LocalStorageProvider,
    *,
    cinema_id: str,
    room_code: str,
    version_number: int,
    glb_bytes: bytes,
) -> tuple[str, str, int]:
    async def _stream():
        yield glb_bytes

    staging_key = build_staging_key(uuid4().hex)
    await storage.stage_stream(staging_key, _stream())
    perm_key = build_permanent_key(
        cinema_id=cinema_id, room_code=room_code, version_number=version_number
    )
    await storage.promote(staging_key, perm_key)
    sha256 = hashlib.sha256(glb_bytes).hexdigest()
    return str(perm_key), sha256, len(glb_bytes)


def _sample_schedule(cinema_id: str, session_rooms: list[tuple[int, str]]) -> CinemaScheduleResponse:
    return CinemaScheduleResponse(
        data=[
            {
                "date": "2026-11-23",
                "movies": [
                    {
                        "id": "101",
                        "thumbnail": "https://example.com/poster.jpg",
                        "name": "Inception",
                        "sku": "MOV_101",
                        "movie_endtime": 166,
                        "rating_code": "T16",
                        "rating_icon": "t16.png",
                        "languages": [
                            {
                                "name": "2D",
                                "name_color": "#000000",
                                "code": "2D",
                                "cinema_type": "Standard",
                                "service_link": "",
                                "sessions": [
                                    {
                                        "id": sid,
                                        "cinema_id": cinema_id,
                                        "time": "19:30",
                                        "cinox_endtime": "22:00",
                                        "room": room_label,
                                        "theater": "CGV Test",
                                        "is_booking": True,
                                        "code": f"S{sid}",
                                        "remaining_seats": 100,
                                        "sub_type": "2D",
                                        "showing_date_time": "2026-11-23 19:30:00",
                                        "showing_type": "Standard",
                                    }
                                    for sid, room_label in session_rooms
                                ],
                            }
                        ],
                    }
                ],
            }
        ]
    )


def _generate_seatmap_response(rows_count: int, cols_count: int) -> SeatMapResponse:
    rows = []
    for r_idx in range(rows_count):
        row_label = chr(ord("A") + r_idx)
        seats = []
        for c_idx in range(1, cols_count + 1):
            areacode = f"00100{r_idx + 1:02d}{c_idx:02d}"
            seats.append({
                "id": str(c_idx),
                "areacode": areacode,
                "areanumber": areacode,
                "seat_type_name": "Standard",
                "status": "Empty",
                "price": 79000,
                "real_price": 79000,
                "combo": 1,
                "couple_code": None,
            })
        rows.append({"label": row_label, "seats": seats})
    return SeatMapResponse(data=rows)


@pytest.mark.asyncio
async def test_query_count_invariance_and_response_security_headers_postgresql(
    tmp_path: Path,
) -> None:
    """Prove O(1) query count invariance (exact same query count for 4 seats vs 20 seats)
    and verify response security headers (Cache-Control: no-store, Referrer-Policy: no-referrer).
    """
    from app.core.config import get_settings
    base_settings = get_settings()
    schema_name = f"test_invariance_{uuid4().hex[:8]}"
    setup_mgr = DatabaseManager(base_settings.DATABASE_URL)
    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path / "alembic", schema_name)
    test_mgr = DatabaseManager(base_settings.DATABASE_URL, echo=False)

    storage_root = tmp_path / "storage"
    storage = LocalStorageProvider(root_dir=storage_root)

    room_svc = RoomService()
    pub_svc = PublicationService()
    res_svc = RoomResolutionService()
    cgv_res_svc = CGVRoomResolutionService()

    glb_bytes = _make_valid_glb(b"invariance-geom")

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))

            # Setup Room 1 with active model & publication
            r1 = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="c1",
                display_name="Cinema 1",
                cgv_room_label="Cinema 1",
                screen_type=ScreenType.STANDARD,
            )
            m1 = await room_svc.create_room_model(
                session, room_id=r1.id, name="Cinema 1 Twin"
            )
            uri_v1, sha_v1, size_v1 = await _write_permanent_glb(
                storage,
                cinema_id="006",
                room_code="c1",
                version_number=1,
                glb_bytes=glb_bytes,
            )
            v1 = await room_svc.create_model_version(
                session,
                room_model_id=m1.id,
                asset_uri=uri_v1,
                asset_file_size_bytes=size_v1,
                asset_sha256=sha_v1,
                coordinate_system=COORD_SYS,
            )

            # Create 20 anchors covering 4 rows x 5 cols
            for r_idx in range(4):
                row_lbl = chr(ord("A") + r_idx)
                for c_idx in range(1, 6):
                    areacode = f"00100{r_idx + 1:02d}{c_idx:02d}"
                    anc = await room_svc.add_seat_anchor(
                        session,
                        model_version_id=v1.id,
                        anchor_key=f"{row_lbl}-{c_idx}",
                        row_label=row_lbl,
                        seat_label=str(c_idx),
                        position_x=float(c_idx),
                        position_y=0.2 * (r_idx + 1),
                        position_z=5.0,
                    )
                    await room_svc.add_seat_mapping(
                        session,
                        model_version_id=v1.id,
                        anchor_id=anc.id,
                        cgv_areacode=areacode,
                        cgv_row_label=row_lbl,
                        cgv_seat_number=str(c_idx),
                    )

            v1 = await room_svc.validate_model_version(session, v1.id)
            await pub_svc.publish_version(
                session,
                room_id=r1.id,
                model_version_id=v1.id,
                published_by="ops",
                publication_reason="Publish for query invariance test",
            )

            # Active mapping
            await RoomMappingRepository().create_mapping(
                session,
                cinema_id="006",
                room_id=r1.id,
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1").normalized_key,
                mapping_type=RoomMappingType.MANUAL_VERIFIED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=1.0,
                verified_by="ops",
                verified_at=datetime.now(timezone.utc),
            )

            await PricingConfigRepository().set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="test",
            )
            await session.commit()

        # Build 2 snapshots: Size 1 (4 seats) and Size 2 (20 seats)
        cgv_adapter = MagicMock()
        cgv_adapter.get_cinema_schedules = AsyncMock(
            return_value=_sample_schedule("006", [(6001, "Cinema 1"), (6002, "Cinema 1")])
        )

        cgv_session_mgr = MagicMock()
        # Session 6001: 2x2 = 4 seats; Session 6002: 4x5 = 20 seats
        cgv_session_mgr.get_seatmap_with_session = AsyncMock(
            side_effect=lambda *args, **kwargs: (
                _generate_seatmap_response(2, 2)
                if kwargs.get("session_id") == "6001" or (len(args) > 1 and args[1] == "6001")
                else _generate_seatmap_response(4, 5)
            )
        )

        snap_svc = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=PricingConfigRepository(),
            snapshot_repo=SnapshotRepository(),
            room_resolution_service=res_svc,
            schedule_bridge=CGVScheduleBridge(
                adapter=cgv_adapter,
                cache=CinemaScheduleCache(max_entries=10, ttl_seconds=60),
            ),
            cgv_room_resolution_service=cgv_res_svc,
        )

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            b1 = await snap_svc.fetch_and_create_snapshot(
                session, cinema_id="006", session_id="6001", show_date="2026-11-23"
            )
            b2 = await snap_svc.fetch_and_create_snapshot(
                session, cinema_id="006", session_id="6002", show_date="2026-11-23"
            )
            await session.commit()
            snap_1_id = b1.source_snapshot_id
            snap_2_id = b2.source_snapshot_id

        # Boot ViewerService
        app_settings = Settings(
            DATABASE_URL=base_settings.DATABASE_URL,
            STORAGE_LOCAL_ROOT=str(storage_root),
            ASSET_CAPABILITY_SECRET=TEST_CAP_SECRET,
            ASSET_CAPABILITY_TTL_SECONDS=3600,
        )
        viewer_service = ViewerService(
            settings=app_settings,
            storage_provider=storage,
        )

        # Count queries for snapshot 1 (4 seats)
        executed_queries_1: list[str] = []

        def _count_queries_1(conn, cursor, statement, parameters, context, executemany):
            stmt = statement.strip().upper()
            if stmt.startswith("SELECT") and "SET SEARCH_PATH" not in stmt:
                executed_queries_1.append(stmt)

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            event.listen(test_mgr.engine.sync_engine, "before_cursor_execute", _count_queries_1)
            try:
                data_1 = await viewer_service.get_viewer_descriptor(session, source_snapshot_id=snap_1_id)
            finally:
                event.remove(test_mgr.engine.sync_engine, "before_cursor_execute", _count_queries_1)

        assert len(data_1.seats) == 4
        assert data_1.fallback.mapped_seat_count == 4
        count_1 = len(executed_queries_1)

        # Count queries for snapshot 2 (20 seats)
        executed_queries_2: list[str] = []

        def _count_queries_2(conn, cursor, statement, parameters, context, executemany):
            stmt = statement.strip().upper()
            if stmt.startswith("SELECT") and "SET SEARCH_PATH" not in stmt:
                executed_queries_2.append(stmt)

        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            event.listen(test_mgr.engine.sync_engine, "before_cursor_execute", _count_queries_2)
            try:
                data_2 = await viewer_service.get_viewer_descriptor(session, source_snapshot_id=snap_2_id)
            finally:
                event.remove(test_mgr.engine.sync_engine, "before_cursor_execute", _count_queries_2)

        assert len(data_2.seats) == 20
        assert data_2.fallback.mapped_seat_count == 20
        count_2 = len(executed_queries_2)

        # Strict Proof of Invariance:
        # Both 4-seat and 20-seat seatmaps execute the EXACT same number of batched SELECT queries!
        assert count_1 == count_2
        assert count_1 <= 9

        # Also verify HTTP endpoint returns Cache-Control: no-store and Referrer-Policy: no-referrer
        app = create_app(app_settings)
        app.state.asset_storage_provider = storage

        async def _override_get_db():
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                yield s

        app.dependency_overrides[get_db] = _override_get_db

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            resp = await client.get(f"/api/v1/seatmap-snapshots/{snap_1_id}/viewer")
            assert resp.status_code == 200
            assert resp.headers.get("cache-control") == "no-store"
            assert resp.headers.get("referrer-policy") == "no-referrer"

    finally:
        async with test_mgr.engine.connect() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.commit()
        await test_mgr.dispose()

