# SPRINT 3.3 — TEST REPORT

**Project:** CGV 3D Booking Assistance Platform (`cgv-mcp`)  
**Sprint:** 3.3  
**Date:** 2026-11-27  
**Status:** `ALL TESTS PASSING` (`329 passed, 2 skipped, 0 failed`)

---

## 1. DISTINCTION BETWEEN AUTOMATED TESTS AND RUNTIME VERIFICATION

1. **Automated Unit Tests (`tests/test_sprint3_3_booking_request_unit.py` — 30 tests):**
   Pure domain/unit tests exercising `BookingRequestStateMachineService`, `BookingRequestAuditService`, `BookingRequestIdempotencyService`, `BookingRequestCreateRequest`, Sweet Box pair pricing DTOs, Luhn PAN/CVV detection, PII masking, and 4-stage SLA calculations without HTTP or live network I/O.
2. **Automated PostgreSQL + ASGI Integration & Concurrency Tests (`tests/test_sprint3_3_booking_request_api.py` — 7 comprehensive multi-step workflow suites):**
   Executed against real PostgreSQL (`cgv_booking_dev`) using per-test isolated schemas migrated via Alembic `upgrade head` (`0001` -> `0009`) and `httpx.AsyncClient(transport=ASGITransport(app=app))`, including `asyncio.gather` concurrency races under real PostgreSQL `FOR UPDATE` and `pg_advisory_xact_lock` locks.
3. **Live TCP Runtime Verification (`runtime_verify_sprint3_3.py`):**
   Bound a live `uvicorn.Server` over loopback TCP (`http://127.0.0.1:53472`) and verified actual wire-level HTTP status codes, headers (`X-Request-ID`, `X-Idempotent-Replay`), lifecycle transitions to `FULFILLED`, internal-note shielding, and admin list PII masking.

---

## 2. SPRINT 3.3 TARGETED TEST EXECUTION

### Command
```powershell
cd cgv-mcp; $env:PYTHONPATH="src"; uv run pytest tests/test_sprint3_3_booking_request_unit.py tests/test_sprint3_3_booking_request_api.py -v
```

### Breakdown of Sprint 3.3 Tests (37 Total: 30 Unit + 7 Integration Suites)

| Suite / Test Name | Category | Requirement Coverage | Result |
| :--- | :---: | :--- | :---: |
| `test_immutable_pricing_and_sweetbox_pair_semantics` | Unit | Ordinary & Sweet Box pair immutability, zero division/double-count | PASSED |
| `test_customer_dto_shields_internal_fields` | Unit | Public DTO structural exclusion of internal notes, audit, hashes | PASSED |
| `test_pii_masking_helpers` | Unit | `mask_phone_number` & `mask_email` | PASSED |
| `test_create_request_phone_and_email_validation` | Unit | Vietnamese mobile regex & email validation | PASSED |
| `test_sensitive_card_pan_and_cvv_rejected` | Unit | Luhn card PAN & CVV rejection in notes | PASSED |
| `test_operator_identity_whitelist_validation` | Unit | `X-Operator-Id` regex & `APPROVED_OPERATOR_IDS` check | PASSED |
| `test_all_valid_operator_transitions` | Unit | All 9 valid operator actions & transitions | PASSED |
| `test_invalid_state_transitions_rejected[...]` (13 cases) | Unit | Parametrized illegal forward-skip, backward, and spoofed transitions | PASSED (13/13) |
| `test_terminal_states_permanently_locked[...]` (5 cases) | Unit | All 5 terminal states reject operator & customer mutations | PASSED (5/5) |
| `test_customer_cancellation_guards` | Unit | Pre-payment allowed, `UNDER_VERIFICATION` & post-payment blocked | PASSED |
| `test_payment_and_fulfillment_evidence_guards` | Unit | `CONFIRM_PAYMENT` prerequisite, mandatory evidence, attribution match | PASSED |
| `test_multi_stage_sla_overdue_calculation` | Unit | Claim, Verification, Payment, and Fulfillment SLA overdue flags | PASSED |
| `test_idempotency_canonical_fingerprint_and_key_validation` | Unit | Key-order-independent canonical JSON SHA-256 fingerprinting | PASSED |
| `test_audit_service_and_secret_generation` | Unit | Append-only audit events & constant-time secret verification | PASSED |
| `test_flow_a_complete_fulfillment_workflow` | Integration | Flow A (11 steps): quote -> request -> claim -> start verif -> confirm avail -> request pay -> confirm pay -> fulfill + PII masking | PASSED |
| `test_flow_b_and_c_unavailable_and_price_changed_preserve_immutable_price` | Integration | Flow B (`REJECTED_UNAVAILABLE` + terminal lock) & Flow C (`REJECTED_PRICE_CHANGED` + unchanged agreed price) | PASSED |
| `test_flow_d_customer_cancellation_matrix` | Integration | Flow D: Customer cancel across all states before & after payment confirm | PASSED |
| `test_flow_e_idempotency_replay_mismatch_and_ttl_expiry` | Integration | Flow E: 200 replay, 409 mismatch, ciphertext check, TTL expiry purge, by-quote recovery | PASSED |
| `test_flow_f_security_idor_and_atomic_rollback` | Integration | Flow F: Invalid tokens/keys, unapproved operator, IDOR, operator spoofing, rollback | PASSED |
| `test_all_six_concurrency_races` | Integration | Section 7 Races 1–6 via `asyncio.gather` on live PostgreSQL | PASSED |
| `test_quote_eligibility_edge_cases_and_admin_overdue_filter` | Integration | Missing/DRAFT/CANCELLED/EXPIRED quotes & admin `is_overdue=true` SQL filter | PASSED |

