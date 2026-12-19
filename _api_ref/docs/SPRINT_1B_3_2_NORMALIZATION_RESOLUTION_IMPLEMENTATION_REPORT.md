# SPRINT 1B.3.2 — CGV ROOM LABEL NORMALIZATION ENGINE & RESOLUTION SERVICE IMPLEMENTATION REPORT

**Version:** 1.0  
**Status:** Completed & Verified  
**Date:** 2026-11-23  
**Alembic Head:** `0004_create_cgv_room_mappings_table` (unchanged; zero migrations added)  
**Focused Test Suite:** 46 passed, 0 skipped, 0 failed (3.02s)  
**Full Regression Suite:** 229 collected — 227 passed, 2 skipped, 0 failed (21.40s)  

---

## 1. Executive Summary

Sprint 1B.3.2 delivers the deterministic, Unicode-aware CGV room label normalization engine and the conservative, cinema-scoped physical room resolution service.

Core guarantees established:
- **Deterministic & Idempotent Normalization:** Handles NFKC full-width characters, Unicode casefolding, Vietnamese diacritics, explicit `đ`/`Đ` folding, whitespace collapsing, and ordinary room prefix canonicalization while preserving raw upstream labels verbatim.
- **Identity-Preserving Technical & Unknown Suffixes:** Never strips premium/technical tokens (`IMAX`, `Starium`, `Gold Class`, `Laser`, `Atmos`, `4DX`, `ScreenX`, `Dolby`, `L'amour`, etc.) or unknown suffixes, preventing premium rooms from collapsing into standard rooms.
- **Conservative Multi-Level Resolution:** Strictly cinema-scoped (`cinema_id`), enforcing `CONFLICT` safety checks first, followed by Level 1 (`EXACT_RAW`), Level 2 (`VERIFIED_ALIAS` for explicitly verified `MANUAL_VERIFIED` or verified `ALIAS`), and Level 3 (`NORMALIZED_CANDIDATE` suggestions only — never auto-resolving on normalized key similarity alone).
- **Provenance Preservation:** `SYSTEM_MIGRATED` mappings retain their legacy provenance and capped confidence score, and are never silently upgraded to manually verified status.
- **Zero Side Effects:** No CGV network calls, no database mutations, no independent session creation or commits, and no schema migrations added.

---

## 2. Files Created and Modified

| File | Status | Description |
| :--- | :--- | :--- |
| `src/app/services/rooms/normalization.py` | **Created** | Pure, stateless Unicode normalization engine (`normalize_cgv_room_label`) and immutable `RoomLabelNormalizationResult` model. |
| `src/app/services/rooms/resolution.py` | **Created** | Conservative `CGVRoomResolutionService`, `RoomLabelResolutionOutcome`, `RoomResolutionMatchMethod`, and immutable `CGVRoomResolutionResult`. |
| `src/app/repositories/room_mapping_repository.py` | **Modified** | Added cinema-scoped read methods `find_by_raw_label()` and `find_by_normalized_label()`. |
| `tests/test_room_label_normalization.py` | **Created** | 44 unit tests covering Unicode/Vietnamese folding, NFKC, prefix normalization, technical/unknown suffix preservation, malformed/empty inputs, immutability, and idempotency. |
| `tests/test_room_resolution.py` | **Created** | Comprehensive PostgreSQL integration suite covering all 17 resolution requirements plus database error propagation and zero-network enforcement. |
| `docs/SPRINT_1B_3_2_NORMALIZATION_RESOLUTION_IMPLEMENTATION_REPORT.md` | **Created** | This implementation report. |

---

## 3. Normalization Algorithm and Examples

Implemented in `src/app/services/rooms/normalization.py` via `normalize_cgv_room_label(raw_label: str | None) -> RoomLabelNormalizationResult`:

