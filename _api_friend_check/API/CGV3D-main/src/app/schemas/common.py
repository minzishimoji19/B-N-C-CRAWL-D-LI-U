"""Common API response envelope, metadata, and error schemas."""

from datetime import date
import re

from pydantic import BaseModel

_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


class ResponseMeta(BaseModel):
    """Standard response metadata containing the correlation request ID."""

    request_id: str


class ErrorDetail(BaseModel):
    """Structured machine-readable error payload."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Standardized error envelope returned by all API v1 error handlers."""

    error: ErrorDetail
    meta: ResponseMeta


def parse_strict_iso_date(value: str, field_name: str = "date") -> date:
    """Validate that a string is strictly in YYYY-MM-DD ISO format and represents a real calendar date."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be an ISO date string in YYYY-MM-DD format.")
    cleaned = value.strip()
    if not _ISO_DATE_RE.match(cleaned):
        raise ValueError(f"{field_name} must be in strict YYYY-MM-DD format.")
    try:
        return date.fromisoformat(cleaned)
    except ValueError as exc:
        raise ValueError(f"{field_name} is not a valid calendar date: {cleaned!r}.") from exc


def validate_identifier(value: str, field_name: str) -> str:
    """Validate a cinema, movie, or session identifier."""
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be a non-empty string.")
    cleaned = value.strip()
    if not cleaned:
        raise ValueError(f"{field_name} must not be empty.")
    if not _SAFE_ID_RE.match(cleaned):
        raise ValueError(
            f"{field_name} must contain only alphanumeric characters, hyphens, or underscores (max 64 chars)."
        )
    return cleaned
