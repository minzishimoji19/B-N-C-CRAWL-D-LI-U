# Sprint 1A.8 — Multi-Cinema Live Verification Specification & Guide

## 1. Project Context & Objectives

The **CGV 3D Booking Assistance Platform** is an independent service that consumes read-only public and authenticated data from CGV's mobile API. The platform provides interactive 3D seat selection and booking assistance; it is **NOT** an official CGV application and does not hold seats, create orders, or execute financial transactions.

Sprint 1A.8 introduces a **controlled, reproducible, read-only multi-cinema live verification workflow**. This diagnostic harness validates that:
1. Dynamic catalog retrieval succeeds across all upstream cities and cinemas.
2. Geographically diverse cinema selection functions deterministically.
3. Schedule retrieval and session normalization work reliably across different cinema layouts and programming schedules.
4. Auditorium seat-map retrieval, spatial normalization, and pricing calculations operate correctly across multiple seat configurations (Standard, VIP, Sweet Box).
5. Immutable source and pricing snapshots are safely persisted to PostgreSQL and verified via database readback round-trips.
6. Public REST API endpoints serve consistent, unmutated data without leaking internal tokens or upstream credentials.

---

## 2. Upstream Safety Constraints & Guardrails

To protect upstream CGV infrastructure and adhere to legal and architectural boundaries, the verification runner strictly enforces the following guarantees:

1. **Strictly Read-Only Operations**:
   - **FORBIDDEN ENDPOINTS**: `add_tickets`, `book_order_by_compound`, or any ticket purchase, reservation, seat-holding, order creation, or payment API.
   - The runner executes only `GET /api/cinema/list`, `GET /cinemas/catalog_mobile/siteschedules/id/{id}/date/{date}`, `POST /api/customer/login` (session retrieval only), and `POST /api/ticket/seatmap`.
2. **Pacing and Rate Limiting**:
   - Configurable delay (default: `1.0s`, minimum: `0.0s`) enforced via `asyncio.sleep` between consecutive HTTP requests to avoid upstream rate limits or service degradation.
3. **Global Query Ceiling**:
   - `--max-seatmap-attempts` (default: 10) sets a strict upper bound on the number of seat maps retrieved across all cinemas in a single run.
4. **Per-Cinema Error Isolation**:
   - An HTTP timeout, network error, or schema discrepancy at one cinema is captured, logged, and isolated. It does **not** abort the runner or prevent subsequent cinemas from being inspected.
5. **Zero Credential & Token Leakage**:
   - Recursive deep redaction scrubs all keys matching `password`, `token`, `secret`, `signature`, `key`, `authorization`, `u_token`, `access_token`, and `x-device` from terminal output, logs, and generated JSON reports.

---

## 3. CLI Specification & Options

The verification tool is located at `scripts/verify_multi_cinema.py` and is invoked using the project's `uv` virtual environment:

```bash
uv run python scripts/verify_multi_cinema.py [OPTIONS]
```

### Options Reference

| Option | Type | Default | Description |
|---|---|---|---|
| `--date` | `YYYY-MM-DD` | Today (UTC) | Target show date for schedule and seat-map retrieval. |
| `--max-cinemas` | Integer (`>= 1`) | `5` | Maximum number of cinemas to inspect during the run. |
| `--cinemas` | Comma-separated string | `None` | Explicit cinema IDs to verify (e.g. `'006,014'`). Overrides auto-selection. |
| `--max-seatmap-attempts` | Integer (`>= 1`) | `10` | Global ceiling on seat-map queries across all selected cinemas. |
| `--delay` | Float (`>= 0.0`) | `1.0` | Pacing delay in seconds between upstream HTTP calls. |
| `--dry-run` | Flag | `False` | Catalog-only mode: retrieves catalog and selects cinemas, skipping schedules and seat maps. |
| `--output` | Filepath | `reports/multi_cinema_verification_<timestamp>.json` | Custom output path for the JSON verification report. |
| `--api-base-url` | URL string | `None` | Optional base URL (e.g. `http://localhost:8000`) for read-only REST API endpoint verification. |

### Usage Examples

#### Catalog-Only Dry Run
Inspect the live cinema catalog and review regional distribution without querying showtimes or seat maps:
```powershell
uv run python scripts/verify_multi_cinema.py --dry-run
```

#### Multi-Cinema Verification with Geographic Diversity
Inspect 5 cinemas across distinct regions, fetching up to 5 seat maps with a 1.5-second pacing delay:
```powershell
uv run python scripts/verify_multi_cinema.py --max-cinemas 5 --max-seatmap-attempts 5 --delay 1.5
```

#### Explicit Cinema Verification
Target specific cinema IDs (e.g. `006` in Ho Chi Minh City and `014` in Ba Ria-Vung Tau):
```powershell
uv run python scripts/verify_multi_cinema.py --cinemas "006,014" --max-seatmap-attempts 2
```

#### Local REST API Verification
Verify both upstream data processing and local FastAPI REST endpoints:
```powershell
uv run python scripts/verify_multi_cinema.py --cinemas "006" --api-base-url "http://localhost:8000"
```

---

## 4. Verification Workflow Pipeline

The runner executes an 8-stage verification pipeline:

