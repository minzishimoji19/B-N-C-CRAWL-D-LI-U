"""In-memory operator CGV session lifecycle manager."""

import asyncio
from datetime import datetime, timezone
import logging

from app.core.config import Settings
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVConfigurationError,
)
from app.integrations.cgv.models import CGVSession, SeatMapResponse

logger = logging.getLogger("app.integrations.cgv.session")


class CGVSessionManager:
    """Manages the operator's in-memory CGV session using asyncio.Lock coordination."""

    def __init__(self, adapter: CGVAdapter, settings: Settings) -> None:
        self._adapter = adapter
        self._email = settings.CGV_EMAIL
        self._password = settings.CGV_PASSWORD
        self._lock = asyncio.Lock()
        self._session: CGVSession | None = None

    @property
    def has_active_session(self) -> bool:
        """Return True if an in-memory session is currently held."""
        return self._session is not None

    @property
    def authenticated_at(self) -> datetime | None:
        """Return UTC timestamp of last successful authentication, or None."""
        return self._session.authenticated_at if self._session else None

    def clear_session(self) -> None:
        """Discard the in-memory session."""
        self._session = None

    def _require_credentials(self) -> tuple[str, str]:
        """Validate operator credentials only when an authenticated CGV call is needed."""
        if not self._email or not self._password:
            raise CGVConfigurationError(
                "Missing required CGV_EMAIL or CGV_PASSWORD for operator CGV login."
            )
        return self._email, self._password

    async def _perform_login(self) -> CGVSession:
        """Execute CGV login via adapter and store session strictly in process memory."""
        email, password = self._require_credentials()
        response = await self._adapter.login(email=email, password=password)

        if response.errors or response.data is None:
            codes = [err.code for err in (response.errors or []) if err.code is not None]
            logger.warning("CGV operator login rejected (codes=%s).", codes)
            raise CGVAuthenticationError(
                f"CGV operator login failed (codes={codes})."
            )

        if not response.data.access_token or not response.data.entity_id:
            raise CGVAuthenticationError(
                "CGV operator login response missing required session fields."
            )

        session = CGVSession(
            customer_id=str(response.data.entity_id),
            u_token=str(response.data.access_token),
            authenticated_at=datetime.now(timezone.utc),
        )
        self._session = session
        logger.info("CGV operator in-memory session established.")
        return session

    async def get_session(self) -> CGVSession:
        """Return the active in-memory session, authenticating under lock if absent."""
        if self._session is not None:
            return self._session

        async with self._lock:
            if self._session is not None:
                return self._session
            return await self._perform_login()

    async def refresh_session(self, *, failed_token: str | None = None) -> CGVSession:
        """Re-authenticate under lock if the session has not already been refreshed."""
        async with self._lock:
            if (
                self._session is not None
                and failed_token is not None
                and self._session.u_token != failed_token
            ):
                return self._session
            self._session = None
            return await self._perform_login()

    async def get_seatmap_with_session(
        self,
        cinema_id: str | int,
        date: str | int,
        session_id: str | int,
    ) -> SeatMapResponse:
        """Fetch seat map using current session, with at most 1 auth-expiry recovery."""
        session = await self.get_session()
        try:
            return await self._adapter.get_seatmap(
                cinema_id=cinema_id,
                customer_id=session.customer_id,
                u_token=session.u_token,
                date=date,
                session_id=session_id,
            )
        except CGVAuthenticationError:
            logger.info("CGV session rejected; attempting single re-login recovery.")
            refreshed = await self.refresh_session(failed_token=session.u_token)
            return await self._adapter.get_seatmap(
                cinema_id=cinema_id,
                customer_id=refreshed.customer_id,
                u_token=refreshed.u_token,
                date=date,
                session_id=session_id,
            )