1. **Null / Type / Control Sanitization:** Safely handles `None`, empty strings, whitespace-only strings, lone UTF-16 surrogates, zero-width formatting characters (`\u200b`–`\u200d`, `\ufeff`, `\u2060`), and ASCII control characters without crashing, recording explicit warning codes.
2. **Unicode NFKC + Whitespace + Casefolding:** Applies `unicodedata.normalize("NFKC", ...)`, trims and collapses consecutive whitespace (including NBSP `\u00a0`, tabs, newlines), and applies `.casefold()`.
3. **Vietnamese Diacritic Folding:** Explicitly replaces Vietnamese `đ` (U+0111) with `d` prior to NFD decomposition and combining-mark (`Mn`) removal.
4. **Conservative Tokenization:** Preserves apostrophe contractions like `L'amour` / `L’Amour` as `lamour`, splits on non-alphanumeric separators, and expands attached ordinary prefixes (`Cinema01` → `cinema`, `01`) without splitting technical identifiers like `4dx` or `screenx`.
5. **Prefix & Room Number Canonicalization:** Leading ordinary room prefixes (`Phòng`, `Phòng số`, `Phòng chiếu`, `Phòng chiếu số`, `Rạp`, `Room`, `Room num`, `Cinema`, `Screen`, `Hall`, `Auditorium`) followed by a positive integer canonicalize to `room-num-<n>`. Supporting `room-num` as an ordinary prefix guarantees strict idempotency when re-normalizing an already normalized key.

### Representative Normalization Examples

| Raw Input | `normalized_key` | `room_number` | `technical_identifiers` |
| :--- | :--- | :---: | :--- |
| `"Phòng 01"` / `"Phòng số 01"` / `"PHÒNG 01"` | `room-num-1` | `1` | `()` |
| `"Room 01"` / `"Cinema 01"` / `"Screen 01"` | `room-num-1` | `1` | `()` |
| `"Ｃｉｎｅｍａ　０１"` (NFKC full-width) | `room-num-1` | `1` | `()` |
| `"Cinema 1 IMAX"` | `room-num-1-imax` | `1` | `("imax",)` |
| `"Room 2 Gold Class"` | `room-num-2-gold-class` | `2` | `("gold-class",)` |
| `"Phòng 01 Atmos"` | `room-num-1-atmos` | `1` | `("atmos",)` |
| `"Cinema 1 Starium Laser"` | `room-num-1-starium-laser` | `1` | `("starium", "laser")` |
| `"Cinema 3 4DX"` | `room-num-3-4dx` | `3` | `("4dx",)` |
| `"Screen 4 ScreenX"` | `room-num-4-screenx` | `4` | `("screenx",)` |
| `"Cinema 1 Platinum"` (unknown suffix) | `room-num-1-platinum` | `1` | `()` |
| `"Độc Quyền đ1"` | `doc-quyen-d1` | `None` | `()` |
| `"   "` / `None` | `""` (`is_valid=False`) | `None` | `()` |

---

## 4. Technical Suffix Preservation Strategy

- **No Destructive Stop-Word Stripping:** The engine intentionally maintains **zero** list of removable trailing words. Every token following the room number is retained in `normalized_key`.
- **Recognized Technical Identifiers:** Multi-word (`gold-class`, `cine-living-room`, `cine-foret`, `cine-suite`, `sweetbox`, `ultra-4dx`, `lamour`) and single-word (`imax`, `starium`, `laser`, `atmos`, `4dx`, `screenx`, `dolby`, `spherex`, `tempur`, `premium`, `onyx`, `velvet`) identifiers are explicitly extracted into `technical_identifiers` and preserved in `normalized_key`.
- **Unknown Suffix Safety:** Any unrecognized suffix (e.g., `Platinum`, `SkyDeck`, `(Đặc Biệt)`) is preserved verbatim in folded token form so unknown physical room variants can never silently collapse into standard rooms.

---

## 5. Resolution Precedence and Outcome Semantics

Implemented in `src/app/services/rooms/resolution.py` via `CGVRoomResolutionService.resolve_room_label(session, *, cinema_id, raw_cgv_room_label)`:

