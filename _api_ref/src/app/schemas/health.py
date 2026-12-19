"""Health check response schemas."""

from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Standard service health check payload."""

    status: Literal["ok"] = "ok"
    app: str
    environment: str


class DatabaseHealthResponse(BaseModel):
    """Database readiness check payload."""

    status: Literal["ok", "error"]
    database: Literal["connected", "unavailable"]
    detail: str | None = None
