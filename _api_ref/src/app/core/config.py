"""Environment-driven application configuration."""

from functools import lru_cache
import json
import os
from pathlib import Path
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


def _resolve_legacy_cgv_env() -> None:
    """Inject legacy env-var aliases into ``os.environ`` before Settings reads them.

    Precedence (highest → lowest):
    1. ``CGV_*`` variables that are **already set** in the environment.
    2. Legacy bare-name variables (``USER_AGENT``, ``X_DEVICE``, ``SIGNATURE_SECRET_KEY``).
    3. Existing defaults in the Settings class.

    This function is intentionally called at module-import time (once) so that
    pydantic-settings' own environment-variable scanning already finds the
    correctly prefixed names.  It never overwrites a CGV_* value that is
    already present and non-empty.
    """
    legacy_map = {
        "USER_AGENT": "CGV_USER_AGENT",
        "X_DEVICE": "CGV_X_DEVICE",
        "SIGNATURE_SECRET_KEY": "CGV_SIGNATURE_SECRET_KEY",
    }
    for legacy_key, modern_key in legacy_map.items():
        if not os.environ.get(modern_key):          # absent or empty
            legacy_val = os.environ.get(legacy_key)
            if legacy_val:                          # non-empty legacy value
                os.environ[modern_key] = legacy_val