1. **Input Validation & Normalization:** Empty/null `cinema_id` or invalid/empty `raw_cgv_room_label` returns `UNRESOLVED` with `match_method = NONE` and explicit warning codes.
2. **Conflict Guard (Highest Safety Priority):** If any `CONFLICT` mapping in `cinema_id` matches the exact raw label or the normalized key (including legacy `SYSTEM_MIGRATED` rows whose raw label normalizes to the same key), immediately returns `outcome = CONFLICT`, `resolved_room_id = None`, and `candidate_room_ids` populated for administrative review.
3. **Level 1 — Exact Raw Match (`EXACT_RAW`):** Matches `ACTIVE` mappings where `raw_cgv_room_label == raw_label` within `cinema_id`. Verifies the target `CinemaRoom` exists, belongs to `cinema_id`, and `is_active = True`. Multiple active matches return `AMBIGUOUS`.
4. **Level 2 — Explicitly Verified Mapping / Verified Alias (`VERIFIED_ALIAS`):** Matches `ACTIVE` mappings by `normalized_cgv_room_label` ONLY when `mapping_type == MANUAL_VERIFIED` OR (`mapping_type == ALIAS` with non-null `verified_by` and `verified_at`). Unverified aliases, `EXACT_AUTO`, and `SYSTEM_MIGRATED` rows do **not** resolve at Level 2.
5. **Level 3 — Normalized Candidate Lookup (`NORMALIZED_CANDIDATE`):** Searches cinema-scoped `ACTIVE` mappings and active `cinema_rooms` whose normalized keys match. **Never auto-resolves:**
   - $> 1$ distinct candidate room IDs → `AMBIGUOUS`.
   - $1$ candidate room ID → `UNRESOLVED` with `candidate_room_ids = (room_id,)` and warning `UNVERIFIED_NORMALIZED_CANDIDATE`.
   - $0$ candidates → `UNRESOLVED` with `match_method = NONE`.
6. **Non-Active Statuses:** `SUSPENDED` and `DEPRECATED` mappings are never resolved through and emit `SUSPENDED_MAPPING_IGNORED` / `DEPRECATED_MAPPING_IGNORED` warnings when resolution fails.

---

## 6. Confidence Semantics

Confidence scores are bounded by documented provenance ceilings and never exceed the stored `mapping.confidence_score`:

| Match Method | Mapping Provenance | Confidence Ceiling | Notes |
| :--- | :--- | :---: | :--- |
| `EXACT_RAW` | `MANUAL_VERIFIED` | `1.00` | Strongest evidence: exact raw label + human verification. |
| `EXACT_RAW` | Verified `ALIAS` (`verified_by` & `verified_at`) | `0.95` | Exact raw match to explicitly verified alias. |
| `VERIFIED_ALIAS` | `MANUAL_VERIFIED` | `0.95` | Normalized match to explicitly verified manual mapping. |
| `VERIFIED_ALIAS` | Verified `ALIAS` (`verified_by` & `verified_at`) | `0.90` | Normalized match to explicitly verified alias. |
| `EXACT_RAW` | `EXACT_AUTO` | `0.90` | Exact raw match to system-matched active mapping. |
| `EXACT_RAW` | `SYSTEM_MIGRATED` | `0.75` | Preserves legacy migration provenance; emits `SYSTEM_MIGRATED_UNVERIFIED_PROVENANCE`. |
| `EXACT_RAW` | Unverified `ALIAS` | `0.70` | Emits `UNVERIFIED_ALIAS_PROVENANCE`. |
| `NORMALIZED_CANDIDATE` / `NONE` | Unresolved / Ambiguous / Conflict | `0.00` | Insufficient evidence; never manufactures high confidence. |

---

## 7. Repository Integration and Transaction Behavior

Added two cinema-scoped read methods to `RoomMappingRepository` (`src/app/repositories/room_mapping_repository.py`):
- `find_by_raw_label(session, *, cinema_id: str, raw_label: str, status: RoomMappingStatus | None = None) -> list[CGVRoomMapping]`
- `find_by_normalized_label(session, *, cinema_id: str, normalized_label: str, status: RoomMappingStatus | None = None) -> list[CGVRoomMapping]`

