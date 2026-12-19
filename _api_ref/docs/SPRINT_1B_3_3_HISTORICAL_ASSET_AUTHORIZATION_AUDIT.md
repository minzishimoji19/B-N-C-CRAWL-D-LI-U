# SPRINT 1B.3.3 — HISTORICAL ASSET AUTHORIZATION TIMESTAMP AUDIT REPORT

**Project:** CGV 3D Booking Assistance Platform  
**Subsystem:** Asset Delivery & Historical Snapshot Authorization (`src/app/assets/delivery.py`)  
**Audit Target:** Concurrency Timestamp Skew Tolerance & Historical Authorization Invariants  
**Date:** 2026-11-23  
**Status:** COMPLETE & VERIFIED  
**Test Suite Status:** 245 passed, 2 skipped (100% pass rate)

---

## 1. Executive Summary

During the initial publication concurrency hardening of Sprint 1B.3.3, a $\pm 5$-second time tolerance was temporarily introduced in `issue_historical_snapshot_asset_token()` (`src/app/assets/delivery.py`) to absorb timestamp discrepancies observed during concurrent publication transitions.

This audit conducted a rigorous, narrowly scoped security, consistency, and temporal semantics review of that tolerance.

### Key Conclusions:
1. **The 5-Second Tolerance Was Flawed & Unsafe:** Expanding publication boundaries by $\pm 5$ seconds creates a 10-second ambiguity window across adjacent publication transitions ($P_1 \rightarrow P_2$). It allows snapshots created up to 5 seconds after a publication's retirement to authorize an expired version, and allows snapshots created before a version's activation to access an unreleased version.
2. **Root Cause Identified:** The original implementation in Sprint 1B.2.5 compared `publication.effective_from` against `source_snapshot.created_at`. `source_snapshot.created_at` is stamped **before** acquiring the physical room lock (`cinema_rooms`). When a publication transition occurs concurrently, a snapshot transaction legitimately blocks on the room lock until the new publication commits. When it unblocks, it legitimately binds the newly activated publication. However, because its `source_snapshot.created_at` was stamped prior to the lock acquisition, comparing `publication.effective_from > source_snapshot.created_at` produced a false-positive rejection.
3. **Smallest Deterministic Correction Implemented:** The authoritative timestamp representing when a historical publication was resolved and bound is `SnapshotRoomContextRecord.created_at`, which is stamped **after** the parent room lock (`SELECT ... FOR SHARE`) is acquired and **after** `PublicationRepository.get_current_for_room()` is evaluated.
4. **Tolerance Eliminated:** By evaluating `publication.effective_from <= context.created_at` and `(publication.effective_to IS NULL OR context.created_at < publication.effective_to)`, the 5-second tolerance has been **completely eliminated**. Historical authorization is now strictly deterministic with mathematical half-open interval semantics $[effective\_from, effective\_to)$ and zero overlap between adjacent publications.

---

## 2. Answers to Specific Audit Questions

### 1. What exact timestamp determines whether a publication was valid for a historical snapshot?
The authoritative timestamp is **`SnapshotRoomContextRecord.created_at`**.  
This timestamp marks the exact moment when the ACID database transaction acquired the shared lock on `cinema_rooms`, evaluated `get_current_for_room()`, and permanently persisted the foreign key binding (`resolved_room_id`, `resolved_model_version_id`, `publication_id`).

### 2. Is that timestamp `source_snapshot.created_at` or `snapshot_room_context.created_at`?
It is **`snapshot_room_context.created_at`**.  
`source_snapshot.created_at` records when the upstream CGV seatmap was captured and normalized, which occurs prior to entering room resolution or acquiring database locks. Using `source_snapshot.created_at` creates an artificial mismatch whenever snapshot persistence is delayed by concurrency locking or preceding transaction work.

### 3. Is the timestamp assigned before or after acquiring the parent room lock?
- `source_snapshot.created_at` is assigned **BEFORE** acquiring the parent room lock.
- `snapshot_room_context.created_at` is assigned **AFTER** acquiring the parent room lock (`SELECT ... FOR SHARE` on `cinema_rooms`).

### 4. Can a snapshot bind Version 2 even though its source seatmap was fetched before Version 2 became effective?
**YES.** This is the expected and documented behavior under PostgreSQL concurrency.  
If the seatmap was fetched over the network at $T_0$, but an administrator committed a publication upgrade to Version 2 at $T_1$ while the snapshot was queued on the room lock, the snapshot unblocks at $T_1$, queries current publications, and correctly binds Version 2 at $T_2$ ($T_2 > T_1$). The snapshot records the physical room geometry that is authoritative when the snapshot transaction binds the room.