---

## 3. FULL PROJECT REGRESSION SUITE

### Command
```powershell
cd cgv-mcp; $env:PYTHONPATH="src"; uv run pytest
```

### Actual Output
```text
============================= test session starts =============================
platform win32 -- Python 3.13.18, pytest-9.2.0, pluggy-1.7.0
rootdir: C:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp
configfile: pyproject.toml
testpaths: tests
plugins: anyio-4.8.0, asyncio-1.5.0
asyncio: mode=Mode.AUTO, debug=False, asyncio_default_fixture_loop_scope=function, asyncio_default_test_loop_scope=function
collected 331 items

tests\test_api_v1_3d_viewer.py ...                                       [  0%]
tests\test_api_v1_admin_room_mappings.py .                               [  1%]
tests\test_api_v1_catalog_and_snapshots.py .......                       [  3%]
tests\test_api_v1_room_assets.py .....                                   [  4%]
tests\test_asset_storage_local.py ......................                 [ 11%]
tests\test_cgv_integration.py ...........s                               [ 15%]
tests\test_cgv_normalizer.py ..........                                  [ 18%]
tests\test_database.py ........                                          [ 20%]
tests\test_foundation.py ......                                          [ 22%]
tests\test_glb_validator.py ...........................                  [ 30%]
tests\test_historical_asset_authorization_audit.py .                     [ 30%]
tests\test_multi_cinema_verification.py ..................s              [ 36%]
tests\test_pricing_service.py ..............                             [ 40%]
tests\test_provenance_and_timestamps.py ....                             [ 41%]
tests\test_room_asset_service.py ............                            [ 45%]
tests\test_room_label_normalization.py ................................. [ 55%]
...........                                                              [ 58%]
tests\test_room_mapping_schema_and_repository.py .....                   [ 60%]
tests\test_room_registry_schema.py .........                             [ 63%]
tests\test_room_registry_unit.py .................                       [ 68%]
tests\test_room_repositories.py .                                        [ 68%]
tests\test_room_resolution.py ..                                         [ 69%]
tests\test_room_services.py ..                                           [ 69%]
tests\test_room_snapshot_integration.py .                                [ 70%]
tests\test_schedule_bridge_and_cache.py ..............                   [ 74%]
tests\test_snapshot_publication_concurrency.py .                         [ 74%]
tests\test_snapshot_repository.py .                                      [ 74%]
tests\test_snapshot_schedule_integration.py ..                           [ 75%]
tests\test_snapshot_service.py .....                                     [ 77%]
tests\test_sprint2_6_pricing_and_quotes.py .....                         [ 78%]
tests\test_sprint2_7_admin_quotes.py .                                   [ 78%]
tests\test_sprint3_2_booking_request_db.py ..........................    [ 86%]
tests\test_sprint3_3_booking_request_api.py .......                      [ 88%]
tests\test_sprint3_3_booking_request_unit.py ........................... [ 96%]
...                                                                      [ 97%]
tests\test_viewer_audit_and_hardening.py .......                         [100%]

================= 329 passed, 2 skipped, 1 warning in 51.34s ==================
```

Note on skipped tests: Both skipped tests (`test_cgv_integration.py` and `test_multi_cinema_verification.py`) are pre-existing opt-in live upstream CGV read-only smoke tests gated by environment flag. Zero existing tests were weakened or deleted.
