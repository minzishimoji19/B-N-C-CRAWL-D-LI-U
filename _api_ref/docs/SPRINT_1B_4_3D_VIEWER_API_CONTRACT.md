# SPRINT 1B.4 — 3D VIEWER INTEGRATION API CONTRACT

**Project:** CGV 3D Booking Assistance Platform  
**Contract Version:** `1.1` (`schema_version: 1`)  
**Status:** APPROVED & HARDENED  
**Date:** 2026-11-23  
**Primary Endpoint:** `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`

---

## 1. Purpose & Design Principles

This document defines the versioned, frontend-independent HTTP read contract supplying all data required by the future Three.js / React Three Fiber 3D screening room viewer and its 2D fallback renderer.

### Binding Architectural Rules
1. **CGV Remains Inventory Source of Truth:** Actual seat identities, availability, seat types, Sweet Box pairings, and original prices come strictly from the persisted CGV source snapshot. Seat availability is never guaranteed or held by this platform.
2. **Backend Owns All Resolution:** The frontend never infers physical rooms, active model versions, historical publication validity, or seat-to-anchor mappings.
3. **Strict Historical Consistency:** The endpoint loads the exact persisted snapshot, pricing snapshot, and `snapshot_room_contexts` row. It never substitutes the latest snapshot, never re-runs `CGVRoomResolutionService`, never substitutes the current publication, and never calls external CGV APIs.
4. **Graceful 2D Fallback:** Any missing, unpublished, unvalidated, or incomplete 3D state returns HTTP `200 OK` with an explicit `fallback_reason`, `model_available` flag, and the full 2D seatmap + pricing payload so customers can still view seats and pricing.
5. **Capability-Gated Asset Delivery:** GLB binaries are never exposed via public filesystem paths or admin endpoints. When a 3D model is deliverable, the API mints a short-lived HMAC-SHA256 capability URL bound to `(snapshot_id, room_id, version_id, publication_id, asset_sha256)`.
6. **No-Store Caching & Referrer Privacy:** Because viewer payloads contain signed, short-lived asset capability URLs, all viewer responses enforce `Cache-Control: no-store` and `Referrer-Policy: no-referrer`.
7. **Deterministic Ordering:** Response seats, rows, and Sweet Box pairs are returned in strictly deterministic order to prevent client-side hydration mismatches and flickering 3D scene graphs.

---

## 2. Endpoint Specification

### `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer`

- **Authentication:** Public read-only endpoint (no admin API key required; GLB download requires the embedded capability token).
- **Side Effects:** Strictly read-only. Never calls CGV, never mutates DB rows, never holds write locks.
- **Path Parameters:**
  - `snapshot_id` (`UUID`, required): Persisted `CGVSourceSnapshot.id`.
- **Response Headers:**
  - `Cache-Control: no-store`: Prevents browser and proxy caching of time-limited capability tokens and dynamic seat availability.
  - `Referrer-Policy: no-referrer`: Prevents token leaking via HTTP Referer headers during external asset or script loading.
- **Responses:**
  - `200 OK`: `ViewerResponse` envelope (`{ "data": ViewerData, "meta": ResponseMeta }`).
  - `404 Not Found`: `ErrorResponse` with `code = "SNAPSHOT_NOT_FOUND"` when `snapshot_id` or its pricing snapshot does not exist.
  - `422 Unprocessable Content`: `ErrorResponse` with `code = "VALIDATION_ERROR"` when `snapshot_id` is not a valid UUID.
  - `500 Internal Server Error`: `ErrorResponse` with `code = "SNAPSHOT_PERSISTENCE_ERROR"` on unexpected DB failure.

---

## 3. Response Structure (`schema_version = 1`)