### 5. Does the 5-second tolerance allow authorization of a publication outside its actual effective interval?
**YES.**  
Under a $\pm 5$-second tolerance:
$$\text{allowed interval} = [effective\_from - 5\text{s}, \; effective\_to + 5\text{s})$$
If publication $P_1$ retired at 12:00:00, a snapshot context created at 12:00:04 would be authorized for $P_1$ despite $P_1$ having expired 4 seconds earlier. Similarly, at 11:59:56, a context could be authorized for $P_2$ four seconds before $P_2$ was published.

### 6. Can the tolerance authorize an expired publication or reject a legitimate historical snapshot?
- **Authorize an expired publication:** YES, for any context stamped within 5 seconds after `effective_to`.
- **Reject a legitimate historical snapshot:** YES. If high transaction volume or lock contention delays a transaction such that lock wait time exceeds 5 seconds, an arbitrary 5-second tolerance would still reject a legitimate snapshot.

### 7. Is the tolerance symmetric or one-directional?
The previous tolerance was **symmetric**: it subtracted 5 seconds from `effective_from` and added 5 seconds to `effective_to`. This created a 10-second window across every publication boundary where two adjacent publications simultaneously passed temporal validation.

### 8. Does the authorization logic correctly handle adjacent publication intervals?
When version $v_{n+1}$ is published, `PublicationService.publish_version()` executes:
```python
now = datetime.now(timezone.utc)
await self._pub_repo.expire_current_for_room(session, room_id, effective_to=now)
await self._pub_repo.create_publication(..., effective_from=now, is_current=True)
```
The database establishes adjacent intervals:
- $P_n$: $[effective\_from_n, \; now)$
- $P_{n+1}$: $[now, \; \infty)$

With the 5-second tolerance, these intervals overlapped by 10 seconds.  
With the **corrected deterministic logic** (using `context.created_at` with strict comparison), the boundary is partitioned into disjoint half-open intervals:
$$\text{Valid if } publication.effective\_from \le context.created\_at < publication.effective\_to$$
At the exact boundary instant $t = now$:
- $P_n$ is **invalid** ($context.created\_at \ge effective\_to$).
- $P_{n+1}$ is **valid** ($context.created\_at \ge effective\_from$).
Zero overlap exists.

---

## 3. Timestamp Semantics & Transaction Sequence

The sequence diagram below illustrates the exact order of operations and timestamp assignments during snapshot creation:

```
SnapshotService                        PostgreSQL DB (cinema_rooms)               PublicationService
      |                                              |                                    |
      | 1. Fetch CGV schedule & seatmap (HTTP)       |                                    |
      | 2. source_snapshot.created_at = T_src        |                                    |
      |    (INSERT cgv_source_snapshots)             |                                    |
      |                                              | 3. publish_version(v2)             |
      |                                              |    SELECT ... FOR UPDATE           |
      |                                              |    P1.effective_to = T_pub         |
      |                                              |    P2.effective_from = T_pub       |
      | 4. Attempt SELECT ... FOR SHARE on Room      |                                    |
      |    >>> BLOCKS WAITING FOR LOCK >>>           |                                    |
      |                                              | 5. COMMIT P2 (releases lock)       |
      | 6. Acquires lock (unblocks)                  |                                    |
      | 7. SELECT get_current_for_room() -> P2       |                                    |
      | 8. context.created_at = T_ctx (T_ctx >= T_pub)                                   |
      |    (INSERT snapshot_room_contexts)           |                                    |
      | 9. COMMIT                                    |                                    |
```

### Analysis of Timestamps:
- $T_{src} < T_{pub} \le T_{ctx}$
- If evaluated against $T_{src}$ (`source_snapshot.created_at`): $T_{src} < P_2.effective\_from$, causing an incorrect failure.
- If evaluated against $T_{ctx}$ (`snapshot_room_context.created_at`): $P_2.effective\_from \le T_{ctx}$, correctly reflecting that $P_2$ was active when the room binding was established.

---

## 4. Implemented Correction in `src/app/assets/delivery.py`

The 5-second skew tolerance has been completely removed. The authorization validation in `issue_historical_snapshot_asset_token()` now strictly enforces:

```python
# Exact historical binding integrity checks
if (
    context.resolved_room_id != version.room_id
    or publication.room_id != version.room_id
    or publication.model_version_id != version.id
):
    raise AssetDeliveryForbiddenError(
        "Historical snapshot publication/room binding is inconsistent."
    )

# Authoritative timestamp is context.created_at (post-lock binding timestamp)
# falling back to snapshot.created_at if context.created_at is absent.
effective_ts = context.created_at if context.created_at is not None else snapshot.created_at

# Strict half-open interval validation: [effective_from, effective_to)
# effective_to is an EXCLUSIVE upper boundary.
if publication.effective_from > effective_ts or (
    publication.effective_to is not None
    and effective_ts >= publication.effective_to
):
    raise AssetDeliveryForbiddenError(
        "Historical publication was not effective at snapshot creation time."
    )
```

