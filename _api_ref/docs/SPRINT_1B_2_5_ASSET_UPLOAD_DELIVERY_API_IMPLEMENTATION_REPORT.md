# SPRINT 1B.2.5 — ASSET UPLOAD & DELIVERY API IMPLEMENTATION REPORT

| Report Metadata | Details |
| :--- | :--- |
| **Document ID** | CGV-3D-SPRINT-1B-2-5-REPORT |
| **Title** | Sprint 1B.2.5 Asset Upload, Inspection & Delivery API Implementation Report |
| **Sprint** | Sprint 1B.2.5 |
| **Status** | COMPLETED — READY FOR ARCHITECTURE REVIEW |
| **Architecture Reference** | [`docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md) (v1.5) |
| **Alembic Revision** | `0003_create_room_registry_tables` (Unchanged) |
| **Date** | 2026-11-23 |

---

## 1. Files Created and Modified

### Created Files
- [`src/app/assets/capability_token.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/assets/capability_token.py) — HMAC-SHA256 capability token signing and constant-time verification (`sign_capability_token`, `verify_capability_token`, `CapabilityTokenClaims`).
- [`src/app/assets/delivery.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/assets/delivery.py) — Published and historical snapshot delivery authorization (`authorize_asset_delivery`, `issue_published_asset_token`, `issue_historical_snapshot_asset_token`).
- [`src/app/schemas/room_assets.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/schemas/room_assets.py) — HTTP response DTOs for administrative upload and inspection endpoints.
- [`src/app/api/routes/room_assets.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/api/routes/room_assets.py) — FastAPI routes for upload, inspection, and streaming delivery with HTTP Range support.
- [`tests/test_api_v1_room_assets.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/tests/test_api_v1_room_assets.py) — 5 comprehensive FastAPI + PostgreSQL integration test suites.
- [`docs/SPRINT_1B_2_5_ASSET_UPLOAD_DELIVERY_API_IMPLEMENTATION_REPORT.md`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_2_5_ASSET_UPLOAD_DELIVERY_API_IMPLEMENTATION_REPORT.md) — This report.