Verified invariants:
- Both methods require `cinema_id` and filter strictly by `CGVRoomMappingRecord.cinema_id == cinema_id`.
- Neither method creates sessions, commits transactions, mutates rows, or calls CGV APIs.
- Caller-owned transaction rollback test confirmed uncommitted rows remain invisible after `session.rollback()`.
- Unexpected SQLAlchemy / infrastructure errors (`OperationalError`) propagate cleanly rather than being swallowed into `UNRESOLVED`.

---

## 8. Test Cases and Exact Results

### Focused Sprint 1B.3.2 Test Run
```powershell
uv run pytest tests/test_room_label_normalization.py tests/test_room_resolution.py
```
**Output:**
```
collected 46 items

tests\test_room_label_normalization.py ............................................ [ 95%]
tests\test_room_resolution.py ..                                                    [100%]

============================= 46 passed in 3.02s ==============================
```

Covered scenarios:
- **Normalization (`test_room_label_normalization.py`, 44 tests):** Vietnamese diacritics, `đ`/`Đ`, NFKC full-width characters, mixed case, whitespace collapsing, all ordinary room prefixes (`Phòng 01`, `Phòng số 01`, `Room 01`, `Cinema 01`, `Screen 01`, etc.), `IMAX`, `Starium`, `Gold Class`, `Atmos`, `4DX`, `ScreenX`, `Dolby`, `Laser`, `L'amour`, unknown suffixes (`Platinum`, `SkyDeck`, `(Đặc Biệt)`), empty/null/punctuation/malformed Unicode inputs, determinism, idempotency, and immutability.
- **Resolution (`test_room_resolution.py`, 2 comprehensive tests covering all 17+ scenarios):** Exact raw match, cross-cinema isolation, `MANUAL_VERIFIED`, verified vs unverified `ALIAS`, `SYSTEM_MIGRATED` provenance preservation, unverified normalized candidates staying `UNRESOLVED`, multiple candidates producing `AMBIGUOUS`, `CONFLICT` detection, `SUSPENDED`/`DEPRECATED` non-resolution, inactive target room rejection, unknown suffix & premium room non-collapse, zero DB mutation, caller-owned transaction rollback, zero network call enforcement (`httpx` monkeypatch guard), and `OperationalError` propagation.

---

## 9. Full Regression Results

```powershell
uv run pytest
```

- **Collected:** 229 items
- **Passed:** 227
- **Skipped:** 2 (opt-in live CGV network tests in `test_cgv_integration.py` and `test_multi_cinema_verification.py`)
- **Failed:** 0
- **Runtime:** 21.40s
- **Alembic Current Head:** `0004_create_cgv_room_mappings_table (head)`
- **Database Migrations Added:** None (0)
- **Live CGV Network Calls Made:** None (0)

---

## 10. Known Limitations

1. **SnapshotService Not Yet Bridged:** `SnapshotService` and `POST /api/v1/seatmap-snapshots` still use the existing Sprint 1B.1 `RoomResolutionService` and do not yet invoke schedule lookup or `CGVRoomResolutionService` (deferred to Sprint 1B.3.3).
2. **Legacy Migration Keys:** `SYSTEM_MIGRATED` rows created by migration 0004 store conservative `lower(trim(...))` normalized keys. `CGVRoomResolutionService` bridges these during read-only candidate/conflict lookup via cinema-scoped normalization without mutating the database.
3. **Administrative Verification Endpoints:** Manual approval/conflict resolution HTTP APIs are deferred to Sprint 1B.3.4.

---

## 11. Explicit Sprint Scope Confirmation

> [!IMPORTANT]
> - **Sprint 1B.3.2 is complete and verified.**
> - **Sprint 1B.3.3 (SnapshotService Schedule Bridging & Integration) has NOT been started.**
> - Awaiting architecture review and approval before proceeding to Sprint 1B.3.3.
