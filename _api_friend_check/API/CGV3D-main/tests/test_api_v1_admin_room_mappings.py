"""PostgreSQL integration, API, and concurrency tests for Sprint 1B.3.4 Admin Room Mapping APIs."""

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

from alembic import command
from alembic.config import Config
import httpx
import pytest
from sqlalchemy import text

from app.api.dependencies import get_db
from app.core.config import Settings, get_settings
from app.db.session import DatabaseManager
from app.exceptions.room_exceptions import RoomMappingConflictError
from app.integrations.cgv.models import CinemaScheduleResponse, SeatMapResponse
from app.integrations.cgv.normalizer import CGVNormalizer
from app.main import create_app
from app.repositories.room_mapping_repository import RoomMappingRepository
from app.services.pricing import PricingConfigRepository, PricingService
from app.services.room_mapping_service import RoomMappingService
from app.services.room_resolution_service import RoomResolutionService
from app.services.room_service import RoomService
from app.services.rooms.models import (
    RoomMappingStatus,
    RoomMappingType,
    RoomResolutionStatus,
    ScreenType,
)
from app.services.rooms.normalization import normalize_cgv_room_label
from app.services.rooms.resolution import CGVRoomResolutionService
from app.services.rooms.schedule_bridge import CGVScheduleBridge, CinemaScheduleCache
from app.services.snapshots import SnapshotRepository, SnapshotService

TEST_ADMIN_KEY = "sprint-1b34-test-admin-secret-key"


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


def _sample_seatmap() -> SeatMapResponse:
    return SeatMapResponse(
        data=[
            {
                "label": "A",
                "seats": [
                    {
                        "id": "1",
                        "areacode": "00100101",
                        "areanumber": "00100101",
                        "seat_type_name": "Standard",
                        "status": "Empty",
                        "price": 79000,
                        "real_price": 79000,
                        "combo": 1,
                        "couple_code": None,
                    }
                ],
            }
        ]
    )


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


