"""Cryptographic idempotency service with canonical JSON fingerprinting and AES-256-GCM replay."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import hmac
import json
import os
import re
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.crypto import (
    canonical_json_dumps,
    compute_request_fingerprint,
    decrypt_payload_aes_gcm,
    derive_encryption_key,
    encrypt_payload_aes_gcm,
    hash_token,
)
from app.services.booking_requests.exceptions import (
    IdempotencyExpiredError,
    IdempotencyFingerprintMismatchError,
    MissingIdempotencyKeyError,
)
from app.services.booking_requests.repository import BookingRequestRepository

_IDEMPOTENCY_KEY_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,128}$")
_DEV_FALLBACK_IDEMPOTENCY_SECRET = "cgv-dev-idempotency-master-secret-2026-v1"


@dataclass(frozen=True)
class IdempotencyLookupResult:
    """Outcome of checking idempotency state under an exclusive advisory lock."""

    is_replay: bool
    replayed_payload: dict[str, Any] | None
    request_fingerprint: str


class BookingRequestIdempotencyService:
    """Enforces idempotent booking request creation with replay isolation and encrypted storage.

    Canonical Fingerprint Method:
    - Request payload is normalized through Pydantic validation and serialized deterministically
      via `canonical_json_dumps(payload_dict)` (`sort_keys=True`, `separators=(',', ':')`,
      `ensure_ascii=True`, UTF-8 bytes) so semantically identical JSON payloads with different
      whitespace or key ordering always produce the exact same digest.
    - Composite SHA-256 fingerprint binds:
      `SHA256(METHOD:ENDPOINT:QUOTE_ID:SHA256(X_QUOTE_TOKEN):SHA256(CANONICAL_PAYLOAD_BYTES))`
    - Response payloads (containing `customer_access_secret`) are encrypted at rest with
      AES-256-GCM using a per-record 16-byte salt + HKDF-SHA256 key derivation and a 12-byte
      random nonce. Plaintext secrets are never persisted.
    """

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        repo: BookingRequestRepository | None = None,
    ) -> None:
        self._settings = settings or get_settings()
        self._repo = repo or BookingRequestRepository()

    @staticmethod
    def validate_idempotency_key(raw_key: str | None) -> str:
        """Validate presence and safe format of the Idempotency-Key header."""
        if raw_key is None:
            raise MissingIdempotencyKeyError("Idempotency-Key header is required.")
        cleaned = raw_key.strip()
        if not cleaned or not _IDEMPOTENCY_KEY_RE.match(cleaned):
            raise MissingIdempotencyKeyError(
                "Idempotency-Key must be 8 to 128 characters ([A-Za-z0-9_.:-])."
            )
        return cleaned

    def _resolve_master_secret(self) -> str:
        """Resolve server master secret for HKDF key derivation without exposing credentials."""
        if self._settings.IDEMPOTENCY_ENCRYPTION_KEY.strip():
            return self._settings.IDEMPOTENCY_ENCRYPTION_KEY.strip()
        if self._settings.ASSET_CAPABILITY_SECRET.strip():
            return self._settings.ASSET_CAPABILITY_SECRET.strip()
        if self._settings.APP_ENV == "production":
            raise RuntimeError(
                "IDEMPOTENCY_ENCRYPTION_KEY or ASSET_CAPABILITY_SECRET must be configured in production."
            )
        return (
            self._settings.ADMIN_API_KEY.strip()
            or _DEV_FALLBACK_IDEMPOTENCY_SECRET
        )

    def build_fingerprint(
        self,
        *,
        method: str,
        endpoint: str,
        quote_id: UUID,
        raw_quote_token: str,
        canonical_payload_dict: dict[str, Any],
    ) -> str:
        """Compute composite SHA-256 fingerprint over canonicalized payload and auth context."""
        quote_token_hash = hash_token(raw_quote_token)
        payload_bytes = canonical_json_dumps(canonical_payload_dict)
        return compute_request_fingerprint(
            method=method,
            endpoint=endpoint,
            quote_id=quote_id,
            quote_token_hash=quote_token_hash,
            payload_bytes=payload_bytes,
        )

    async def acquire_and_inspect(
        self,
        session: AsyncSession,
        *,
        method: str,
        endpoint: str,
        idempotency_key: str,
        quote_id: UUID,
        raw_quote_token: str,
        canonical_payload_dict: dict[str, Any],
        now: datetime | None = None,
    ) -> IdempotencyLookupResult:
        """Acquire advisory lock on (endpoint, idempotency_key) and inspect existing replay state."""
        current_time = now or datetime.now(timezone.utc)
        fingerprint = self.build_fingerprint(
            method=method,
            endpoint=endpoint,
            quote_id=quote_id,
            raw_quote_token=raw_quote_token,
            canonical_payload_dict=canonical_payload_dict,
        )

        # Serialize concurrent duplicate requests with identical (endpoint, idempotency_key)
        await self._repo.acquire_idempotency_advisory_lock(
            session, endpoint=endpoint, idempotency_key=idempotency_key
        )

        existing = await self._repo.get_latest_idempotency_record(
            session, endpoint=endpoint, idempotency_key=idempotency_key
        )
        if existing is not None:
            # First check fingerprint isolation (prevents cross-customer key reuse & body tampering)
            if not hmac.compare_digest(existing.request_fingerprint, fingerprint):
                raise IdempotencyFingerprintMismatchError()

            # Fingerprint matches: check TTL window
            if current_time > existing.expires_at:
                # Purge expired encrypted secret and reject stale replay
                await self._repo.delete_idempotency_record(session, existing.id)
                raise IdempotencyExpiredError()

            # Valid replay within TTL: decrypt AES-256-GCM payload in memory
            master_secret = self._resolve_master_secret()
            key = derive_encryption_key(master_secret, salt=existing.key_derivation_salt)
            decrypted_bytes = decrypt_payload_aes_gcm(
                ciphertext=existing.encrypted_response_payload,
                nonce=existing.encryption_nonce,
                auth_tag=existing.auth_tag,
                key=key,
            )
            payload_data = json.loads(decrypted_bytes.decode("utf-8"))
            return IdempotencyLookupResult(
                is_replay=True,
                replayed_payload=payload_data,
                request_fingerprint=fingerprint,
            )

        # Also clean up any expired record that happens to share the exact same fingerprint
        # under a previous expired Idempotency-Key so the unique fingerprint index cannot block
        # legitimate retries when no booking_request was created or when testing TTL boundaries.
        stale_fp = await self._repo.get_idempotency_by_fingerprint(
            session, request_fingerprint=fingerprint
        )
        if stale_fp is not None and current_time > stale_fp.expires_at:
            await self._repo.delete_idempotency_record(session, stale_fp.id)

        return IdempotencyLookupResult(
            is_replay=False,
            replayed_payload=None,
            request_fingerprint=fingerprint,
        )

    async def persist_encrypted_response(
        self,
        session: AsyncSession,
        *,
        request_fingerprint: str,
        idempotency_key: str,
        endpoint: str,
        booking_quote_id: UUID,
        booking_request_id: UUID,
        response_status_code: int,
        response_payload_dict: dict[str, Any],
        now: datetime | None = None,
    ) -> None:
        """Encrypt response payload with AES-256-GCM and persist with configured TTL."""
        current_time = now or datetime.now(timezone.utc)
        expires_at = current_time + timedelta(minutes=self._settings.IDEMPOTENCY_TTL_MINUTES)

        salt = os.urandom(16)
        master_secret = self._resolve_master_secret()
        key = derive_encryption_key(master_secret, salt=salt)
        plaintext_bytes = canonical_json_dumps(response_payload_dict)
        nonce, ciphertext, auth_tag = encrypt_payload_aes_gcm(plaintext_bytes, key)

        await self._repo.create_idempotency_record(
            session,
            request_fingerprint=request_fingerprint,
            idempotency_key=idempotency_key,
            endpoint=endpoint,
            booking_quote_id=booking_quote_id,
            booking_request_id=booking_request_id,
            response_status_code=response_status_code,
            encrypted_response_payload=ciphertext,
            encryption_nonce=nonce,
            auth_tag=auth_tag,
            key_derivation_salt=salt,
            created_at=current_time,
            expires_at=expires_at,
        )
