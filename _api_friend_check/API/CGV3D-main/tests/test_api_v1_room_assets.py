"""API-level integration tests for Sprint 1B.2.5 Asset Upload, Inspection & Delivery."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import struct
from uuid import uuid4

from alembic import command
from alembic.config import Config
from httpx import ASGITransport, AsyncClient
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_db
from app.assets import (
    issue_historical_snapshot_asset_token,
    issue_published_asset_token,
    sign_capability_token,
)
from app.core.config import Settings, get_settings
from app.db.models.snapshot import CGVSourceSnapshotRecord
from app.db.session import DatabaseManager
from app.main import create_app
from app.repositories import SnapshotRoomContextRepository
from app.services.publication_service import PublicationService
from app.services.room_service import RoomService
from app.services.rooms.models import (
    MappingConfidence,
    ModelVersionStatus,
    RoomResolutionStatus,
    ScreenType,
    SeatTypeHint,
)
from app.storage import PermanentKey
from app.validation.glb_validator import (
    CHUNK_TYPE_BIN,
    CHUNK_TYPE_JSON,
    GLB_MAGIC,
    GLB_VERSION_2,
)

TEST_ADMIN_KEY = "test-admin-secret-key-1234567890"
TEST_CAP_SECRET = "test-capability-signing-secret-0123456789abcdef"


def _build_valid_glb(tag: str = "v1") -> bytes:
    bin_raw = f"GLB_BIN_PAYLOAD_{tag}_0123456789".encode("utf-8")
    bin_pad = bin_raw + (b"\x00" * ((4 - len(bin_raw) % 4) % 4))
    manifest = {
        "asset": {"version": "2.0", "generator": f"api-test-{tag}"},
        "buffers": [{"byteLength": len(bin_raw)}],
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "Auditorium"}],
    }
    json_raw = json.dumps(manifest).encode("utf-8")
    json_pad = json_raw + (b" " * ((4 - len(json_raw) % 4) % 4))
    body = (
        struct.pack("<II", len(json_pad), CHUNK_TYPE_JSON)
        + json_pad
        + struct.pack("<II", len(bin_pad), CHUNK_TYPE_BIN)
        + bin_pad
    )
    return struct.pack("<III", GLB_MAGIC, GLB_VERSION_2, 12 + len(body)) + body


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


@pytest.fixture
async def api_env(tmp_path: Path):
    """Isolated PostgreSQL schema + temporary storage root + configured FastAPI app."""
    schema_name = f"test_api_asset_{uuid4().hex[:10]}"
    base_settings = get_settings()
    db_mgr = DatabaseManager(base_settings.DATABASE_URL)

    async with db_mgr.session_factory() as admin_session:
        await admin_session.execute(text(f'CREATE SCHEMA "{schema_name}"'))
        await admin_session.commit()

    alembic_dir = tmp_path / "alembic_tmp"
    alembic_dir.mkdir(exist_ok=True)
    cfg = _prepare_alembic_config(alembic_dir, schema_name)
    await asyncio.to_thread(command.upgrade, cfg, "head")

    storage_root = tmp_path / "storage"
    app_settings = Settings(
        APP_ENV="test",
        DATABASE_URL=base_settings.DATABASE_URL,
        STORAGE_LOCAL_ROOT=str(storage_root),
        STORAGE_MAX_ASSET_SIZE_BYTES=1024 * 1024,
        STORAGE_CHUNK_SIZE_BYTES=16 * 1024,
        ADMIN_API_KEY=TEST_ADMIN_KEY,
        ASSET_CAPABILITY_SECRET=TEST_CAP_SECRET,
        ASSET_CAPABILITY_TTL_SECONDS=3600,
    )
    app = create_app(app_settings)

    @asynccontextmanager
    async def _scoped_session() -> AsyncIterator[AsyncSession]:
        async with db_mgr.session_factory() as session:
            await session.execute(text(f'SET search_path TO "{schema_name}"'))
            await session.commit()
            yield session

    async def _override_get_db():
        async with _scoped_session() as session:
            yield session

    app.dependency_overrides[get_db] = _override_get_db

    try:
        yield app, _scoped_session, storage_root, app_settings
    finally:
        async with db_mgr.session_factory() as admin_session:
            await admin_session.execute(
                text(f'DROP SCHEMA IF EXISTS "{schema_name}" CASCADE')
            )
            await admin_session.commit()
        await db_mgr.dispose()


async def _setup_room_model(scoped_session):
    room_svc = RoomService()
    async with scoped_session() as session:
        room = await room_svc.create_room(
            session,
            cinema_id="006",
            room_code="ROOM_A",
            display_name="Room A",
            cgv_room_label="Cinema A",
            screen_type=ScreenType.STANDARD,
            total_physical_seats=50,
        )
        model = await room_svc.create_room_model(
            session, room_id=room.id, name="Twin A"
        )
    return room, model


async def _validate_and_publish(scoped_session, room_id, version_id):
    from uuid import UUID

    ver_uuid = UUID(str(version_id))
    room_svc = RoomService()
    pub_svc = PublicationService()
    async with scoped_session() as session:
        anchor = await room_svc.add_seat_anchor(
            session,
            model_version_id=ver_uuid,
            anchor_key="A1",
            row_label="A",
            seat_label="A1",
            position_x=0.0,
            position_y=1.0,
            position_z=-5.0,
            seat_type_hint=SeatTypeHint.STANDARD,
        )
        await room_svc.add_seat_mapping(
            session,
            model_version_id=ver_uuid,
            anchor_id=anchor.id,
            cgv_areacode="0000000001",
            cgv_row_label="A",
            cgv_seat_number="01",
            mapping_confidence=MappingConfidence.VERIFIED,
        )
        await room_svc.validate_model_version(session, ver_uuid)
        pub = await pub_svc.publish_version(
            session,
            room_id=room_id,
            model_version_id=ver_uuid,
            published_by="admin@test",
            publication_reason="test release",
            validation_summary={"ok": True},
        )
    return pub


@pytest.mark.integration
async def test_admin_upload_auth_validation_size_and_no_auto_publish(api_env) -> None:
    """Admin upload enforces auth, size, GLB validity, and leaves version as DRAFT."""
    app, scoped_session, storage_root, _ = api_env
    room, model = await _setup_room_model(scoped_session)
    upload_url = f"/api/v1/admin/rooms/{room.id}/models/{model.id}/assets"
    glb = _build_valid_glb("upload1")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Unauthorized upload rejected (401)
        r_unauth = await client.post(
            upload_url,
            files={"file": ("room.glb", glb, "model/gltf-binary")},
        )
        assert r_unauth.status_code == 401

        # 2. Invalid extension rejected (422)
        r_ext = await client.post(
            upload_url,
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
            files={"file": ("evil.exe", glb, "model/gltf-binary")},
        )
        assert r_ext.status_code == 422

        # 3. Invalid GLB rejected (422)
        r_bad_glb = await client.post(
            upload_url,
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
            files={"file": ("bad.glb", b"NOT_GLB_DATA_1234567890", "model/gltf-binary")},
        )
        assert r_bad_glb.status_code == 422
        assert r_bad_glb.json()["error"]["code"] == "GLB_VALIDATION_FAILED"

        # 4. Oversized upload rejected (413)
        r_big = await client.post(
            upload_url,
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
            files={"file": ("huge.glb", b"x" * (1024 * 1024 + 100), "model/gltf-binary")},
        )
        assert r_big.status_code == 413
        assert r_big.json()["error"]["code"] == "ASSET_TOO_LARGE"

        # 5. Valid authorized upload succeeds (201) and remains DRAFT (not auto-published)
        r_ok = await client.post(
            upload_url,
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
            files={"file": ("../../ignored_name.glb", glb, "model/gltf-binary")},
        )
        assert r_ok.status_code == 201
        body = r_ok.json()["data"]
        assert body["version_number"] == 1
        assert body["status"] == "DRAFT"
        assert body["asset_sha256"] == hashlib.sha256(glb).hexdigest()
        assert body["asset_file_size_bytes"] == len(glb)
        assert body["validation"]["valid"] is True
        assert str(storage_root) not in json.dumps(body)


@pytest.mark.integration
async def test_admin_auth_fails_closed_when_unconfigured(tmp_path: Path) -> None:
    """When ADMIN_API_KEY is empty, administrative upload fails closed with 503."""
    settings = Settings(
        APP_ENV="test",
        STORAGE_LOCAL_ROOT=str(tmp_path / "s"),
        ADMIN_API_KEY="",
    )
    app = create_app(settings)
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r = await client.post(
            f"/api/v1/admin/rooms/{uuid4()}/models/{uuid4()}/assets",
            files={"file": ("a.glb", b"1234", "model/gltf-binary")},
        )
    assert r.status_code == 503


@pytest.mark.integration
async def test_admin_inspection_metadata_missing_and_mismatch(api_env) -> None:
    """Admin inspection reports valid metadata, missing storage file, and hash mismatch without leaking paths."""
    app, scoped_session, storage_root, _ = api_env
    room, model = await _setup_room_model(scoped_session)
    glb = _build_valid_glb("inspect1")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r_up = await client.post(
            f"/api/v1/admin/rooms/{room.id}/models/{model.id}/assets",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
            files={"file": ("room.glb", glb, "model/gltf-binary")},
        )
        version_id = r_up.json()["data"]["version_id"]

        # Valid inspection
        r_insp = await client.get(
            f"/api/v1/admin/room-model-versions/{version_id}/asset",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
        )
        assert r_insp.status_code == 200
        d = r_insp.json()["data"]
        assert d["exists_in_storage"] is True
        assert d["integrity_matches"] is True
        assert d["current_publication"] is None
        assert str(storage_root) not in json.dumps(d)

        # Corrupt physical file -> integrity_matches becomes False
        perm_file = storage_root / "models" / "006" / "ROOM_A" / "v1" / "model.glb"
        perm_file.write_bytes(b"tampered")
        r_mismatch = await client.get(
            f"/api/v1/admin/room-model-versions/{version_id}/asset",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
        )
        assert r_mismatch.status_code == 200
        assert r_mismatch.json()["data"]["integrity_matches"] is False

        # Delete physical file -> exists_in_storage becomes False
        perm_file.unlink()
        r_missing = await client.get(
            f"/api/v1/admin/room-model-versions/{version_id}/asset",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
        )
        assert r_missing.status_code == 200
        assert r_missing.json()["data"]["exists_in_storage"] is False


@pytest.mark.integration
async def test_delivery_published_tokens_range_and_rejection_cases(api_env) -> None:
    """Published delivery verifies HMAC tokens, rejects DRAFT/tampered/expired/mismatched, supports HTTP Range."""
    app, scoped_session, storage_root, _ = api_env
    room, model = await _setup_room_model(scoped_session)
    glb = _build_valid_glb("deliver1")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        r_up = await client.post(
            f"/api/v1/admin/rooms/{room.id}/models/{model.id}/assets",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
            files={"file": ("room.glb", glb, "model/gltf-binary")},
        )
        version_id = r_up.json()["data"]["version_id"]
        sha = r_up.json()["data"]["asset_sha256"]

        # 1. Forged token for DRAFT version rejected (403)
        draft_tok = sign_capability_token(
            secret=TEST_CAP_SECRET,
            version_id=uuid4() if False else version_id,
            room_id=room.id,
            publication_id=uuid4(),
            asset_sha256=sha,
        )
        r_draft = await client.get(
            f"/api/v1/assets/room-model-versions/{version_id}",
            params={"token": draft_tok},
        )
        assert r_draft.status_code == 403

        # Publish v1
        pub = await _validate_and_publish(scoped_session, room.id, version_id)
        async with scoped_session() as session:
            issued_ver_id, valid_token = await issue_published_asset_token(
                session, room_id=room.id, secret=TEST_CAP_SECRET
            )
        assert str(issued_ver_id) == version_id

        # 2. Valid published delivery (200 OK)
        r_ok = await client.get(
            f"/api/v1/assets/room-model-versions/{version_id}",
            params={"token": valid_token},
        )
        assert r_ok.status_code == 200
        assert r_ok.headers["content-type"] == "model/gltf-binary"
        assert r_ok.headers["accept-ranges"] == "bytes"
        assert r_ok.headers["etag"] == f'"{sha}"'
        assert r_ok.content == glb

        # 3. Valid HTTP Range request (206 Partial Content)
        r_range = await client.get(
            f"/api/v1/assets/room-model-versions/{version_id}",
            params={"token": valid_token},
            headers={"Range": "bytes=0-11"},
        )
        assert r_range.status_code == 206
        assert r_range.headers["content-range"] == f"bytes 0-11/{len(glb)}"
        assert r_range.content == glb[:12]

        # 4. Unsatisfiable Range (416)
        r_416 = await client.get(
            f"/api/v1/assets/room-model-versions/{version_id}",
            params={"token": valid_token},
            headers={"Range": "bytes=999999-"},
        )
        assert r_416.status_code == 416

        # 5. Malformed Range (422)
        r_bad_range = await client.get(
            f"/api/v1/assets/room-model-versions/{version_id}",
            params={"token": valid_token},
            headers={"Range": "bytes=abc-def"},
        )
        assert r_bad_range.status_code == 422

        # 6. Invalid / tampered token (401)
        tampered = valid_token[:-4] + "AAAA"
        r_tamp = await client.get(
            f"/api/v1/assets/room-model-versions/{version_id}",
            params={"token": tampered},
        )
        assert r_tamp.status_code == 401

        # 7. Expired token (401)
        expired_tok = sign_capability_token(
            secret=TEST_CAP_SECRET,
            version_id=version_id,
            room_id=room.id,
            publication_id=pub.id,
            asset_sha256=sha,
            ttl_seconds=10,
            now=datetime.now(timezone.utc) - timedelta(hours=1),
        )
        r_exp = await client.get(
            f"/api/v1/assets/room-model-versions/{version_id}",
            params={"token": expired_tok},
        )
        assert r_exp.status_code == 401

        # 8. Version mismatch in URL vs token (403)
        r_mismatch = await client.get(
            f"/api/v1/assets/room-model-versions/{uuid4()}",
            params={"token": valid_token},
        )
        assert r_mismatch.status_code == 403

        # 9. Missing/quarantined permanent asset returns 404 without leaking path
        storage_provider = app.state.asset_storage_provider
        await storage_provider.quarantine_asset(
            PermanentKey("models/006/ROOM_A/v1/model.glb"), reason="test"
        )
        r_gone = await client.get(
            f"/api/v1/assets/room-model-versions/{version_id}",
            params={"token": valid_token},
        )
        assert r_gone.status_code == 404
        assert str(storage_root) not in r_gone.text


@pytest.mark.integration
async def test_historical_snapshot_resolves_exact_deprecated_version_not_latest(api_env) -> None:
    """Historical snapshot token delivers exact DEPRECATED v1 even after v2 is published."""
    app, scoped_session, _, _ = api_env
    room, model = await _setup_room_model(scoped_session)
    glb_v1 = _build_valid_glb("hist-v1")
    glb_v2 = _build_valid_glb("hist-v2")

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # Upload and publish v1
        r_v1 = await client.post(
            f"/api/v1/admin/rooms/{room.id}/models/{model.id}/assets",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
            files={"file": ("v1.glb", glb_v1, "model/gltf-binary")},
        )
        v1_id = r_v1.json()["data"]["version_id"]
        pub_v1 = await _validate_and_publish(scoped_session, room.id, v1_id)

        # Record a historical source snapshot bound to v1 while pub_v1 is active
        snap_id = uuid4()
        async with scoped_session() as session:
            now_v1 = datetime.now(timezone.utc)
            snap = CGVSourceSnapshotRecord(
                id=snap_id,
                cinema_id="006",
                session_id="SESS_HIST",
                show_date="2026-11-23",
                retrieved_at=now_v1,
                source_payload_json={"seats": []},
                diagnostics_json={},
                created_at=now_v1,
            )
            session.add(snap)
            await session.flush()
            ctx_repo = SnapshotRoomContextRepository()
            await ctx_repo.create_context(
                session,
                source_snapshot_id=snap_id,
                cinema_id="006",
                session_id="SESS_HIST",
                show_date="2026-11-23",
                resolution_status=RoomResolutionStatus.RESOLVED,
                cgv_room_label="Cinema A",
                resolved_room_id=room.id,
                resolved_model_version_id=v1_id,
                publication_id=pub_v1.id,
            )
            await session.commit()

        # Upload & publish v2, then deprecate v1
        r_v2 = await client.post(
            f"/api/v1/admin/rooms/{room.id}/models/{model.id}/assets",
            headers={"X-Admin-Api-Key": TEST_ADMIN_KEY},
            files={"file": ("v2.glb", glb_v2, "model/gltf-binary")},
        )
        v2_id = r_v2.json()["data"]["version_id"]
        await _validate_and_publish(scoped_session, room.id, v2_id)
        async with scoped_session() as session:
            from uuid import UUID

            await RoomService().deprecate_model_version(session, UUID(v1_id))

        # Issue historical snapshot capability token -> must resolve to exact v1 (NOT v2!)
        async with scoped_session() as session:
            hist_ver_id, hist_token = await issue_historical_snapshot_asset_token(
                session, snapshot_id=snap_id, secret=TEST_CAP_SECRET
            )
        assert str(hist_ver_id) == v1_id

        r_hist = await client.get(
            f"/api/v1/assets/room-model-versions/{v1_id}",
            params={"token": hist_token},
        )
        assert r_hist.status_code == 200
        assert r_hist.content == glb_v1
        assert r_hist.content != glb_v2