@pytest.mark.integration
@pytest.mark.asyncio
async def test_admin_room_mapping_api_full_lifecycle_and_concurrency(
    tmp_path: Path,
) -> None:
    """End-to-end PostgreSQL integration test for all Admin Room Mapping APIs, auth,
    isolation, conflict resolution, status transitions, concurrency, and historical immutability.
    """
    base_settings = get_settings()
    schema_name = "test_admin_map_api_tmp"
    setup_mgr = DatabaseManager(base_settings.DATABASE_URL)

    try:
        async with setup_mgr.engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
            await conn.execute(text(f'CREATE SCHEMA "{schema_name}"'))
    finally:
        await setup_mgr.dispose()

    alembic_cfg = _prepare_alembic_config(tmp_path, schema_name)
    test_mgr = DatabaseManager(base_settings.DATABASE_URL)
    room_svc = RoomService()
    mapping_repo = RoomMappingRepository()

    try:
        await asyncio.to_thread(command.upgrade, alembic_cfg, "head")

        # Seed two cinemas (006 and 014) with active & inactive rooms + a CONFLICT mapping
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            r006_1 = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="c1",
                display_name="Cinema 1",
                cgv_room_label="Cinema 1",
                screen_type=ScreenType.STANDARD,
            )
            r006_2 = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="c2",
                display_name="Cinema 2",
                cgv_room_label="Cinema 2",
                screen_type=ScreenType.IMAX,
            )
            r006_inactive = await room_svc.create_room(
                session,
                cinema_id="006",
                room_code="c3-old",
                display_name="Cinema 3 Old",
                cgv_room_label="Cinema 3 Old",
                screen_type=ScreenType.STANDARD,
                is_active=False,
            )
            r014_1 = await room_svc.create_room(
                session,
                cinema_id="014",
                room_code="c1",
                display_name="Cinema 1 (014)",
                cgv_room_label="Cinema 1",
                screen_type=ScreenType.STANDARD,
            )

            # Seed SYSTEM_MIGRATED mapping on 006/r006_1
            m_sys_migrated = await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=r006_1.id,
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1").normalized_key,
                mapping_type=RoomMappingType.SYSTEM_MIGRATED,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=0.75,
            )
            # Seed CONFLICT mapping on 006
            m_conflict = await mapping_repo.create_mapping(
                session,
                cinema_id="006",
                room_id=r006_1.id,
                raw_cgv_room_label="IMAX 2",
                normalized_cgv_room_label=normalize_cgv_room_label("IMAX 2").normalized_key,
                mapping_type=RoomMappingType.EXACT_AUTO,
                status=RoomMappingStatus.CONFLICT,
                confidence_score=0.5,
            )
            # Seed mapping on 014 to verify cinema isolation
            await mapping_repo.create_mapping(
                session,
                cinema_id="014",
                room_id=r014_1.id,
                raw_cgv_room_label="Cinema 1",
                normalized_cgv_room_label=normalize_cgv_room_label("Cinema 1").normalized_key,
                mapping_type=RoomMappingType.EXACT_AUTO,
                status=RoomMappingStatus.ACTIVE,
                confidence_score=0.90,
            )
            await PricingConfigRepository().set_active_config(
                session,
                standard_delta_vnd=10000,
                vip_delta_vnd=15000,
                sweet_box_delta_vnd=20000,
                description="test pricing",
            )
            await session.commit()

        # Create a historical snapshot using m_sys_migrated BEFORE any admin mutation
        cgv_adapter = MagicMock()
        cgv_adapter.get_cinema_schedules = AsyncMock(
            return_value=_sample_schedule("006", [(7001, "Cinema 1")])
        )
        cgv_session_mgr = MagicMock()
        cgv_session_mgr.get_seatmap_with_session = AsyncMock(return_value=_sample_seatmap())
        snap_svc = SnapshotService(
            session_manager=cgv_session_mgr,
            normalizer=CGVNormalizer(),
            pricing_service=PricingService(),
            pricing_config_repo=PricingConfigRepository(),
            snapshot_repo=SnapshotRepository(),
            room_resolution_service=RoomResolutionService(),
            schedule_bridge=CGVScheduleBridge(
                adapter=cgv_adapter,
                cache=CinemaScheduleCache(max_entries=10, ttl_seconds=60),
            ),
            cgv_room_resolution_service=CGVRoomResolutionService(),
        )
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            hist_bundle = await snap_svc.fetch_and_create_snapshot(
                session, cinema_id="006", session_id="7001", show_date="2026-11-23"
            )
            await session.commit()
        assert hist_bundle.room_context is not None
        assert hist_bundle.room_context.metadata["resolution"]["mapping_type"] == "SYSTEM_MIGRATED"

        # Configure FastAPI test app with isolated DB schema
        app_settings = Settings(
            DATABASE_URL=base_settings.DATABASE_URL,
            ADMIN_API_KEY=TEST_ADMIN_KEY,
        )
        app = create_app(app_settings)

        async def _override_get_db():
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                yield s
                if s.in_transaction():
                    await s.commit()

        app.dependency_overrides[get_db] = _override_get_db
        admin_headers = {"X-Admin-Api-Key": TEST_ADMIN_KEY}

        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # --------------------------------------------------------------
            # 1. Authentication checks (missing & invalid API key -> 401)
            # --------------------------------------------------------------
            r_no_auth = await client.get("/api/v1/admin/cinemas/006/room-mappings")
            assert r_no_auth.status_code == 401

            r_bad_auth = await client.get(
                "/api/v1/admin/cinemas/006/room-mappings",
                headers={"X-Admin-Api-Key": "wrong-key"},
            )
            assert r_bad_auth.status_code == 401

            # --------------------------------------------------------------
            # 2. List mappings with filters & strict cinema isolation
            # --------------------------------------------------------------
            r_list_006 = await client.get(
                "/api/v1/admin/cinemas/006/room-mappings", headers=admin_headers
            )
            assert r_list_006.status_code == 200
            data_006 = r_list_006.json()["data"]
            assert len(data_006) == 2
            assert all(m["cinema_id"] == "006" for m in data_006)

            r_filter_conflict = await client.get(
                "/api/v1/admin/cinemas/006/room-mappings",
                params={"status": "CONFLICT"},
                headers=admin_headers,
            )
            assert r_filter_conflict.status_code == 200
            assert len(r_filter_conflict.json()["data"]) == 1
            assert r_filter_conflict.json()["data"][0]["id"] == str(m_conflict.id)

            r_filter_type = await client.get(
                "/api/v1/admin/cinemas/006/room-mappings",
                params={"mapping_type": "SYSTEM_MIGRATED"},
                headers=admin_headers,
            )
            assert r_filter_type.status_code == 200
            assert len(r_filter_type.json()["data"]) == 1
            assert r_filter_type.json()["data"][0]["id"] == str(m_sys_migrated.id)

            r_search = await client.get(
                "/api/v1/admin/cinemas/006/room-mappings",
                params={"search": "imax"},
                headers=admin_headers,
            )
            assert r_search.status_code == 200
            assert len(r_search.json()["data"]) == 1
            assert r_search.json()["data"][0]["raw_cgv_room_label"] == "IMAX 2"

            # Cinema 014 only sees Cinema 014 mappings
            r_list_014 = await client.get(
                "/api/v1/admin/cinemas/014/room-mappings", headers=admin_headers
            )
            assert r_list_014.status_code == 200
            assert len(r_list_014.json()["data"]) == 1
            assert r_list_014.json()["data"][0]["cinema_id"] == "014"

            # --------------------------------------------------------------
            # 3. Create manual mapping: validation, isolation, unverified vs verified
            # --------------------------------------------------------------
            # Cross-cinema room assignment rejected (422)
            r_cross = await client.post(
                "/api/v1/admin/cinemas/006/room-mappings",
                json={"room_id": str(r014_1.id), "raw_cgv_room_label": "Hall X"},
                headers=admin_headers,
            )
            assert r_cross.status_code == 422

            # Inactive room rejected (422)
            r_inact = await client.post(
                "/api/v1/admin/cinemas/006/room-mappings",
                json={"room_id": str(r006_inactive.id), "raw_cgv_room_label": "Hall Old"},
                headers=admin_headers,
            )
            assert r_inact.status_code == 422

            # Blank label rejected (422)
            r_blank = await client.post(
                "/api/v1/admin/cinemas/006/room-mappings",
                json={"room_id": str(r006_2.id), "raw_cgv_room_label": "   "},
                headers=admin_headers,
            )
            assert r_blank.status_code == 422

            # verify=True without verified_by rejected (422)
            r_no_actor = await client.post(
                "/api/v1/admin/cinemas/006/room-mappings",
                json={
                    "room_id": str(r006_2.id),
                    "raw_cgv_room_label": "Gold Hall",
                    "verify": True,
                },
                headers=admin_headers,
            )
            assert r_no_actor.status_code == 422

            # Create unverified mapping -> ALIAS, NOT MANUAL_VERIFIED
            r_create_unver = await client.post(
                "/api/v1/admin/cinemas/006/room-mappings",
                json={
                    "room_id": str(r006_2.id),
                    "raw_cgv_room_label": "  Phòng Chiếu 2  ",
                    "notes": "Candidate alias",
                },
                headers=admin_headers,
            )
            assert r_create_unver.status_code == 201
            unver_dto = r_create_unver.json()["data"]
            assert unver_dto["mapping_type"] == "ALIAS"
            assert unver_dto["verified_by"] is None
            assert unver_dto["verified_at"] is None
            assert unver_dto["raw_cgv_room_label"] == "  Phòng Chiếu 2  "
            assert (
                unver_dto["normalized_cgv_room_label"]
                == normalize_cgv_room_label("  Phòng Chiếu 2  ").normalized_key
            )

            # Duplicate ACTIVE mapping in same cinema rejected (409)
            r_dup = await client.post(
                "/api/v1/admin/cinemas/006/room-mappings",
                json={
                    "room_id": str(r006_1.id),
                    "raw_cgv_room_label": "PHONG CHIEU 2",
                },
                headers=admin_headers,
            )
            assert r_dup.status_code == 409

            # Create with verify=True + verified_by -> MANUAL_VERIFIED
            r_create_ver = await client.post(
                "/api/v1/admin/cinemas/006/room-mappings",
                json={
                    "room_id": str(r006_2.id),
                    "raw_cgv_room_label": "VIP Screen 2",
                    "verify": True,
                    "verified_by": "ops-lead",
                    "notes": "Confirmed on-site",
                },
                headers=admin_headers,
            )
            assert r_create_ver.status_code == 201
            ver_dto = r_create_ver.json()["data"]
            assert ver_dto["mapping_type"] == "MANUAL_VERIFIED"
            assert ver_dto["verified_by"] == "ops-lead"
            assert ver_dto["verified_at"] is not None
            assert ver_dto["confidence_score"] == 1.0

            # --------------------------------------------------------------
            # 4. Verify existing mapping (SYSTEM_MIGRATED -> MANUAL_VERIFIED)
            # --------------------------------------------------------------
            r_verify = await client.post(
                f"/api/v1/admin/room-mappings/{m_sys_migrated.id}/verify",
                json={"verified_by": "ops-auditor", "notes": "Audited legacy mapping"},
                headers=admin_headers,
            )
            assert r_verify.status_code == 200
            verified_legacy = r_verify.json()["data"]
            assert verified_legacy["mapping_type"] == "MANUAL_VERIFIED"
            assert verified_legacy["verified_by"] == "ops-auditor"
            assert verified_legacy["verified_at"] is not None
            # Original provenance preserved in metadata!
            assert verified_legacy["metadata"]["original_mapping_type"] == "SYSTEM_MIGRATED"
            assert verified_legacy["metadata"]["audit_trail"][-1]["action"] == "VERIFY"

            # Cannot verify a CONFLICT mapping directly (409)
            r_ver_conf = await client.post(
                f"/api/v1/admin/room-mappings/{m_conflict.id}/verify",
                json={"verified_by": "ops-auditor"},
                headers=admin_headers,
            )
            assert r_ver_conf.status_code == 409

            # --------------------------------------------------------------
            # 5. Conflict resolution
            # --------------------------------------------------------------
            # SELECT_ROOM without target_room_id rejected (422)
            r_res_no_room = await client.post(
                f"/api/v1/admin/room-mappings/{m_conflict.id}/resolve-conflict",
                json={"action": "SELECT_ROOM", "resolved_by": "ops-lead"},
                headers=admin_headers,
            )
            assert r_res_no_room.status_code == 422

            # SELECT_ROOM with cross-cinema room rejected (422)
            r_res_cross = await client.post(
                f"/api/v1/admin/room-mappings/{m_conflict.id}/resolve-conflict",
                json={
                    "action": "SELECT_ROOM",
                    "resolved_by": "ops-lead",
                    "target_room_id": str(r014_1.id),
                },
                headers=admin_headers,
            )
            assert r_res_cross.status_code == 422

            # Valid SELECT_ROOM resolves conflict to r006_2
            r_res_ok = await client.post(
                f"/api/v1/admin/room-mappings/{m_conflict.id}/resolve-conflict",
                json={
                    "action": "SELECT_ROOM",
                    "resolved_by": "ops-lead",
                    "target_room_id": str(r006_2.id),
                    "notes": "Confirmed IMAX 2 is room c2",
                },
                headers=admin_headers,
            )
            assert r_res_ok.status_code == 200
            resolved_dto = r_res_ok.json()["data"]
            assert resolved_dto["status"] == "ACTIVE"
            assert resolved_dto["room_id"] == str(r006_2.id)
            assert resolved_dto["mapping_type"] == "MANUAL_VERIFIED"
            assert resolved_dto["verified_by"] == "ops-lead"
            assert resolved_dto["metadata"]["audit_trail"][-1]["decision"] == "SELECT_ROOM"

            # Re-resolving an already ACTIVE mapping rejected (409)
            r_res_again = await client.post(
                f"/api/v1/admin/room-mappings/{m_conflict.id}/resolve-conflict",
                json={"action": "DEPRECATE", "resolved_by": "ops-lead"},
                headers=admin_headers,
            )
            assert r_res_again.status_code == 409

            # --------------------------------------------------------------
            # 6. Status transitions: SUSPEND -> REACTIVATE -> DEPRECATE -> (terminal)
            # --------------------------------------------------------------
            alias_id = unver_dto["id"]
            r_susp = await client.post(
                f"/api/v1/admin/room-mappings/{alias_id}/status",
                json={"status": "SUSPENDED", "changed_by": "ops1", "notes": "Maintenance"},
                headers=admin_headers,
            )
            assert r_susp.status_code == 200
            assert r_susp.json()["data"]["status"] == "SUSPENDED"

            # Safe reactivation succeeds when no other ACTIVE mapping conflicts
            r_react = await client.post(
                f"/api/v1/admin/room-mappings/{alias_id}/status",
                json={"status": "ACTIVE", "changed_by": "ops1", "notes": "Back online"},
                headers=admin_headers,
            )
            assert r_react.status_code == 200
            assert r_react.json()["data"]["status"] == "ACTIVE"

            # Deprecate -> terminal state
            r_dep = await client.post(
                f"/api/v1/admin/room-mappings/{alias_id}/status",
                json={"status": "DEPRECATED", "changed_by": "ops1", "notes": "Retired"},
                headers=admin_headers,
            )
            assert r_dep.status_code == 200
            assert r_dep.json()["data"]["status"] == "DEPRECATED"

            # Reactivating a DEPRECATED mapping MUST be rejected (409)
            r_dep_react = await client.post(
                f"/api/v1/admin/room-mappings/{alias_id}/status",
                json={"status": "ACTIVE", "changed_by": "ops1"},
                headers=admin_headers,
            )
            assert r_dep_react.status_code == 409

        # ------------------------------------------------------------------
        # 7. Concurrent duplicate creation safety (PostgreSQL row lock + unique index)
        # ------------------------------------------------------------------
        svc = RoomMappingService()

        async def _concurrent_create(room_target, actor: str) -> str:
            async with test_mgr.session_factory() as s:
                await s.execute(text(f'SET search_path TO "{schema_name}"'))
                try:
                    await svc.create_manual_mapping(
                        s,
                        cinema_id="006",
                        room_id=room_target.id,
                        raw_cgv_room_label="Concurrent Room 9",
                        verify=True,
                        verified_by=actor,
                    )
                    await s.commit()
                    return "created"
                except RoomMappingConflictError:
                    await s.rollback()
                    return "conflict"

        c_res_1, c_res_2 = await asyncio.gather(
            _concurrent_create(r006_1, "adminA"),
            _concurrent_create(r006_2, "adminB"),
        )
        assert sorted([c_res_1, c_res_2]) == ["conflict", "created"]

        # ------------------------------------------------------------------
        # 8. Historical snapshot context & provenance MUST remain completely unchanged!
        # ------------------------------------------------------------------
        async with test_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            reloaded = await snap_svc.get_snapshot(
                session, source_snapshot_id=hist_bundle.source_snapshot_id
            )
            assert reloaded.room_context is not None
            assert reloaded.room_context.resolution_status == RoomResolutionStatus.RESOLVED
            assert reloaded.room_context.resolved_room_id == r006_1.id
            # Even though m_sys_migrated was later promoted to MANUAL_VERIFIED,
            # the historical snapshot STILL records SYSTEM_MIGRATED provenance!
            assert reloaded.room_context.metadata["resolution"]["mapping_type"] == "SYSTEM_MIGRATED"
            assert reloaded.room_context.metadata["resolution"]["confidence_score"] == 0.75

    finally:
        await test_mgr.dispose()
        cleanup_mgr = DatabaseManager(base_settings.DATABASE_URL)
        try:
            async with cleanup_mgr.engine.begin() as conn:
                await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE'))
        finally:
            await cleanup_mgr.dispose()
