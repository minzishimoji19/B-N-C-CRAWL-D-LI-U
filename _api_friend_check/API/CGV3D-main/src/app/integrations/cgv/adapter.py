"""Asynchronous HTTP transport adapter for read-only CGV endpoints and login."""

import asyncio
import base64
import hashlib
import hmac
import logging
import random
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import Settings
from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVConfigurationError,
    CGVConnectionError,
    CGVRequestTimeoutError,
    CGVResponseError,
    CGVUpstreamError,
)
from app.integrations.cgv.models import (
    CinemaListResponse,
    CinemaScheduleResponse,
    Error,
    LoginResponse,
    MovieListResponse,
    MovieScheduleResponse,
    SeatMapResponse,
)

logger = logging.getLogger("app.integrations.cgv.adapter")

ModelT = TypeVar("ModelT", bound=BaseModel)

RETRYABLE_STATUS_CODES: frozenset[int] = frozenset({502, 503, 504})
AUTH_STATUS_CODES: frozenset[int] = frozenset({401, 403})
AUTH_ERROR_KEYWORDS: tuple[str, ...] = (
    "token",
    "expired",
    "unauthorized",
    "unauthenticated",
    "login",
    "auth",
    "session",
)


def _is_auth_error(errors: list[Error]) -> bool:
    """Return True if CGV Error objects indicate authentication/token expiry."""
    for err in errors:
        if err.code in AUTH_STATUS_CODES:
            return True
        if isinstance(err.detail, str):
            lowered = err.detail.lower()
            if any(keyword in lowered for keyword in AUTH_ERROR_KEYWORDS):
                return True
    return False