```json
{
  "data": {
    "schema_version": 1,
    "snapshot": {
      "snapshot_id": "550e8400-e29b-41d4-a716-446655440000",
      "pricing_snapshot_id": "660e8400-e29b-41d4-a716-446655440001",
      "cinema_id": "006",
      "session_id": "1001",
      "show_date": "2026-11-23",
      "captured_at": "2026-11-23T11:00:00Z",
      "pricing_calculated_at": "2026-11-23T11:00:00Z",
      "pricing_version": 1,
      "pricing_model": "DELTA",
      "currency": "VND",
      "seatmap_source_status": "OK"
    },
    "room_context": {
      "resolution_status": "RESOLVED",
      "resolved_room_id": "770e8400-e29b-41d4-a716-446655440002",
      "room_display_name": "Cinema 1",
      "room_label": "Cinema 1",
      "screen_type": "STANDARD",
      "resolution_warning": null
    },
    "model": {
      "model_available": true,
      "room_model_id": "880e8400-e29b-41d4-a716-446655440003",
      "model_version_id": "990e8400-e29b-41d4-a716-446655440004",
      "publication_id": "aa0e8400-e29b-41d4-a716-446655440005",
      "model_status": "VALIDATED",
      "model_version_number": 1,
      "asset_url": "/api/v1/assets/room-model-versions/990e8400-e29b-41d4-a716-446655440004?token=<hmac-token>",
      "asset_token_expires_at": "2026-11-23T12:00:00Z",
      "asset_sha256": "1111...1111",
      "asset_size_bytes": 2048000,
      "asset_format": "GLB"
    },
    "coordinate_system": {
      "handedness": "RIGHT_HANDED",
      "up_axis": "+Y",
      "forward_axis": "-Z",
      "position_unit": "METERS",
      "rotation_representation": "UNIT_QUATERNION_XYZW",
      "coordinate_space": "MODEL_LOCAL",
      "origin_convention": "SCREEN_BOTTOM_CENTER",
      "stored_metadata": {
        "axes": "Y_UP_RIGHT_HANDED",
        "unit": "METERS",
        "origin": "SCREEN_BOTTOM_CENTER"
      }
    },
    "fallback": {
      "render_mode": "3D",
      "fallback_reason": "NONE",
      "mapping_completeness": "COMPLETE",
      "total_real_seats": 120,
      "mapped_seat_count": 120,
      "unmapped_seat_count": 0
    },
    "seats": [
      {
        "seat_identity": "00100101",
        "identity_source": "AREACODE",
        "cgv_seat_id": "1",
        "area_code": "00100101",
        "row_label": "A",
        "seat_number": "1",
        "column": 1,
        "source_order": 0,
        "seat_type": "STANDARD",
        "availability_status": "AVAILABLE",
        "is_priced": true,
        "is_selectable": true,
        "original_price": 79000,
        "applicable_delta": 10000,
        "selling_price": 89000,
        "currency": "VND",
        "couple_code": null,
        "color_hex": null,
        "mapping_status": "MAPPED",
        "mapping_confidence": "VERIFIED",
        "anchor_id": "bb0e8400-e29b-41d4-a716-446655440006",
        "anchor_key": "A-01",
        "position": { "x": 1.5, "y": 0.2, "z": 5.0 },
        "rotation": { "x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0 }
      }
    ],
    "sweet_box_pairs": [
      {
        "couple_code": "SB-01",
        "seat_ids": ["00100201", "00100202"],
        "seat_identities": ["00100201", "00100202"],
        "original_pair_price": 240000,
        "pair_delta": 40000,
        "selling_pair_price": 280000,
        "currency": "VND",
        "mapped_seat_count": 2,
        "all_seats_mapped": true
      }
    ],
    "rows": []
  },
  "meta": {
    "request_id": "req-123"
  }
}
```

---

## 4. Coordinate System & Transform Validation Contract

All 3D room assets and seat anchors adhere to the glTF 2.0 / Three.js canonical coordinate convention:

| Property | Canonical Value | Notes |
| :--- | :--- | :--- |
| **Handedness** | `RIGHT_HANDED` | Matches glTF 2.0 & Three.js default |
| **Up Axis** | `+Y` | Vertical elevation upward |
| **Forward Axis** | `-Z` | Facing toward the cinema screen |
| **Position Unit** | `METERS` | `position_x`, `position_y`, `position_z` from `room_seat_anchors` |
| **Rotation Representation** | `UNIT_QUATERNION_XYZW` | Normalized `(x, y, z, w)` quaternion (`0.98 <= norm^2 <= 1.02`, identity `(0, 0, 0, 1)`) |
| **Coordinate Space** | `MODEL_LOCAL` | Anchors are expressed in the GLB root node's local space |
| **Origin Convention** | `SCREEN_BOTTOM_CENTER` (default) | Overridden if `RoomModelVersion.coordinate_system.origin` specifies otherwise |