```
[1. Config & DB Readiness]
          │
          ▼
[2. Catalog Retrieval] ──> GET /api/cinema/list ──> CGVNormalizer.normalize_cinemas()
          │
          ▼
[3. Dynamic Cinema Selection] ──> Regional Diversity Round-Robin OR Explicit Filtering
          │
          ▼
[4. Schedule Retrieval] ──> GET /cinemas/catalog_mobile/siteschedules/id/{id}/date/{DDMMYYYY}
          │                 (Isolated per cinema with pacing delay)
          ▼
[5. Seat-Map & Snapshot] ──> SnapshotService.fetch_and_create_snapshot()
          │                  - Raw seatmap retrieval (POST /api/ticket/seatmap)
          │                  - Pure normalization (CGVNormalizer)
          │                  - Price calculation (PricingService)
          │                  - Atomic DB transaction (SnapshotRepository)
          ▼
[6. Read-Back Validation] ──> SnapshotService.get_snapshot()
          │                  - Assert snapshot_id, pricing_snapshot_id match
          │                  - Assert checksum and seat list equality
          ▼
[7. REST API Verification] ──> Optional read-only checks on local FastAPI GET endpoints
          │
          ▼
[8. Report & Terminal Output] ──> Recursive secret redaction ──> JSON Report & Console Table
```

---

## 5. Diagnostic Metrics & Checks

For each seat map retrieved, the verification runner performs comprehensive diagnostics:

| Metric Category | Diagnostics Evaluated |
|---|---|
| **Layout Integrity** | Total physical slots, active seats (`seat_id` present), placeholder count (gaps and aisles). |
| **Availability Breakdown** | Count of seats by status (`AVAILABLE`, `SOLD`, `UNKNOWN`). |
| **Seat Type Breakdown** | Count of seats by category (`STANDARD`, `VIP`, `SWEET_BOX`, `UNKNOWN`). |
| **Pricing Preservation** | Verified that `selling_price > 0`, applicable delta was applied, and original price was preserved. |
| **Sweet Box Integrity** | Verifies pairs share couple codes, odd/even pairing, `combo == 2`, and per-seat price semantics. |
| **Persistence Round-Trip** | Fetches the snapshot back from PostgreSQL; asserts source ID, pricing ID, and seat layout round-trip identically. |

---

## 6. Report JSON Schema & Interpretation

The generated JSON report adheres to the Sprint 1A.8 Section 11 structure:

```json
{
  "metadata": {
    "generated_at": "2026-11-23T06:53:44.216884+00:00",
    "target_date": "2026-11-23",
    "parameters": {
      "max_cinemas": 5,
      "cinemas_requested": null,
      "max_seatmap_attempts": 10,
      "delay_seconds": 1.0,
      "dry_run": false
    },
    "environment": {
      "python_version": "3.13.18",
      "platform": "win32",
      "app_env": "development"
    }
  },
  "catalog_summary": {
    "total_cinemas_found": 86,
    "total_cities": 33,
    "selected_cinema_ids": ["014", "016", "015", "102", "013"],
    "unmatched_cinema_ids": []
  },
  "cinemas": [
    {
      "cinema_id": "006",
      "cinema_name": "CGV Menas Mall (CGV CT Plaza)",
      "city": "Hồ Chí Minh",
      "status": "SUCCESS",
      "schedule": {
        "sessions_found": 26,
        "movies_count": 7,
        "error": null
      },
      "seatmaps_attempted": 1,
      "seatmaps_succeeded": 1,
      "sessions": [
        {
          "session_id": "15387501",
          "movie_title": "TRẠI GIAM HẠNH PHÚC",
          "show_time": "14:00",
          "status": "SUCCESS",
          "diagnostics": {
            "total_seats": 140,
            "active_seats": 128,
            "placeholder_seats": 12,
            "status_breakdown": { "AVAILABLE": 96, "SOLD": 32 },
            "type_breakdown": { "STANDARD": 80, "VIP": 40, "SWEET_BOX": 8 },
            "pricing_intact": true,
            "sweetbox_count": 8,
            "sweetbox_pairs_valid": true,
            "source_snapshot_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
            "pricing_snapshot_id": "4c2dfb5e-4c8e-5cbe-aced-3c1e8c4eda7e",
            "roundtrip_verified": true
          },
          "error": null
        }
      ],
      "error": null
    }
  ],
  "overall_summary": {
    "status": "SUCCESS",
    "cinemas_tested": 5,
    "cinemas_succeeded": 5,
    "total_schedules_checked": 5,
    "total_seatmaps_attempted": 5,
    "total_seatmaps_succeeded": 5,
    "warnings": [],
    "errors": []
  }
}
```

### Status Classification Rules

- **`SUCCESS`**: All tested cinemas completed schedule retrieval without fatal errors, and all attempted seat maps succeeded.
- **`PARTIAL_SUCCESS`**: At least one cinema or seat map succeeded, but one or more cinemas or sessions encountered an isolated error.
- **`FAILURE`**: Catalog retrieval failed, or all tested cinemas/sessions failed.
- **`NOT_RUN`**: Dry-run mode completed (`--dry-run`), or 0 cinemas were selected.

---

## 7. Operational Troubleshooting & Error Isolation

1. **Unmatched Cinema IDs**:
   - If a requested cinema ID is no longer present in CGV's catalog, the runner flags it under `catalog_summary.unmatched_cinema_ids` and continues verifying the remaining valid IDs.
2. **Missing Operator Credentials**:
   - Public catalog and schedule retrieval require only HMAC signatures and do not require account login.
   - Seat-map retrieval requires an operator account (`CGV_EMAIL` and `CGV_PASSWORD` in `.env`). If credentials are not supplied, the runner isolates the `CGVConfigurationError` to the session record while preserving catalog and schedule findings.
3. **Upstream 500 / Network Timeouts**:
   - Network errors or upstream HTTP 500 responses are automatically retried up to 3 times with jittered exponential backoff. If still failing, the error is isolated to that cinema's `schedule.error` field.