### Invariants Maintained:
1. **Cryptographic Capability Token:** HMAC-SHA256 tokens remain bound to `snapshot_id`, `room_id`, `version_id`, and `asset_sha256`.
2. **Relational Constraints:** Multi-table join strictly requires `context.publication_id == publication.id`, `context.resolved_model_version_id == version.id`, and `context.resolution_status == 'RESOLVED'`.
3. **Mathematical Boundary Guarantee:** Half-open interval semantics eliminate temporal ambiguity across publication transitions.
4. **Zero Schema Mutations:** Operates cleanly on the existing schema without requiring any Alembic migration.

---

## 5. Verification & Test Evidence

A dedicated, deterministic PostgreSQL integration test suite was created in:  
`tests/test_historical_asset_authorization_audit.py`

### Scenarios Verified:
1. **Snapshot Immediately Before Publication Transition:**
   - Snapshot $S_1$ created while $P_1$ is current.
   - Transition to $P_2$ occurs ($P_1.effective\_to = P_2.effective\_from = T_{trans}$).
   - $S_1$ successfully authorizes a delivery token for $v_1$.
2. **Snapshot Immediately After Publication Transition:**
   - Snapshot $S_2$ created after transition.
   - $S_2$ successfully authorizes a delivery token for $v_2$.
3. **Adjacent Publication Interval Boundary Semantics:**
   - Context artificially set with $created\_at = T_{trans}$.
   - Evaluated against $P_1$: correctly **rejected** with `AssetDeliveryForbiddenError` because $created\_at \ge P_1.effective\_to$ (exclusive upper bound).
   - Confirms zero interval overlap at publication retirement boundaries.
4. **Rejection of Premature Publication Binding:**
   - Context pointing to $P_2$ with $created\_at < P_2.effective\_from$: correctly **rejected** with `AssetDeliveryForbiddenError`.
5. **Full Concurrency Test Suite:**
   - `tests/test_snapshot_publication_concurrency.py` verified that 3 concurrent snapshot workers serialize cleanly with publication transitions without any time tolerance.

### Pytest Execution Summary:
```
============================= test session starts =============================
platform win32 -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.8.0, asyncio-1.5.0
collected 247 items

tests\test_api_v1_catalog_and_snapshots.py .......                       [  2%]
tests\test_api_v1_room_assets.py .....                                   [  4%]
tests\test_asset_storage_local.py ......................                 [ 13%]
tests\test_cgv_integration.py ...........s                               [ 18%]
tests\test_cgv_normalizer.py ..........                                  [ 22%]
tests\test_database.py ........                                          [ 25%]
tests\test_foundation.py ......                                          [ 28%]
tests\test_glb_validator.py ...........................                  [ 39%]
tests\test_historical_asset_authorization_audit.py .                     [ 39%]
tests\test_multi_cinema_verification.py ..................s              [ 47%]
tests\test_pricing_service.py ..............                             [ 53%]
tests\test_room_asset_service.py ............                            [ 57%]
tests\test_room_label_normalization.py ................................. [ 71%]
...........                                                              [ 75%]
tests\test_room_mapping_schema_and_repository.py .....                   [ 77%]
tests\test_room_registry_schema.py .........                             [ 81%]
tests\test_room_registry_unit.py .................                       [ 88%]
tests\test_room_repositories.py .                                        [ 88%]
tests\test_room_resolution.py ..                                         [ 89%]
tests\test_room_services.py ..                                           [ 90%]
tests\test_room_snapshot_integration.py .                                [ 90%]
tests\test_schedule_bridge_and_cache.py ..............                   [ 96%]
tests\test_snapshot_publication_concurrency.py .                         [ 96%]
tests\test_snapshot_repository.py .                                      [ 97%]
tests\test_snapshot_schedule_integration.py ..                           [ 97%]
tests\test_snapshot_service.py .....                                     [100%]

================= 245 passed, 2 skipped, 1 warning in 20.39s ==================
```

---

## 6. Remaining Limitations & Architectural Observations

1. **System Clock Monotonicity:**  
   The implementation relies on UTC system clock monotonicity across application and database nodes. In multi-host distributed deployments, NTP time synchronization must be maintained to prevent node-level clock drift from affecting timestamp comparisons.
2. **Schema Provenance Audit Gap (Sprint 1B.3.4):**  
   As documented in the Post-Implementation Architecture Audit, `snapshot_room_contexts` does not currently store `mapping_type` (`SYSTEM_MIGRATED` vs `MANUAL_VERIFIED`) or `confidence_score`. Adding `metadata_json: JSONB` in Sprint 1B.3.4 will complete full end-to-end historical resolution auditing.