### Coordinate Validation Rules:
1. **Finite Values:** All position components ($x, y, z$) and quaternion components ($x, y, z, w$) must be strictly finite floating point numbers (`math.isfinite()`). Values of `NaN`, `+Infinity`, or `-Infinity` are rejected.
2. **Quaternion Normalization:** Quaternion components must satisfy unit normalization within a 2% numerical tolerance:
   $$0.98 \le x^2 + y^2 + z^2 + w^2 \le 1.02$$
3. **Defensive Rejection:** Any anchor whose transform violates finite bounds or quaternion normalization is defensively rejected at read time: `mapping_status = "UNMAPPED"`, `anchor_id = position = rotation = null`. Corrupted coordinates are never emitted as valid 3D scene transforms.

---

## 5. Seat Identity, Anchor Matching & Selectability Semantics

### 5.1 Stable Seat Identity & Anchor Resolution
1. **Authoritative Matching Attribute:** Seats are matched to `room_seat_mappings` **strictly by `PricedSeat.area_code == RoomSeatMapping.cgv_areacode`** within the exact `resolved_model_version_id`.
2. **CGV Row-Local Seat Number (`cgv_seat_id`):** The upstream `Seat.id` is returned purely for UI display/labels and is **never** used to resolve anchors or disambiguate identical area codes.
3. **Missing `area_code` Handling:**
   - If a real seat has no `area_code` or whitespace-only `area_code`, its `mapping_status` is assigned `INVALID_IDENTITY`.
   - The seat is excluded from 3D anchor mapping (`position = rotation = null`), but remains present in `seats` and `rows` for 2D fallback.
4. **Duplicate `area_code` in Upstream Seatmap:**
   - If multiple seats in the same snapshot share an identical `area_code`, only the first seat encountered claims the anchor mapping.
   - Subsequent duplicate occurrences are flagged as ambiguous: `mapping_status = "UNMAPPED"`, `anchor_id = position = rotation = null`.
   - Both seats are preserved distinctly in `seats` and `rows` for 2D display; neither seat is dropped.
5. **Anchor Inactivity & Cross-Version Guards:**
   - An anchor is accepted only if `anchor.model_version_id == version.id` and `anchor.is_active == true`.
   - Inactive anchors or anchors belonging to another version/room are rejected: `mapping_status = "UNMAPPED"`.
6. **No Duplicate Anchor Assignment:**
   - Each physical anchor in the room may only be claimed by one seat in the snapshot.
   - If multiple mappings attempt to bind to the same `anchor_id`, the first seat claims it, and subsequent seats fall back to `mapping_status = "UNMAPPED"`.

### 5.2 Selectability Semantics (`is_selectable`)
- **Unmapped Real Seats in 2D:** Real seats that are not mapped in 3D (`mapping_status = "UNMAPPED"`) remain `is_selectable = true` if they are available (`availability_status == "AVAILABLE"`) and have valid calculated pricing (`is_priced == true`). Customers can select these seats via the 2D layout grid.
- **Layout Placeholders:** Aisle gaps, stairs, and structural empty spaces (`is_placeholder = true`) are present only in `rows` (2D grid). They have `is_seat = false` and are **never selectable** (`is_selectable = false`). They are never emitted in `seats[]` and never mapped to 3D anchors.
- **Booked / Sold Seats:** Seats with `availability_status != "AVAILABLE"` (e.g. `SOLD`, `RESERVED`) are non-selectable (`is_selectable = false`).
- **Unpriced Seats:** Seats for which no pricing policy delta could be computed are non-selectable (`is_selectable = false`).
- **No Reservation Guarantee:** Selection of a seat in the 3D viewer or 2D grid carries no backend hold, inventory lock, or reservation guarantee. CGV remains the authoritative inventory source of truth.

---

## 6. Sweet Box Couple Pair Semantics

1. **Stable Seat Identities (`seat_identities`):**
   - Each pair in `sweet_box_pairs[]` provides `seat_identities: tuple[str, str]` containing the normalized, stable seat identities (`area_code` values) of the two paired seats.
   - Backward compatibility: `seat_ids` is retained and contains the identical normalized identities.