# Apply legacy aliases before Settings is instantiated.
_resolve_legacy_cgv_env()


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env files.

    ``pydantic-settings`` reads .env files declared in ``model_config`` and
    maps environment variables to fields automatically.  The
    ``_resolve_legacy_cgv_env`` function above ensures that legacy variable
    names are bridged to the modern ``CGV_*`` equivalents before this class
    is instantiated.
    """

    APP_NAME: str = "CGV 3D Booking Assistance API"
    APP_ENV: Literal["development", "test", "staging", "production"] = "development"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/cgv3d"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    LOG_LEVEL: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"

    # CGV Integration Configuration (Optional at startup; validated on CGV operations)
    CGV_BASE_API_URL: str = "https://www.cgv.vn/en"
    CGV_USER_AGENT: str = "CGV Cinema/2.10.22 (iPhone; iOS 18.3.1; Scale/3.00)"
    CGV_X_DEVICE: str = "iOS_2.10.22"
    CGV_SIGNATURE_SECRET_KEY: str = ""
    CGV_EMAIL: str = ""
    CGV_PASSWORD: str = ""

    # Asset Storage Configuration (Sprint 1B.2)
    STORAGE_BACKEND: Literal["local"] = "local"
    STORAGE_LOCAL_ROOT: str = "storage"
    STORAGE_MAX_ASSET_SIZE_BYTES: int = 50 * 1024 * 1024  # 50 MB
    STORAGE_CHUNK_SIZE_BYTES: int = 64 * 1024  # 64 KB
    STORAGE_STAGING_SUBDIR: str = "tmp/uploads"
    STORAGE_PERMANENT_SUBDIR: str = "models"
    STORAGE_QUARANTINE_SUBDIR: str = "quarantine"
    VALIDATION_MAX_JSON_CHUNK_BYTES: int = 5 * 1024 * 1024  # 5 MB

    # Asset Upload Admin Auth & Delivery Capability Tokens (Sprint 1B.2.5)
    ADMIN_API_KEY: str = "dev-operator-secret-2026"
    ASSET_CAPABILITY_SECRET: str = ""
    ASSET_CAPABILITY_TTL_SECONDS: int = 3600
    ASSET_CAPABILITY_MAX_TOKEN_LENGTH: int = 2048

    # Quote Configuration (Sprint 2.6)
    QUOTE_OFFER_TTL_MINUTES: int = 15

    # Booking Request SLAs & Operational Controls (Sprint 3.1 & 3.2)
    CLAIM_SLA_MINUTES: int = 10
    VERIFICATION_SLA_MINUTES: int = 5
    PAYMENT_SLA_MINUTES: int = 15
    FULFILLMENT_SLA_MINUTES: int = 10

    # Idempotency & Cryptography (Sprint 3.2)
    IDEMPOTENCY_TTL_MINUTES: int = 15
    IDEMPOTENCY_ENCRYPTION_KEY: str = ""
    APPROVED_OPERATOR_IDS: str = "op_minh_01,op_linh_hn,op_tuan_sg,op_admin_lead,ADMIN_API_CLIENT"

    # CGV Schedule Bridge In-Memory Cache (Sprint 1B.3.3)
    CGV_SCHEDULE_CACHE_ENABLED: bool = True
    CGV_SCHEDULE_CACHE_TTL_SECONDS: int = 300
    CGV_SCHEDULE_CACHE_MAX_ENTRIES: int = 128

    model_config = SettingsConfigDict(
        env_file=(".env", "cgv-mcp/.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    # ------------------------------------------------------------------
    # Field validators
    # ------------------------------------------------------------------

    @field_validator("API_V1_PREFIX")
    @classmethod
    def validate_api_prefix(cls, value: str) -> str:
        """Ensure API prefix starts with '/' and has no trailing '/'."""
        cleaned = value.strip()
        if not cleaned.startswith("/"):
            cleaned = f"/{cleaned}"
        return cleaned.rstrip("/") or "/api/v1"

    @field_validator("DATABASE_URL")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        """Validate PostgreSQL + asyncpg URL format without exposing credentials."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("DATABASE_URL must not be empty.")
        try:
            parsed = make_url(cleaned)
        except (ArgumentError, Exception) as exc:
            raise ValueError("Invalid DATABASE_URL format.") from exc

        if parsed.drivername != "postgresql+asyncpg":
            raise ValueError(
                "DATABASE_URL must use the 'postgresql+asyncpg' driver."
            )
        if not parsed.host:
            raise ValueError("DATABASE_URL must include a database host.")
        if "@" in parsed.host:
            raise ValueError(
                "Invalid DATABASE_URL host; if your password contains '@', URL-encode it as '%40'."
            )
        if not parsed.database:
            raise ValueError("DATABASE_URL must include a database name.")
        return cleaned

    @field_validator(
        "STORAGE_MAX_ASSET_SIZE_BYTES",
        "STORAGE_CHUNK_SIZE_BYTES",
        "VALIDATION_MAX_JSON_CHUNK_BYTES",
        "ASSET_CAPABILITY_TTL_SECONDS",
        "ASSET_CAPABILITY_MAX_TOKEN_LENGTH",
        "CGV_SCHEDULE_CACHE_TTL_SECONDS",
        "CGV_SCHEDULE_CACHE_MAX_ENTRIES",
    )
    @classmethod
    def validate_positive_int(cls, value: int) -> int:
        """Ensure numeric limits are strictly positive."""
        if value <= 0:
            raise ValueError("Value must be greater than zero.")
        return value

    @field_validator("STORAGE_LOCAL_ROOT")
    @classmethod
    def validate_storage_local_root(cls, value: str) -> str:
        """Ensure STORAGE_LOCAL_ROOT is non-empty."""
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("STORAGE_LOCAL_ROOT must not be empty.")
        return cleaned

    @property
    def approved_operator_ids_list(self) -> list[str]:
        """Return list of approved operator identifiers."""
        raw = self.APPROVED_OPERATOR_IDS.strip()
        if not raw:
            return []
        return [op.strip() for op in raw.split(",") if op.strip()]

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse CORS_ORIGINS from comma-separated string or JSON array."""
        raw = self.CORS_ORIGINS.strip()
        if not raw:
            return []
        if raw.startswith("["):
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [str(o).strip() for o in parsed if str(o).strip()]
        return [o.strip() for o in raw.split(",") if o.strip()]

    @model_validator(mode="after")
    def validate_production_settings(self) -> "Settings":
        """Enforce strict configuration invariants when running in production."""
        if self.APP_ENV == "production":
            if self.DEBUG:
                raise ValueError("DEBUG must be False in production.")
            if (
                not self.DATABASE_URL
                or "postgres:postgres@" in self.DATABASE_URL
                or "localhost" in self.DATABASE_URL
            ):
                raise ValueError(
                    "Production DATABASE_URL must be explicitly configured without local defaults."
                )
            origins = self.cors_origins_list
            if not origins or "*" in origins:
                raise ValueError(
                    "Production CORS_ORIGINS must explicitly list allowed origins without '*'."
                )
            if self.ADMIN_API_KEY.strip() and len(self.ADMIN_API_KEY.strip()) < 16:
                raise ValueError(
                    "Production ADMIN_API_KEY must be at least 16 characters when configured."
                )
            if (
                self.ASSET_CAPABILITY_SECRET.strip()
                and len(self.ASSET_CAPABILITY_SECRET.strip()) < 32
            ):
                raise ValueError(
                    "Production ASSET_CAPABILITY_SECRET must be at least 32 characters when configured."
                )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