### Modified Files
- [`src/app/core/config.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/core/config.py) — Added `ADMIN_API_KEY`, `ASSET_CAPABILITY_SECRET`, `ASSET_CAPABILITY_TTL_SECONDS`, `ASSET_CAPABILITY_MAX_TOKEN_LENGTH`, and production startup validation.
- [`cgv-mcp/.env.example`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/.env.example) — Documented admin key and capability secret placeholders (no production secrets committed).
- [`src/app/assets/__init__.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/assets/__init__.py) — Exported capability token and delivery functions/exceptions.
- [`src/app/api/dependencies.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/api/dependencies.py) — Added `get_asset_storage_provider`, `get_room_asset_service`, and fail-closed `verify_admin_api_key`.
- [`src/app/api/errors.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/api/errors.py) — Registered structured, non-leaking HTTP exception handlers for asset validation, storage, token, and delivery errors.
- [`src/app/api/router.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/api/router.py) — Registered `room_assets_router`.
- [`pyproject.toml`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/pyproject.toml) & `uv.lock` — Added `python-multipart` for FastAPI multipart streaming uploads.

---

## 2. Endpoint Definitions & Authorization

| Method & Path | Authorization | Behavior |
| :--- | :--- | :--- |
| `POST /api/v1/admin/rooms/{room_id}/models/{room_model_id}/assets` | `X-Admin-Api-Key` (`verify_admin_api_key`, fail-closed `503` if unconfigured, `401` if invalid) | Streams multipart `.glb` upload in bounded `STORAGE_CHUNK_SIZE_BYTES` chunks to `RoomAssetService.upload_room_model_asset()`. Validates `.glb` extension and media type; never trusts client filename; leaves created version in `DRAFT` status (no auto-publish). Returns `201 Created`. |
| `GET /api/v1/admin/room-model-versions/{version_id}/asset` | `X-Admin-Api-Key` | Inspects DB metadata, physical storage existence, SHA-256/size consistency, stored GLB validation metadata, and active publication association without exposing local filesystem paths or calling CGV. |
| `GET /api/v1/assets/room-model-versions/{version_id}?token=...` | Time-limited HMAC-SHA256 capability token | Streams `model/gltf-binary` from `AssetStorageProvider.open_stream()`. Supports `200 OK` full streaming and `206 Partial Content` / `416 Range Not Satisfiable` single-range HTTP `Range` requests with `ETag`, `Accept-Ranges: bytes`, and `X-Content-Type-Options: nosniff`. |

---

## 3. Capability Token Contract & Historical Asset Resolution

- **Format:** `<base64url(canonical_json_payload)>.<base64url(hmac_sha256_signature)>`
- **Bound Claims:** `sub="asset_delivery"`, `version_id`, `room_id`, `publication_id`, `asset_sha256`, `snapshot_id` (optional), `iat`, `exp`.
- **Verification:** Constant-time comparison (`hmac.compare_digest`), strict length cap (`ASSET_CAPABILITY_MAX_TOKEN_LENGTH=2048`), expiration check, and fail-closed `503` when `ASSET_CAPABILITY_SECRET` is unset. Raw tokens and secrets are never logged.
- **Issuance:** `issue_published_asset_token()` mints tokens strictly for `VALIDATED` + `is_current=True` publications. `issue_historical_snapshot_asset_token()` mints tokens strictly for `RESOLVED` `snapshot_room_contexts` with non-null `publication_id` valid at `snapshot.created_at` (`effective_from <= created_at < effective_to`). No public arbitrary-minting endpoint is exposed.
- **Historical Resolution:** Verified that a historical snapshot bound to `v1` continues resolving and delivering exact `DEPRECATED` `v1` bytes even after `v2` is published as the current version.

---

## 4. Error Mapping Summary

| Domain Exception | HTTP Status | Error Code |
| :--- | :---: | :--- |
| `verify_admin_api_key` unconfigured | `503` | `ADMIN_AUTH_NOT_CONFIGURED` |
| `verify_admin_api_key` invalid/missing | `401` | `ADMIN_UNAUTHORIZED` |
| `APIValidationError` (bad extension, MIME, JSON, Range) | `422` | `UNSUPPORTED_FILE_EXTENSION` / `INVALID_RANGE_HEADER` / etc. |
| `AssetValidationFailedError` | `422` | `GLB_VALIDATION_FAILED` |
| `StorageQuotaExceededError` | `413` | `ASSET_TOO_LARGE` |
| `AssetAlreadyExistsError` | `409` | `ASSET_ALREADY_EXISTS` |
| `AssetDeliveryIntegrityError` | `409` | `ASSET_INTEGRITY_ERROR` |
| `RoomNotFoundError` / `RoomModelNotFoundError` / `ModelVersionNotFoundError` / `AssetDeliveryNotFoundError` | `404` | `RESOURCE_NOT_FOUND` |
| `InvalidCapabilityTokenError` / `ExpiredCapabilityTokenError` | `401` | `CAPABILITY_TOKEN_INVALID` / `CAPABILITY_TOKEN_EXPIRED` |
| `AssetDeliveryForbiddenError` | `403` | `ASSET_DELIVERY_FORBIDDEN` |
| `AssetCommitAmbiguousError` / `StorageIOError` / `RoomPersistenceError` | `503` | `ASSET_COMMIT_AMBIGUOUS` / `ASSET_STORAGE_UNAVAILABLE` / `DATABASE_UNAVAILABLE` |

---

## 5. Test Execution & Exact Results

- **Sprint 1B.2.5 API Tests (`uv run pytest tests/test_api_v1_room_assets.py -v`):** **5 passed, 0 failed** in 4.73s.
- **Full Regression Suite (`uv run pytest -m "not live"`):** **176 passed, 2 skipped, 0 failed** (171 existing tests + 5 new API integration tests; 2 live-CGV opt-in tests skipped).

---

## 6. Known Limitations & Deferred Work

- **Secret Rotation:** Rotating `ASSET_CAPABILITY_SECRET` immediately invalidates previously issued tokens (bounded by `ASSET_CAPABILITY_TTL_SECONDS`); multi-key (`kid`) dual-secret rotation is deferred to production hardening.
- **Snapshot Creation `cgv_room_label`:** Existing Sprint 1A snapshot creation leaves `snapshot_room_contexts` as `UNRESOLVED` if `cgv_room_label` is not supplied by the caller; historical delivery strictly refuses `UNRESOLVED` contexts rather than guessing rooms.
- **Deferred Scope:** S3/CDN delivery, full RBAC/user auth, Blender pipeline, and Three.js frontend rendering remain out of scope for Sprint 1B.2.5.
- **Migration Head:** Unchanged at `0003_create_room_registry_tables`.