2. **Exact Price Preservation:**
   - Pair prices (`original_pair_price`, `pair_delta`, `selling_pair_price`) are taken directly from `PricingSnapshot.pricing_result.sweet_box_pairs` without recalculation.
   - Guarantees exact mathematical identity:
     $$\text{selling\_pair\_price} = \text{original\_pair\_price} + \text{pair\_delta}$$
3. **Double Counting Prevention:**
   - Sweet Box pairs represent unified 2-seat couple tickets.
   - The viewer must select both seats as an indivisible unit; individual seats within a Sweet Box pair cannot be purchased separately.
4. **3D Coverage Tracking:**
   - `mapped_seat_count`: Number of seats in the pair with valid 3D anchors ($0, 1, 2$).
   - `all_seats_mapped`: Boolean flag (`true` when `mapped_seat_count == 2`), allowing the 3D viewer to render the full couple bench transform.

---

## 7. Deterministic Traversal Ordering

To ensure client-side rendering stability, test repeatability, and eliminate React Three Fiber scene hydration mismatches:
1. **`seats[]`:** Strictly ordered by `(source_order, row_label, column)`. This preserves the authentic upstream spatial traversal order.
2. **`rows[]`:** Strictly ordered by row index from front row to back row as laid out in `CGVSourceSnapshot.seatmap.rows`.
3. **`sweet_box_pairs[]`:** Strictly ordered by `(couple_code, seat_identities)`.

---

## 8. Fallback States & Render Modes

| `fallback_reason` | `render_mode` | `model_available` | Meaning |
| :--- | :--- | :---: | :--- |
| `NONE` | `3D` | `true` | Room resolved, model validated & historically authorized, asset intact, all real seats mapped. |
| `SEAT_MAPPING_INCOMPLETE` | `3D_PARTIAL` | `true` | 3D model & asset are valid and deliverable, but one or more real seats lack valid 3D anchors. 2D fallback remains available. |
| `ROOM_UNRESOLVED` | `2D_FALLBACK` | `false` | Room context missing or `UNRESOLVED` / `UNREGISTERED`. |
| `ROOM_AMBIGUOUS` | `2D_FALLBACK` | `false` | Room label matched multiple ambiguous rooms. |
| `ROOM_CONFLICT` | `2D_FALLBACK` | `false` | Conflicting room mapping detected. |
| `MODEL_NOT_PUBLISHED` | `2D_FALLBACK` | `false` | Room resolved, but no publication existed at snapshot binding time. |
| `MODEL_NOT_FOUND` | `2D_FALLBACK` | `false` | Referenced room, publication, or model version record missing. |
| `MODEL_NOT_VALIDATED` | `2D_FALLBACK` | `false` | Referenced model version is not `VALIDATED` or `DEPRECATED`. |
| `PUBLICATION_NOT_EFFECTIVE` | `2D_FALLBACK` | `false` | Ownership mismatch, missing `context.created_at`, or `context.created_at` outside `[effective_from, effective_to)`. |
| `ASSET_UNAVAILABLE` | `2D_FALLBACK` | `false` | Physical GLB missing in storage, SHA-256/byte-size mismatch, or capability secret unconfigured. |

---

## 9. Capability Token Lifetime, Security & Logging Redaction

- **TTL & Expiry:** Governed by `Settings.ASSET_CAPABILITY_TTL_SECONDS` (default: `3600` seconds). The response includes `model.asset_token_expires_at` (UTC ISO-8601).
- **Client Token Refresh:** When a token nears expiration, the frontend re-fetches `GET /api/v1/seatmap-snapshots/{snapshot_id}/viewer` to obtain a fresh short-lived capability URL.
- **Log Scrubbing:** All application logging filters automatically redact `?token=...` and `&token=...` query parameters to `token=[REDACTED]`.
- **Cryptographic Binding:** Tokens are bound via HMAC-SHA256 to `(snapshot_id, room_id, version_id, publication_id, asset_sha256)`. They cannot be used to download arbitrary assets.

---

## 10. Privacy & Security Exclusions

The viewer response **never** exposes:
- Internal filesystem paths (`asset_uri` / storage roots)
- Administrative notes (`CGVRoomMapping.notes`, `audit_trail`)
- Unrestricted internal provenance metadata (`metadata_json`)
- Admin API keys, capability secrets, or CGV session tokens
- Internal ORM objects or raw SQL errors