class CGVAdapter:
    """Dedicated async HTTP transport for verified CGV mobile APIs."""

    ATTEMPT_TIMEOUT_SECONDS: float = 15.0
    MAX_RETRIES: int = 2  # 1 initial attempt + max 2 retries = 3 total attempts

    def __init__(
        self,
        settings: Settings,
        *,
        client: httpx.AsyncClient | None = None,
        attempt_timeout: float = ATTEMPT_TIMEOUT_SECONDS,
        max_retries: int = MAX_RETRIES,
    ) -> None:
        self._base_url = settings.CGV_BASE_API_URL.rstrip("/")
        self._user_agent = settings.CGV_USER_AGENT
        self._x_device = settings.CGV_X_DEVICE
        self._signature_secret_key = settings.CGV_SIGNATURE_SECRET_KEY
        self._attempt_timeout = attempt_timeout
        self._max_retries = max_retries

        if client is not None:
            self._client = client
            self._owns_client = False
        else:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=5.0, read=10.0, write=5.0, pool=5.0),
                limits=httpx.Limits(
                    max_connections=20,
                    max_keepalive_connections=10,
                    keepalive_expiry=30.0,
                ),
            )
            self._owns_client = True

    async def __aenter__(self) -> "CGVAdapter":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying httpx.AsyncClient if owned by this adapter."""
        if self._owns_client and not self._client.is_closed:
            await self._client.aclose()

    def generate_signature(self, message: str) -> str:
        """Generate Base64-encoded HMAC-SHA256 signature matching cgv_mcp.server."""
        if not self._signature_secret_key:
            raise CGVConfigurationError(
                "Missing required CGV_SIGNATURE_SECRET_KEY for signed CGV request."
            )
        key_bytes = self._signature_secret_key.encode("utf-8")
        message_bytes = (self._x_device + message).encode("utf-8")
        digest = hmac.new(key_bytes, message_bytes, hashlib.sha256).digest()
        return base64.b64encode(digest).decode("utf-8")

    @staticmethod
    def _compute_backoff(retry_number: int) -> float:
        """Return jittered exponential backoff in seconds between retry attempts."""
        if retry_number == 1:
            return 0.5 + random.uniform(-0.1, 0.1)
        return 1.5 + random.uniform(-0.2, 0.2)

    async def _send_attempt(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str],
        data: dict[str, Any] | None = None,
    ) -> httpx.Response:
        """Execute a single HTTP attempt bounded by ATTEMPT_TIMEOUT_SECONDS."""
        url = f"{self._base_url}{path}"
        try:
            async with asyncio.timeout(self._attempt_timeout):
                return await self._client.request(
                    method=method,
                    url=url,
                    headers=headers,
                    data=data,
                )
        except (TimeoutError, httpx.TimeoutException) as exc:
            raise CGVRequestTimeoutError(
                f"CGV request to {path} timed out after {self._attempt_timeout:.1f}s."
            ) from exc
        except (
            httpx.ConnectError,
            httpx.NetworkError,
            httpx.RemoteProtocolError,
            httpx.TransportError,
            httpx.HTTPError,
        ) as exc:
            raise CGVConnectionError(
                f"CGV network connection error for {path}: {type(exc).__name__}."
            ) from exc

    async def _request_json(
        self,
        method: str,
        path: str,
        model_cls: type[ModelT],
        *,
        headers: dict[str, str],
        data: dict[str, Any] | None = None,
        retryable: bool,
        auth_endpoint: bool = False,
    ) -> ModelT:
        """Perform an HTTP request with Sprint 0 bounded retries and response validation."""
        max_attempts = (1 + self._max_retries) if retryable else 1
        last_error: Exception | None = None

        for attempt in range(1, max_attempts + 1):
            try:
                response = await self._send_attempt(
                    method, path, headers=headers, data=data
                )

                if response.status_code in AUTH_STATUS_CODES:
                    err_detail = None
                    try:
                        err_payload = response.json()
                        if isinstance(err_payload, dict) and "errors" in err_payload:
                            err_list = err_payload.get("errors")
                            if isinstance(err_list, list) and err_list and isinstance(err_list[0], dict):
                                err_detail = err_list[0].get("detail")
                    except Exception:
                        pass
                    msg = f"CGV rejected authentication for {path} (HTTP {response.status_code})"
                    if err_detail:
                        msg += f": {err_detail}"
                    raise CGVAuthenticationError(
                        msg,
                        status_code=response.status_code,
                    )

                if response.status_code in RETRYABLE_STATUS_CODES:
                    raise CGVUpstreamError(
                        f"CGV transient upstream error for {path} (HTTP {response.status_code}).",
                        status_code=response.status_code,
                    )

                if response.status_code >= 400:
                    raise CGVUpstreamError(
                        f"CGV upstream error for {path} (HTTP {response.status_code}).",
                        status_code=response.status_code,
                    )

                content_type = response.headers.get("content-type", "").lower()
                if "html" in content_type:
                    raise CGVUpstreamError(
                        f"CGV returned unexpected HTML response for {path}.",
                        status_code=response.status_code,
                    )

                try:
                    payload = response.json()
                except ValueError as exc:
                    raise CGVResponseError(
                        f"CGV returned invalid JSON for {path}.",
                        status_code=response.status_code,
                    ) from exc

                try:
                    return model_cls(**payload)
                except (ValidationError, TypeError) as exc:
                    raise CGVResponseError(
                        f"CGV response schema validation failed for {path}.",
                        status_code=response.status_code,
                    ) from exc

            except (CGVRequestTimeoutError, CGVConnectionError) as exc:
                last_error = exc
                if not retryable or attempt >= max_attempts:
                    raise
            except CGVUpstreamError as exc:
                last_error = exc
                if (
                    not retryable
                    or exc.status_code not in RETRYABLE_STATUS_CODES
                    or attempt >= max_attempts
                ):
                    raise

            backoff = self._compute_backoff(attempt)
            logger.warning(
                "Retrying CGV %s %s (attempt %d/%d) after %.2fs backoff.",
                method,
                path,
                attempt + 1,
                max_attempts,
                backoff,
            )
            await asyncio.sleep(backoff)

        assert last_error is not None
        raise last_error

    # ------------------------------------------------------------------
    # Verified Read-Only CGV Operations & Operator Login
    # ------------------------------------------------------------------

    async def get_cinema_list(self) -> CinemaListResponse:
        """GET /api/cinema/list"""
        return await self._request_json(
            "GET",
            "/api/cinema/list",
            CinemaListResponse,
            headers={"User-Agent": self._user_agent},
            retryable=True,
        )

    async def get_movie_list(self) -> MovieListResponse:
        """GET /api/movie/listSneakShow"""
        return await self._request_json(
            "GET",
            "/api/movie/listSneakShow",
            MovieListResponse,
            headers={"User-Agent": self._user_agent},
            retryable=True,
        )

    async def get_movie_schedules(
        self, sku: str | int, date: str | int
    ) -> MovieScheduleResponse:
        """GET /cinemas/catalog_mobile/movieSchedules/sku/{sku}/date/{date} (date: DDMMYYYY)."""
        return await self._request_json(
            "GET",
            f"/cinemas/catalog_mobile/movieSchedules/sku/{sku}/date/{date}",
            MovieScheduleResponse,
            headers={"User-Agent": self._user_agent},
            retryable=True,
        )

    async def get_cinema_schedules(
        self, cinema_id: str | int, date: str | int
    ) -> CinemaScheduleResponse:
        """GET /cinemas/catalog_mobile/siteschedules/id/{cinema_id}/date/{date} (date: DDMMYYYY)."""
        return await self._request_json(
            "GET",
            f"/cinemas/catalog_mobile/siteschedules/id/{cinema_id}/date/{date}",
            CinemaScheduleResponse,
            headers={"User-Agent": self._user_agent},
            retryable=True,
        )

    async def login(self, email: str, password: str) -> LoginResponse:
        """POST /api/customer/login (non-idempotent; never retried automatically)."""
        signature = self.generate_signature(f"{email}{password}")
        return await self._request_json(
            "POST",
            "/api/customer/login",
            LoginResponse,
            headers={
                "User-Agent": self._user_agent,
                "X-Device": self._x_device,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "password": password,
                "auto": 0,
                "signature": signature,
                "email": email,
            },
            retryable=False,
            auth_endpoint=True,
        )

    async def get_seatmap(
        self,
        cinema_id: str | int,
        customer_id: str | int,
        u_token: str,
        date: str | int,
        session_id: str | int,
    ) -> SeatMapResponse:
        """POST /api/ticket/seatmap (date: YYYYMMDD)."""
        date_str = str(date).strip()
        if len(date_str) == 10 and date_str[4] == "-" and date_str[7] == "-":
            seatmap_date: str | int = date_str.replace("-", "")
        else:
            seatmap_date = date
        signature = self.generate_signature(f"{cinema_id}{session_id}{customer_id}")
        result = await self._request_json(
            "POST",
            "/api/ticket/seatmap",
            SeatMapResponse,
            headers={
                "User-Agent": self._user_agent,
                "U-Token": u_token,
                "X-Device": self._x_device,
                "Content-Type": "application/x-www-form-urlencoded",
            },
            data={
                "cinema_id": cinema_id,
                "customer_id": customer_id,
                "date": seatmap_date,
                "session_id": session_id,
                "signature": signature,
            },
            retryable=True,
        )

        if result.errors and result.data is None:
            if _is_auth_error(result.errors):
                raise CGVAuthenticationError(
                    "CGV seatmap rejected the active session token."
                )
            codes = [err.code for err in result.errors if err.code is not None]
            raise CGVResponseError(
                f"CGV seatmap returned upstream errors (codes={codes})."
            )

        return result
