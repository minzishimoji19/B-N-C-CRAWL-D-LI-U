# CGV ENVIRONMENT & CONFIGURATION PROPAGATION AUDIT

**Project:** CGV 3D Booking Assistance Platform  
**Document:** Step 1 & Step 2 Environment Loading & Configuration Audit  
**Date:** 2026-12-01  
**Status:** AUDITED — ENVIRONMENT LOADING & PROPAGATION 100% VALID  

---

## 1. ENVIRONMENT CONFIGURATION SCOPE

This audit verifies whether the environment variables and credentials configured in `.env` are loaded and propagated with integrity to the CGV authentication adapter.

> [!IMPORTANT]
> In accordance with security guidelines, this report audits variable presence, lengths, and propagation without exposing plaintext credential values.

---

## 2. FILE LOCATION & WORKING DIRECTORY AUDIT

| Item | Expected Path | Verified Path | Status |
|---|---|---|:---:|
| **Primary Project Root** | `c:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D` | `c:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D` | MATCH |
| **Backend Service Directory** | `c:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp` | `c:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp` | MATCH |
| **Active `.env` File** | `cgv-mcp/.env` | `c:\Users\anhsp\OneDrive\Desktop\ĐẶT VÉ 3D\cgv-mcp\.env` | MATCH |
| **Root `.env` File** | None | Absent (`Test-Path: False`) | OK |

---

## 3. VARIABLE PRESENCE & HYGIENE AUDIT

Direct parsing of `cgv-mcp/.env` via `dotenv_values`:

| Variable Name | Present | Length | Is Empty | Leading Whitespace | Trailing Whitespace | Surrounding Quotes |
|---|:---:|:---:|:---:|:---:|:---:|:---:|
| `CGV_BASE_API_URL` | YES | 21 | NO | NO | NO | NO |
| `CGV_USER_AGENT` | YES | 51 | NO | NO | NO | NO |
| `CGV_X_DEVICE` | YES | 11 | NO | NO | NO | NO |
| `CGV_SIGNATURE_SECRET_KEY` | YES | 28 | NO | NO | NO | NO |
| `CGV_EMAIL` | YES | 22 | NO | NO | NO | NO |
| `CGV_PASSWORD` | YES | 13 | NO | NO | NO | NO |
| `ADMIN_API_KEY` | YES | 13 | NO | NO | NO | NO |
| `DATABASE_URL` | YES | 75 | NO | NO | NO | NO |

**Finding:** All required configuration variables are present, populated, and free of accidental whitespace or quotation artifacts.

---

## 4. CONFIGURATION PRECEDENCE & RESOLUTION

Pydantic `SettingsConfigDict` in `src/app/core/config.py`:
```python
model_config = SettingsConfigDict(
    env_file=(".env", "cgv-mcp/.env"),
    env_file_encoding="utf-8",
    case_sensitive=True,
    extra="ignore",
)
```

### Precedence Resolution:
1. **OS Environment Variables** (Highest precedence; overrides `.env`).
2. **Current Directory `.env`** (Active when running from `cgv-mcp/`).
3. **Subdirectory `cgv-mcp/.env`** (Active when running from workspace root).
4. **Pydantic Field Defaults** (Active only if not found in environment).

*Verification:* When `Settings()` is instantiated, `s.CGV_EMAIL` and `s.CGV_PASSWORD` reflect the exact values from `cgv-mcp/.env` with 100% parity.

---

## 5. CONFIGURATION PROPAGATION TRACE

Trace path: `.env` → `Settings` → `CGVSessionManager` → `CGVAdapter.login()`

```
[.env]
  │ (parsed by pydantic_settings)
  ▼
[Settings()]
  ├── CGV_BASE_API_URL: Length=21, Empty=False
  ├── CGV_USER_AGENT: Length=51, Empty=False
  ├── CGV_X_DEVICE: Length=11, Empty=False ("iOS_2.10.22")
  ├── CGV_SIGNATURE_SECRET_KEY: Length=28, Empty=False
  ├── CGV_EMAIL: Length=22, Empty=False
  └── CGV_PASSWORD: Length=13, Empty=False
  │ (injected into dependencies)
  ▼
[CGVSessionManager.__init__]
  ├── self._email = settings.CGV_EMAIL (Length=22, Empty=False)
  └── self._password = settings.CGV_PASSWORD (Length=13, Empty=False)
  │ (called on authentication request)
  ▼
[CGVSessionManager._require_credentials()]
  └── Returns (email, password) directly to _perform_login()
  │
  ▼
[CGVAdapter.login(email, password)]
  ├── Generates HMAC signature from f"{self._x_device}{email}{password}"
  └── Dispatches POST request to https://www.cgv.vn/en/api/customer/login
```

**Verification Finding:** There is zero configuration loss, zero stale caching, and zero variable mismatch between `.env` and `CGVAdapter.login()`. The credentials entered into `.env` reach the HTTP transport layer without truncation or corruption.
