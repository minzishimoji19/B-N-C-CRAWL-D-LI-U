# SPRINT 1B.2.3 — GLB VALIDATOR IMPLEMENTATION REPORT

| Report Metadata | Details |
| :--- | :--- |
| **Document ID** | CGV-3D-SPRINT-1B-2-3-REPORT |
| **Title** | Sprint 1B.2.3 GLB Binary Container & glTF JSON Structural Validator Report |
| **Sprint** | Sprint 1B.2.3 |
| **Status** | COMPLETED — READY FOR ARCHITECTURE REVIEW |
| **Architecture Reference** | [`docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_2_1_ASSET_STORAGE_DESIGN.md) (v1.5) |
| **Alembic Revision** | `0003_create_room_registry_tables` (Unchanged) |
| **Date** | 2026-11-23 |

---

## 1. Files Created and Modified

### Created Files
- [`src/app/validation/__init__.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/validation/__init__.py) — Public exports for the validation subsystem.
- [`src/app/validation/exceptions.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/validation/exceptions.py) — Domain exceptions (`GLBValidationSystemError`, `GLBStreamError`).
- [`src/app/validation/schemas.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/validation/schemas.py) — Strongly typed immutable result structures (`ValidationLevel`, `ValidationIssue`, `GLBValidationResult`).
- [`src/app/validation/glb_validator.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/validation/glb_validator.py) — `GLBValidator` and `_BufferedAsyncReader` streaming parser.
- [`tests/test_glb_validator.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/tests/test_glb_validator.py) — 27 unit, streaming, memory, and storage integration tests.
- [`docs/SPRINT_1B_2_3_GLB_VALIDATOR_IMPLEMENTATION_REPORT.md`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/docs/SPRINT_1B_2_3_GLB_VALIDATOR_IMPLEMENTATION_REPORT.md) — This report.

### Modified Files
- [`src/app/core/config.py`](file:///c:/Users/anhsp/OneDrive/Desktop/ĐẶT%20VÉ%203D/cgv-mcp/src/app/core/config.py) — Added `VALIDATION_MAX_JSON_CHUNK_BYTES` (default 5 MB) with positive-integer validation.

---

## 2. Validation Tiers and Supported Specification Subset

### Tier 1 — GLB 2.0 Binary Container Integrity
- Verifies 12-byte container header: `magic == 0x46546C67` (`"glTF"`), `version == 2`, `declared_length >= 20` and `<= max_file_size_bytes`.
- Verifies strict chunk sequence:
  - **Chunk 0 (Required):** Must be JSON (`0x4E4F534A`), 4-byte aligned (`chunkLength % 4 == 0`), within `declared_length`, and `<= max_json_chunk_bytes`.
  - **Chunk 1 (Optional):** At most one BIN chunk (`0x004E4942`), 4-byte aligned, within `declared_length`.
  - **Strict Rejection:** Rejects wrong chunk order (BIN before JSON), duplicate JSON/BIN chunks, unknown/vendor chunk types, truncated headers/chunks, and trailing bytes.
- Verifies `total_bytes_read == declared_length` exactly.

### Tier 2 — glTF 2.0 JSON Structural Validation
- Decodes Chunk 0 strictly as UTF-8 (`errors="strict"`).
- Parses JSON and requires root to be a JSON object (`dict`).
- Requires `asset` object with `asset.version == "2.0"` parsed semantically as `(major, minor)`.
- If `asset.minVersion` is present, parses semantically (`^([0-9]+)\.([0-9]+)$`) and rejects if `(major, minor) > (2, 0)` (preventing lexicographic bugs such as `"2.10" < "2.9"`).
- Validates structural array/scalar types for the documented glTF subset: `scenes`, `nodes`, `meshes`, `scene`, and `buffers`.
- Validates `buffers[0]` (when no `uri` is present) against the GLB BIN chunk: rejects missing BIN chunk (`GLTF_BIN_CHUNK_MISSING`) or `byteLength > bin_chunk_size_bytes` (`GLTF_BIN_LENGTH_MISMATCH`), and emits a non-fatal warning if excess padding (> 3 bytes) or an unused BIN chunk is detected.

---

## 3. Memory and Streaming Strategy

- **Incremental Binary Reading (`_BufferedAsyncReader`):** Wraps `AssetStorageProvider.open_stream(key)` and handles arbitrary chunk splits (tested down to 3-byte chunks).
- **Bounded Memory Usage:**
  - Only the 12-byte header, 8-byte chunk headers, and Chunk 0 JSON payload (capped at `max_json_chunk_bytes`, default 5 MB) are buffered in memory.
  - The BIN chunk payload is **never buffered** in RAM; `drain_exact()` consumes and counts the BIN chunk bytes incrementally as they arrive.
  - Verified via `tracemalloc`: a 10 MB GLB file streamed with peak traced memory `< 1 MB`.
- **Non-Blocking & Non-Mutating:** All filesystem I/O is delegated to `LocalStorageProvider`'s AnyIO thread-pool stream; source bytes are never modified or promoted during validation.

---

## 4. Security Limitations

- **Not a Full Khronos glTF Validator:** Passing Tier 1 and Tier 2 does **not** guarantee complete glTF semantic validity (e.g., accessor bounds, bufferView offsets, primitive attributes, shader extensions, or texture decoding) and does **not** guarantee successful Three.js/WebGL rendering.
- **Visual & Seat-Anchor Semantics Out of Scope:** Physical room scale, lighting, camera frustums, and seat anchor placement remain out of scope for binary storage validation.
- **JSON Allocation Bound:** JSON memory allocation is bounded by `VALIDATION_MAX_JSON_CHUNK_BYTES` (default 5 MB) prior to decoding/parsing.

---

## 5. Test Commands and Exact Results

### New GLB Validator Tests (`tests/test_glb_validator.py`)
- **Command:** `uv run pytest tests/test_glb_validator.py -v`
- **Result:** **27 passed, 0 failed** in 1.07s.

### Full Regression Suite
- **Command:** `uv run pytest -m "not live"`
- **Result:** **159 passed, 2 skipped, 0 failed** (132 existing tests + 27 new GLB validator tests; 2 live-CGV opt-in tests skipped).

---

## 6. Known Limitations & Scope Boundaries

Per Sprint 1B.2.3 scope:
- `RoomAssetService` orchestration, database row-lock reconciliation, and API upload/delivery endpoints are **not** implemented in this sprint (reserved for Sprints 1B.2.4 and 1B.2.5).
- Sprint 1B.2.2 storage provider code (`src/app/storage/`) was **not** modified.

---

## 7. Database Schema Confirmation

- **No ORM models were modified.**
- **No database schemas or tables were modified.**
- **No Alembic migrations were created or executed** (head remains `0003_create_room_registry_tables`).
