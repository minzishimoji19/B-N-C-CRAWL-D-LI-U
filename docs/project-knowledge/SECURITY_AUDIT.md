# Security Audit

## Verified controls

- Frontend Vite image proxy restricts target hosts to `static-cgv.vncdn.vn` and `www.cgv.vn` (`vite.config.js:13-20,48-88`).
- Backend adds CORS middleware, request IDs, structured exception handlers, and environment-based settings (`_api_ref/src/app/main.py:63-78`, `api/dependencies.py:38-56`).
- Admin API-key comparison uses `hmac.compare_digest` and fails closed when not configured (`_api_ref/src/app/api/dependencies.py:252-278`).
- Asset delivery uses time-limited HMAC capability tokens and range handling (`_api_ref/src/app/assets/capability_token.py`, `api/routes/room_assets.py:301-366`).
- GLB uploads have size/chunk validation configuration and a validator service (`_api_ref/src/app/api/dependencies.py:214-232`).
- Backend documentation strings indicate quote capability tokens, idempotency, and rate limiting; quote creation has an in-process sliding-window limiter (`api/dependencies.py:281-294`).

## Risks with direct evidence

### High: backend launcher embeds machine-specific database credentials

Evidence: `_api_ref/run-backend.ps1:1-3` changes into a path belonging to another Windows user and assigns a full PostgreSQL connection string in the script. Impact: startup fails on this machine and credentials can leak through source/process inspection. Recommendation: load configuration from environment/secret store and resolve paths relative to the script.

### High: default administrative credential in settings

Evidence: `_api_ref/src/app/core/config.py:81` defines a non-empty development admin key default. Impact: if deployed without environment override, administrative endpoints may be protected by a predictable credential. Recommendation: require explicit configuration in non-test environments and fail closed.

### Medium: secret-bearing CGV configuration is required but not operationally documented

Evidence: `_api_ref/.env.example:1-9` requires a signature key and optionally account credentials; no Python dependency/production deployment manifest exists. Impact: secret rotation, deployment reproducibility, and safe runtime setup are not verifiable.

### Medium: customer confirmation is not transactional

Evidence: `src/services/cinemaApi.js:24-26,1736-1761,1803-1810`. Seat realtime API is off, every seat is marked available, and verification immediately returns success. Impact: the UI can show/select a seat that is already sold. The Zalo message explicitly asks KTEA to check availability, so this is a product limitation, not an authorization bypass.

### Medium: broad CORS credentials configuration

Evidence: `_api_ref/src/app/main.py:70-76` enables credentials and all methods/headers while origins are configuration-driven. Impact depends on deployed `CORS_ORIGINS`; production must keep it narrowly scoped.

## Not found / not verified

No evidence was found in the inspected frontend of localStorage token persistence, SQL construction, or HTML injection sinks. CSRF/rate limiting for every future mutating route, production logging redaction, TLS enforcement, and deployed secret values are **NOT VERIFIED**.
