"""Cryptographic and idempotency utilities for Booking Request workflow.

Implements:
- HKDF key derivation from secret material
- AES-256-GCM authenticated encryption and decryption
- Canonical request payload serialization and fingerprinting
- Secure token generation and constant-time verification
"""

import hashlib
import json
import os
import secrets
from typing import Any
from uuid import UUID

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


DEFAULT_HKDF_SALT = b"cgv-booking-request-idempotency-v1"


def derive_encryption_key(
    secret: str,
    salt: bytes = DEFAULT_HKDF_SALT,
    info: bytes = b"aes-256-gcm-idempotency",
    length: int = 32,
) -> bytes:
    """Derive a fixed-length key from secret material using HKDF-SHA256."""
    secret_bytes = secret.encode("utf-8") if isinstance(secret, str) else secret
    hkdf = HKDF(
        algorithm=hashes.SHA256(),
        length=length,
        salt=salt,
        info=info,
    )
    return hkdf.derive(secret_bytes)


def encrypt_payload_aes_gcm(
    plaintext: bytes,
    key: bytes,
) -> tuple[bytes, bytes, bytes]:
    """Encrypt plaintext using AES-256-GCM.

    Returns:
        (nonce, ciphertext, auth_tag) where:
        - nonce is 12 bytes
        - ciphertext is len(plaintext) bytes
        - auth_tag is 16 bytes
    """
    if len(key) != 32:
        raise ValueError("AES-256-GCM key must be exactly 32 bytes.")
    nonce = os.urandom(12)
    aesgcm = AESGCM(key)
    # cryptography AESGCM.encrypt appends the 16-byte tag to the ciphertext
    ct_with_tag = aesgcm.encrypt(nonce, plaintext, None)
    ciphertext = ct_with_tag[:-16]
    auth_tag = ct_with_tag[-16:]
    return nonce, ciphertext, auth_tag


def decrypt_payload_aes_gcm(
    ciphertext: bytes,
    nonce: bytes,
    auth_tag: bytes,
    key: bytes,
) -> bytes:
    """Decrypt AES-256-GCM ciphertext verifying authentication tag.

    Raises:
        InvalidTag: If decryption or authentication fails.
        ValueError: If key or nonce length is invalid.
    """
    if len(key) != 32:
        raise ValueError("AES-256-GCM key must be exactly 32 bytes.")
    if len(nonce) != 12:
        raise ValueError("AES-GCM nonce must be exactly 12 bytes.")
    if len(auth_tag) != 16:
        raise ValueError("AES-GCM authentication tag must be exactly 16 bytes.")
    aesgcm = AESGCM(key)
    ct_with_tag = ciphertext + auth_tag
    return aesgcm.decrypt(nonce, ct_with_tag, None)


def canonical_json_dumps(data: Any) -> bytes:
    """Serialize data into deterministic, compact UTF-8 JSON bytes."""
    return json.dumps(
        data,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")


def compute_request_fingerprint(
    method: str,
    endpoint: str,
    quote_id: UUID | str,
    quote_token_hash: str,
    payload_bytes: bytes,
) -> str:
    """Compute composite SHA-256 request fingerprint for idempotency isolation.

    Binds:
    - HTTP method (normalized uppercase)
    - Endpoint path (normalized stripped)
    - Parent Quote ID (normalized string)
    - Quote capability token hash (SHA-256)
    - SHA-256 digest of request payload bytes
    """
    payload_sha256 = hashlib.sha256(payload_bytes).hexdigest().lower()
    fingerprint_material = (
        f"{method.upper().strip()}:"
        f"{endpoint.strip()}:"
        f"{str(quote_id).strip()}:"
        f"{quote_token_hash.strip().lower()}:"
        f"{payload_sha256}"
    )
    return hashlib.sha256(fingerprint_material.encode("utf-8")).hexdigest().lower()


def generate_secure_token(prefix: str = "cst_req_", nbytes: int = 32) -> str:
    """Generate a high-entropy random URL-safe token with a prefix."""
    random_part = secrets.token_urlsafe(nbytes)
    return f"{prefix}{random_part}"


def hash_token(token: str) -> str:
    """Hash raw token using SHA-256."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest().lower()


def verify_token_hash(token: str, expected_hash: str) -> bool:
    """Constant-time verification of token against expected SHA-256 hash."""
    computed_hash = hash_token(token)
    return secrets.compare_digest(computed_hash, expected_hash.lower().strip())
