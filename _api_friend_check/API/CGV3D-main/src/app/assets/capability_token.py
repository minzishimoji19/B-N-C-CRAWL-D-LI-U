"""HMAC-SHA256 capability token issuance and constant-time verification for asset delivery."""

import base64
from datetime import datetime, timezone
import hashlib
import hmac
import json
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class CapabilityTokenError(Exception):
    """Base error for asset delivery capability tokens."""


class CapabilityTokenConfigError(CapabilityTokenError):
    """Raised when the capability signing secret is missing or invalid."""


class InvalidCapabilityTokenError(CapabilityTokenError):
    """Raised when a capability token is malformed, oversized, or has an invalid signature."""


class ExpiredCapabilityTokenError(CapabilityTokenError):
    """Raised when a capability token has passed its expiration timestamp."""


class CapabilityTokenClaims(BaseModel):
    """Immutable claims bound inside an HMAC-SHA256 asset delivery capability token."""

    model_config = ConfigDict(frozen=True)

    sub: str
    version_id: UUID
    room_id: UUID
    publication_id: UUID
    asset_sha256: str
    snapshot_id: UUID | None = None
    iat: int
    exp: int


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    padding = "=" * ((4 - len(encoded) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(encoded + padding)
    except Exception as exc:
        raise InvalidCapabilityTokenError("Malformed base64url token encoding.") from exc


def sign_capability_token(
    *,
    secret: str,
    version_id: UUID,
    room_id: UUID,
    publication_id: UUID,
    asset_sha256: str,
    snapshot_id: UUID | None = None,
    ttl_seconds: int = 3600,
    now: datetime | None = None,
) -> str:
    """Mint a time-limited HMAC-SHA256 capability token bound to exact asset identity."""
    cleaned_secret = secret.strip()
    if not cleaned_secret:
        raise CapabilityTokenConfigError(
            "ASSET_CAPABILITY_SECRET is not configured."
        )
    if ttl_seconds <= 0:
        raise ValueError("ttl_seconds must be > 0.")

    issued_dt = now or datetime.now(timezone.utc)
    iat = int(issued_dt.timestamp())
    exp = iat + ttl_seconds

    payload_dict = {
        "sub": "asset_delivery",
        "version_id": str(version_id),
        "room_id": str(room_id),
        "publication_id": str(publication_id),
        "asset_sha256": asset_sha256.lower(),
        "snapshot_id": str(snapshot_id) if snapshot_id is not None else None,
        "iat": iat,
        "exp": exp,
    }
    payload_bytes = json.dumps(
        payload_dict, separators=(",", ":"), sort_keys=True
    ).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)

    sig_bytes = hmac.new(
        cleaned_secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    sig_b64 = _b64url_encode(sig_bytes)
    return f"{payload_b64}.{sig_b64}"


def verify_capability_token(
    token: str,
    *,
    secret: str,
    max_token_length: int = 2048,
    now: datetime | None = None,
) -> CapabilityTokenClaims:
    """Verify HMAC-SHA256 signature (constant-time), structure, and expiration."""
    cleaned_secret = secret.strip()
    if not cleaned_secret:
        raise CapabilityTokenConfigError(
            "ASSET_CAPABILITY_SECRET is not configured."
        )

    if not token or len(token) > max_token_length:
        raise InvalidCapabilityTokenError("Capability token is empty or exceeds size limit.")

    parts = token.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise InvalidCapabilityTokenError("Malformed capability token format.")

    payload_b64, sig_b64 = parts
    provided_sig = _b64url_decode(sig_b64)
    expected_sig = hmac.new(
        cleaned_secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()

    if not hmac.compare_digest(provided_sig, expected_sig):
        raise InvalidCapabilityTokenError("Capability token signature verification failed.")

    payload_bytes = _b64url_decode(payload_b64)
    try:
        raw_claims = json.loads(payload_bytes.decode("utf-8"))
        claims = CapabilityTokenClaims.model_validate(raw_claims)
    except Exception as exc:
        raise InvalidCapabilityTokenError("Malformed capability token claims.") from exc

    if claims.sub != "asset_delivery":
        raise InvalidCapabilityTokenError("Invalid capability token subject.")

    now_ts = int((now or datetime.now(timezone.utc)).timestamp())
    if now_ts >= claims.exp:
        raise ExpiredCapabilityTokenError("Capability token has expired.")

    return claims
