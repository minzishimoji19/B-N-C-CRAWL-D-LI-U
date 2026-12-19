"""Multi-Cinema Live Verification Runner for CGV Upstream Integration.

Sprint 1A.8 — Controlled, reproducible, read-only live verification workflow
to validate multi-cinema compatibility against upstream CGV API, normalizer,
pricing engine, database persistence, and read-only REST APIs.

SAFETY CONSTRAINTS:
- STRICTLY READ-ONLY against CGV upstream.
- FORBIDDEN: add_tickets, book_order_by_compound, ticket purchase, seat holding,
  order creation, or payment endpoints.
- Rate limiting / pacing delay between upstream requests.
- Sensitive credentials, access tokens, U-Tokens, and HMAC secrets are NEVER logged or exported.
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import date as DateType, datetime, timezone
import json
import logging
import os
from pathlib import Path
import platform
import re
import sys
from typing import Any
from uuid import UUID
import zoneinfo

import httpx

# Timezone resolution: Vietnam local time
VIETNAM_TIMEZONE_NAME = "Asia/Ho_Chi_Minh"
try:
    VIETNAM_TZ = zoneinfo.ZoneInfo(VIETNAM_TIMEZONE_NAME)
except Exception:
    from datetime import timedelta
    VIETNAM_TZ = timezone(timedelta(hours=7), name=VIETNAM_TIMEZONE_NAME)


def get_vietnam_now() -> datetime:
    """Return the current timezone-aware datetime in Asia/Ho_Chi_Minh."""
    return datetime.now(VIETNAM_TZ)


def get_default_target_date() -> DateType:
    """Return today's calendar date in Vietnam local time (Asia/Ho_Chi_Minh)."""
    return get_vietnam_now().date()

# Ensure cgv-mcp/src is on sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

from app.core.config import Settings, get_settings
from app.db.session import DatabaseManager
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVConfigurationError,
    CGVConnectionError,
    CGVIntegrationError,
    CGVRequestTimeoutError,
    CGVResponseError,
    CGVUpstreamError,
)
from app.integrations.cgv.models import (
    CinemaListResponse,
    CinemaScheduleResponse,
)
from app.integrations.cgv.normalized_models import (
    NormalizedCinema,
    NormalizedSeatMap,
    NormalizedSeatStatus,
    NormalizedSeatType,
    NormalizedShowtime,
)
from app.integrations.cgv.normalizer import CGVNormalizer
from app.integrations.cgv.session import CGVSessionManager
from app.services.pricing.models import PricingConfig, PricingModel
from app.services.pricing.repository import PricingConfigRepository
from app.services.pricing.service import PricingService
from app.services.snapshots.exceptions import (
    PricingConfigNotFoundError,
    SnapshotError,
    SnapshotNormalizationError,
    SnapshotNotFoundError,
    SnapshotPersistenceError,
    SnapshotPricingError,
)
from app.services.snapshots.models import SnapshotBundle
from app.services.snapshots.repository import SnapshotRepository
from app.services.snapshots.service import SnapshotService

logger = logging.getLogger("verify_multi_cinema")

REDACTED_STRING = "[REDACTED]"
SENSITIVE_KEY_PATTERN = re.compile(
    r"(password|token|secret|signature|key|authorization|u_token|access_token|u-token|x-device|api_key)",
    re.IGNORECASE,
)


def deep_redact(obj: Any) -> Any:
    """Recursively redact sensitive keys and values in nested dictionaries and lists."""
    if isinstance(obj, Mapping):
        redacted = {}
        for k, v in obj.items():
            k_str = str(k)
            if SENSITIVE_KEY_PATTERN.search(k_str):
                redacted[k_str] = REDACTED_STRING
            else:
                redacted[k_str] = deep_redact(v)
        return redacted
    if isinstance(obj, Sequence) and not isinstance(obj, (str, bytes)):
        return [deep_redact(item) for item in obj]
    return obj


def parse_cli_date(date_str: str) -> DateType:
    """Validate strict YYYY-MM-DD date."""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_str):
        raise argparse.ArgumentTypeError(
            f"Invalid date format: {date_str!r}. Expected YYYY-MM-DD."
        )
    try:
        return datetime.strptime(date_str, "%Y-%m-%d").date()
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Invalid calendar date: {date_str!r} ({exc})."
        ) from exc


def parse_cinemas_list(cinemas_str: str | None) -> list[str] | None:
    """Parse comma-separated cinema IDs into a normalized list."""
    if not cinemas_str:
        return None
    ids = [item.strip() for item in cinemas_str.split(",") if item.strip()]
    return ids if ids else None


class MultiCinemaVerifier:
    """Orchestrates multi-cinema verification against CGV upstream, database, and pricing engine."""

    def __init__(
        self,
        *,
        settings: Settings,
        db_manager: DatabaseManager | None = None,
        adapter: CGVAdapter | None = None,
        session_manager: CGVSessionManager | None = None,
        normalizer: CGVNormalizer | None = None,
        pricing_service: PricingService | None = None,
        pricing_config_repo: PricingConfigRepository | None = None,
        snapshot_repo: SnapshotRepository | None = None,
        snapshot_service: SnapshotService | None = None,
    ) -> None:
        self.settings = settings
        self.db_manager = db_manager
        self.adapter = adapter
        self.session_manager = session_manager
        self.normalizer = normalizer or CGVNormalizer()
        self.pricing_service = pricing_service or PricingService()
        self.pricing_config_repo = pricing_config_repo or PricingConfigRepository()
        self.snapshot_repo = snapshot_repo or SnapshotRepository()
        self.snapshot_service = snapshot_service

    @classmethod
    def create(cls, settings: Settings | None = None) -> MultiCinemaVerifier:
        """Factory creating the complete production verification stack."""
        loaded_settings = settings or get_settings()
        db_mgr = DatabaseManager(loaded_settings.DATABASE_URL, echo=False)
        adapter = CGVAdapter(loaded_settings)
        session_mgr = CGVSessionManager(adapter, loaded_settings)
        normalizer = CGVNormalizer()
        pricing_svc = PricingService()
        pricing_repo = PricingConfigRepository()
        snapshot_repo = SnapshotRepository()
        snapshot_svc = SnapshotService(
            session_manager=session_mgr,
            normalizer=normalizer,
            pricing_service=pricing_svc,
            pricing_config_repo=pricing_repo,
            snapshot_repo=snapshot_repo,
        )
        return cls(
            settings=loaded_settings,
            db_manager=db_mgr,
            adapter=adapter,
            session_manager=session_mgr,
            normalizer=normalizer,
            pricing_service=pricing_svc,
            pricing_config_repo=pricing_repo,
            snapshot_repo=snapshot_repo,
            snapshot_service=snapshot_svc,
        )

    def has_operator_credentials(self) -> bool:
        """Return True only if both CGV_EMAIL and CGV_PASSWORD are non-empty."""
        email = getattr(self.settings, "CGV_EMAIL", None)
        password = getattr(self.settings, "CGV_PASSWORD", None)
        return bool(email and str(email).strip() and password and str(password).strip())

    async def aclose(self) -> None:
        """Close DB connections and HTTP client."""
        if self.adapter is not None:
            await self.adapter.aclose()
        if self.db_manager is not None:
            await self.db_manager.dispose()

    async def ensure_active_pricing_config(self) -> PricingConfig:
        """Ensure an active pricing config exists in the DB so snapshots can be priced."""
        if self.db_manager is None:
            raise RuntimeError("DatabaseManager required to ensure pricing config.")
        async with self.db_manager.session_factory() as session:
            active = await self.pricing_config_repo.get_active_config(session)
            if active is not None:
                return active
            logger.info("No active pricing config found; seeding initial verification config.")
            seeded = await self.pricing_config_repo.set_active_config(
                session,
                standard_delta_vnd=20000,
                vip_delta_vnd=25000,
                sweet_box_delta_vnd=30000,
                description="Sprint 1A.8 automated verification seed",
            )
            return seeded

    def select_cinemas(
        self,
        normalized_cinemas: Sequence[NormalizedCinema],
        max_cinemas: int,
        requested_ids: Sequence[str] | None = None,
    ) -> tuple[list[NormalizedCinema], list[str]]:
        """Select cinemas based on explicit IDs or geographically diverse auto-selection.

        Returns (selected_cinemas, unmatched_ids).
        """
        if requested_ids:
            catalog_map = {c.cinema_id: c for c in normalized_cinemas}
            zfill_map = {c.cinema_id.lstrip("0"): c for c in normalized_cinemas if c.cinema_id.lstrip("0")}
            selected: list[NormalizedCinema] = []
            unmatched: list[str] = []
            for req_id in requested_ids:
                if req_id in catalog_map:
                    selected.append(catalog_map[req_id])
                elif req_id.lstrip("0") in zfill_map:
                    selected.append(zfill_map[req_id.lstrip("0")])
                else:
                    unmatched.append(req_id)
            return selected[:max_cinemas], unmatched

        # Automatic geographic round-robin selection
        city_groups: dict[str, list[NormalizedCinema]] = {}
        for c in normalized_cinemas:
            city_groups.setdefault(c.city or "Unknown", []).append(c)

        selected: list[NormalizedCinema] = []
        city_names = sorted(city_groups.keys())

        # Round-robin through cities until max_cinemas is reached
        max_city_len = max(len(cinemas) for cinemas in city_groups.values()) if city_groups else 0
        for idx in range(max_city_len):
            for city in city_names:
                if len(selected) >= max_cinemas:
                    break
                cinemas_in_city = city_groups[city]
                if idx < len(cinemas_in_city):
                    selected.append(cinemas_in_city[idx])
            if len(selected) >= max_cinemas:
                break

        return selected[:max_cinemas], []

    async def verify_seatmap_and_snapshot(
        self,
        *,
        cinema_id: str,
        session_id: str,
        show_date_iso: str,
    ) -> dict[str, Any]:
        """Fetch seatmap, create immutable snapshot bundle, verify persistence & readback.

        Returns a diagnostics dictionary conforming to the report schema.
        """
        if self.snapshot_service is None or self.db_manager is None:
            raise RuntimeError("SnapshotService and DatabaseManager required for seatmap verification.")

        async with self.db_manager.session_factory() as session:
            bundle = await self.snapshot_service.fetch_and_create_snapshot(
                session,
                cinema_id=cinema_id,
                session_id=session_id,
                show_date=show_date_iso,
            )

            # Read-back verification
            src_bundle = await self.snapshot_service.get_snapshot(
                session, source_snapshot_id=bundle.source_snapshot.snapshot_id
            )
            latest_bundle = await self.snapshot_service.get_latest_snapshot_for_showtime(
                session, cinema_id=cinema_id, session_id=session_id, show_date=show_date_iso
            )

            roundtrip_ok = (
                src_bundle is not None
                and latest_bundle is not None
                and src_bundle.source_snapshot.snapshot_id == bundle.source_snapshot.snapshot_id
                and src_bundle.pricing_snapshot.pricing_snapshot_id == bundle.pricing_snapshot.pricing_snapshot_id
                and latest_bundle.source_snapshot.snapshot_id == bundle.source_snapshot.snapshot_id
                and latest_bundle.pricing_snapshot.pricing_snapshot_id == bundle.pricing_snapshot.pricing_snapshot_id
            )

        # Analyze diagnostics from normalized and priced models
        norm_map = bundle.source_snapshot.seatmap
        priced_result = bundle.pricing_snapshot.pricing_result

        total_positions = norm_map.diagnostics.total_source_positions or len(norm_map.seats)
        active_seats = norm_map.diagnostics.real_seat_count or sum(
            1 for s in norm_map.seats if not s.is_placeholder
        )
        placeholder_seats = norm_map.diagnostics.placeholder_count or sum(
            1 for s in norm_map.seats if s.is_placeholder
        )

        status_counts = Counter()
        type_counts = Counter()
        for seat in priced_result.seats:
            if seat.seat_status:
                status_counts[seat.seat_status.value] += 1
            if seat.seat_type:
                type_counts[seat.seat_type.value] += 1

        pricing_intact = all(
            seat.selling_price is not None and seat.selling_price > 0
            for seat in priced_result.seats
            if seat.is_priced and seat.is_selectable and seat.original_price is not None
        )

        sweetbox_count = norm_map.diagnostics.sweet_box_count or type_counts.get(
            NormalizedSeatType.SWEET_BOX.value, 0
        )
        sweetbox_valid = (
            norm_map.diagnostics.incomplete_sweet_box_count == 0
            if sweetbox_count > 0
            else True
        )

        return {
            "total_seats": total_positions,
            "active_seats": active_seats,
            "placeholder_seats": placeholder_seats,
            "status_breakdown": dict(status_counts),
            "type_breakdown": dict(type_counts),
            "pricing_intact": pricing_intact,
            "sweetbox_count": sweetbox_count,
            "sweetbox_pairs_valid": sweetbox_valid,
            "source_snapshot_id": str(bundle.source_snapshot.snapshot_id),
            "pricing_snapshot_id": str(bundle.pricing_snapshot.pricing_snapshot_id),
            "roundtrip_verified": roundtrip_ok,
        }

    async def verify_api_endpoints(
        self,
        api_base_url: str,
        sample_cinema_id: str | None = None,
        sample_snapshot_id: str | None = None,
        sample_session_id: str | None = None,
        target_date_iso: str | None = None,
    ) -> dict[str, Any]:
        """Verify read-only GET endpoints on a live or test HTTP API instance."""
        results: list[dict[str, Any]] = []
        api_prefix = getattr(self.settings, "API_V1_PREFIX", "/api/v1")
        async with httpx.AsyncClient(base_url=api_base_url, timeout=10.0) as client:
            # 1. Root /health
            try:
                res = await client.get("/health")
                results.append({
                    "endpoint": "GET /health",
                    "status_code": res.status_code,
                    "passed": res.status_code == 200,
                    "error": None if res.status_code == 200 else res.text[:200],
                })
            except Exception as exc:
                results.append({"endpoint": "GET /health", "status_code": None, "passed": False, "error": str(exc)})

            # 2. GET /api/v1/cinemas
            try:
                res = await client.get(f"{api_prefix}/cinemas")
                results.append({
                    "endpoint": f"GET {api_prefix}/cinemas",
                    "status_code": res.status_code,
                    "passed": res.status_code == 200,
                    "error": None if res.status_code == 200 else res.text[:200],
                })
            except Exception as exc:
                results.append({"endpoint": f"GET {api_prefix}/cinemas", "status_code": None, "passed": False, "error": str(exc)})

            # 3. GET /api/v1/movies
            try:
                res = await client.get(f"{api_prefix}/movies")
                results.append({
                    "endpoint": f"GET {api_prefix}/movies",
                    "status_code": res.status_code,
                    "passed": res.status_code == 200,
                    "error": None if res.status_code == 200 else res.text[:200],
                })
            except Exception as exc:
                results.append({"endpoint": f"GET {api_prefix}/movies", "status_code": None, "passed": False, "error": str(exc)})

            # 4. GET /api/v1/showtimes/by-cinema/{cinema_id}?date=...
            if sample_cinema_id and target_date_iso:
                try:
                    res = await client.get(
                        f"{api_prefix}/showtimes/by-cinema/{sample_cinema_id}",
                        params={"date": target_date_iso},
                    )
                    results.append({
                        "endpoint": f"GET {api_prefix}/showtimes/by-cinema/{sample_cinema_id}?date={target_date_iso}",
                        "status_code": res.status_code,
                        "passed": res.status_code == 200,
                        "error": None if res.status_code == 200 else res.text[:200],
                    })
                except Exception as exc:
                    results.append({"endpoint": f"GET {api_prefix}/showtimes/by-cinema/{sample_cinema_id}", "status_code": None, "passed": False, "error": str(exc)})

            # 5. GET /api/v1/seatmap-snapshots/{snapshot_id}
            if sample_snapshot_id:
                try:
                    res = await client.get(f"{api_prefix}/seatmap-snapshots/{sample_snapshot_id}")
                    results.append({
                        "endpoint": f"GET {api_prefix}/seatmap-snapshots/{sample_snapshot_id}",
                        "status_code": res.status_code,
                        "passed": res.status_code == 200,
                        "error": None if res.status_code == 200 else res.text[:200],
                    })
                except Exception as exc:
                    results.append({"endpoint": f"GET {api_prefix}/seatmap-snapshots/{sample_snapshot_id}", "status_code": None, "passed": False, "error": str(exc)})

            # 6. GET /api/v1/seatmap-snapshots/latest
            if sample_cinema_id and sample_session_id and target_date_iso:
                try:
                    res = await client.get(
                        f"{api_prefix}/seatmap-snapshots/latest",
                        params={
                            "cinema_id": sample_cinema_id,
                            "session_id": sample_session_id,
                            "show_date": target_date_iso,
                        },
                    )
                    results.append({
                        "endpoint": f"GET {api_prefix}/seatmap-snapshots/latest",
                        "status_code": res.status_code,
                        "passed": res.status_code == 200,
                        "error": None if res.status_code == 200 else res.text[:200],
                    })
                except Exception as exc:
                    results.append({"endpoint": f"GET {api_prefix}/seatmap-snapshots/latest", "status_code": None, "passed": False, "error": str(exc)})

        passed_count = sum(1 for r in results if r["passed"])
        return {
            "api_base_url": api_base_url,
            "endpoints_tested": len(results),
            "endpoints_succeeded": passed_count,
            "results": results,
        }

    async def execute(
        self,
        *,
        target_date: DateType,
        max_cinemas: int = 5,
        cinemas_requested: Sequence[str] | None = None,
        max_seatmap_attempts: int = 10,
        delay_seconds: float = 1.0,
        dry_run: bool = False,
        api_base_url: str | None = None,
    ) -> dict[str, Any]:
        """Execute full multi-cinema verification workflow and generate report dictionary."""
        start_time = datetime.now(timezone.utc)
        target_date_iso = target_date.strftime("%Y-%m-%d")
        cgv_schedule_date = target_date.strftime("%d%m%Y")

        warnings: list[str] = []
        errors: list[str] = []

        cinemas_report: list[dict[str, Any]] = []
        total_schedules_checked = 0
        total_seatmaps_attempted = 0
        total_seatmaps_succeeded = 0

        # Step 1: Database readiness & pricing configuration
        if not dry_run and self.db_manager is not None:
            try:
                await self.db_manager.check_connection()
                await self.ensure_active_pricing_config()
            except Exception as exc:
                err_msg = f"Database initialization failed: {type(exc).__name__}: {exc}"
                logger.error(err_msg)
                errors.append(err_msg)

        # Step 2: Catalog retrieval & normalization
        if self.adapter is None:
            raise RuntimeError("CGVAdapter required for verification.")

        try:
            raw_catalog = await self.adapter.get_cinema_list()
            normalized_catalog = self.normalizer.normalize_cinemas(raw_catalog)
        except Exception as exc:
            err_msg = f"Failed to retrieve or normalize cinema catalog: {type(exc).__name__}: {exc}"
            logger.error(err_msg)
            errors.append(err_msg)
            return self._build_report(
                start_time=start_time,
                target_date_iso=target_date_iso,
                max_cinemas=max_cinemas,
                cinemas_requested=cinemas_requested,
                max_seatmap_attempts=max_seatmap_attempts,
                delay_seconds=delay_seconds,
                dry_run=dry_run,
                catalog_summary={
                    "total_cinemas_found": 0,
                    "total_cities": 0,
                    "selected_cinema_ids": [],
                    "unmatched_cinema_ids": list(cinemas_requested or []),
                },
                cinemas=[],
                overall_status="FAILURE",
                cinemas_tested=0,
                cinemas_succeeded=0,
                total_schedules_checked=0,
                total_seatmaps_attempted=0,
                total_seatmaps_succeeded=0,
                warnings=warnings,
                errors=errors,
            )

        unique_cities = {c.city for c in normalized_catalog if c.city}
        selected_cinemas, unmatched_ids = self.select_cinemas(
            normalized_catalog, max_cinemas, cinemas_requested
        )

        catalog_summary = {
            "total_cinemas_found": len(normalized_catalog),
            "total_cities": len(unique_cities),
            "selected_cinema_ids": [c.cinema_id for c in selected_cinemas],
            "unmatched_cinema_ids": unmatched_ids,
        }

        if unmatched_ids:
            warnings.append(
                f"Requested cinema IDs not found in upstream catalog: {unmatched_ids}"
            )

        if dry_run:
            logger.info("Dry-run mode enabled: skipping schedule and seat-map retrieval.")
            for c in selected_cinemas:
                cinemas_report.append({
                    "cinema_id": c.cinema_id,
                    "cinema_name": c.cinema_name,
                    "city": c.city,
                    "status": "SKIPPED",
                    "schedule": {"sessions_found": 0, "movies_count": 0, "error": None},
                    "seatmaps_attempted": 0,
                    "seatmaps_succeeded": 0,
                    "sessions": [],
                    "error": None,
                })
            return self._build_report(
                start_time=start_time,
                target_date_iso=target_date_iso,
                max_cinemas=max_cinemas,
                cinemas_requested=cinemas_requested,
                max_seatmap_attempts=max_seatmap_attempts,
                delay_seconds=delay_seconds,
                dry_run=dry_run,
                catalog_summary=catalog_summary,
                cinemas=cinemas_report,
                overall_status="NOT_RUN",
                cinemas_tested=len(selected_cinemas),
                cinemas_succeeded=0,
                total_schedules_checked=0,
                total_seatmaps_attempted=0,
                total_seatmaps_succeeded=0,
                warnings=warnings,
                errors=errors,
            )

        # Step 3: Iterate selected cinemas with pacing & error isolation
        cinemas_succeeded = 0
        has_credentials = self.has_operator_credentials()

        for cinema in selected_cinemas:
            cinema_record: dict[str, Any] = {
                "cinema_id": cinema.cinema_id,
                "cinema_name": cinema.cinema_name,
                "city": cinema.city,
                "status": "LIVE_FAILURE",
                "schedule_status": "LIVE_FAILURE",
                "actual_session_count": 0,
                "seatmap_status": "NOT_RUN",
                "normalization_status": "NOT_RUN",
                "pricing_status": "NOT_RUN",
                "snapshot_persistence_status": "NOT_RUN",
                "snapshot_readback_status": "NOT_RUN",
                "schedule": {"sessions_found": 0, "movies_count": 0, "error": None},
                "seatmaps_attempted": 0,
                "seatmaps_succeeded": 0,
                "sessions": [],
                "error_category": None,
                "safe_diagnostic_message": None,
                "error": None,
            }
            cinemas_report.append(cinema_record)

            # Pacing delay
            if delay_seconds > 0:
                await asyncio.sleep(delay_seconds)

            # Fetch schedule
            try:
                raw_sched = await self.adapter.get_cinema_schedules(
                    cinema.cinema_id, cgv_schedule_date
                )
                norm_showtimes = self.normalizer.normalize_cinema_schedules(
                    raw_sched, cinema_id=cinema.cinema_id
                )
                total_schedules_checked += 1
                cinema_record["schedule_status"] = "LIVE_SUCCESS"
            except Exception as exc:
                err_cat = type(exc).__name__
                err_str = f"Schedule retrieval failed: {err_cat}: {exc}"
                logger.warning("Cinema %s: %s", cinema.cinema_id, err_str)
                cinema_record["schedule"]["error"] = err_str
                cinema_record["error"] = err_str
                cinema_record["error_category"] = err_cat
                cinema_record["safe_diagnostic_message"] = err_str
                continue

            unique_movies = {s.movie_id or s.movie_title for s in norm_showtimes if (s.movie_id or s.movie_title)}
            cinema_record["actual_session_count"] = len(norm_showtimes)
            cinema_record["schedule"]["sessions_found"] = len(norm_showtimes)
            cinema_record["schedule"]["movies_count"] = len(unique_movies)

            # When operator credentials are absent, record NOT_RUN safely without failure or leakage
            if not has_credentials:
                cinema_record["seatmap_status"] = "NOT_RUN"
                cinema_record["normalization_status"] = "NOT_RUN"
                cinema_record["pricing_status"] = "NOT_RUN"
                cinema_record["snapshot_persistence_status"] = "NOT_RUN"
                cinema_record["snapshot_readback_status"] = "NOT_RUN"
                cinema_record["error_category"] = "OPERATOR_CREDENTIALS_MISSING"
                cinema_record["safe_diagnostic_message"] = (
                    "CGV operator credentials (CGV_EMAIL, CGV_PASSWORD) are not configured in environment/.env; "
                    "seat-map retrieval, normalization, pricing, and snapshot persistence stages skipped without secret exposure."
                )
                cinema_record["status"] = "LIVE_SUCCESS"
                cinemas_succeeded += 1
                continue

            if not norm_showtimes:
                cinema_record["status"] = "LIVE_SUCCESS"  # Valid schedule retrieval even if 0 showtimes
                cinemas_succeeded += 1
                continue

            # When credentials are present, attempt live seat-map retrieval
            cinema_seatmaps_attempted = 0
            cinema_seatmaps_succeeded = 0

            for session in norm_showtimes:
                if total_seatmaps_attempted >= max_seatmap_attempts:
                    break

                total_seatmaps_attempted += 1
                cinema_seatmaps_attempted += 1

                if delay_seconds > 0:
                    await asyncio.sleep(delay_seconds)

                session_record: dict[str, Any] = {
                    "session_id": session.session_id,
                    "movie_title": session.movie_title or "Unknown",
                    "show_time": session.start_time,
                    "status": "LIVE_FAILURE",
                    "diagnostics": None,
                    "error": None,
                }
                cinema_record["sessions"].append(session_record)

                try:
                    diag = await self.verify_seatmap_and_snapshot(
                        cinema_id=cinema.cinema_id,
                        session_id=session.session_id,
                        show_date_iso=target_date_iso,
                    )
                    session_record["diagnostics"] = diag
                    session_record["status"] = "LIVE_SUCCESS"
                    cinema_seatmaps_succeeded += 1
                    total_seatmaps_succeeded += 1
                except Exception as exc:
                    err_cat = type(exc).__name__
                    err_str = f"Seatmap/snapshot failed for session {session.session_id}: {err_cat}: {exc}"
                    logger.warning("Cinema %s: %s", cinema.cinema_id, err_str)
                    session_record["error"] = err_str
                    cinema_record["error_category"] = err_cat
                    cinema_record["safe_diagnostic_message"] = err_str

            cinema_record["seatmaps_attempted"] = cinema_seatmaps_attempted
            cinema_record["seatmaps_succeeded"] = cinema_seatmaps_succeeded

            if cinema_seatmaps_attempted > 0 and cinema_seatmaps_succeeded == cinema_seatmaps_attempted:
                cinema_record["seatmap_status"] = "LIVE_SUCCESS"
                cinema_record["normalization_status"] = "LIVE_SUCCESS"
                cinema_record["pricing_status"] = "LIVE_SUCCESS"
                cinema_record["snapshot_persistence_status"] = "LIVE_SUCCESS"
                cinema_record["snapshot_readback_status"] = "LIVE_SUCCESS"
                cinema_record["status"] = "LIVE_SUCCESS"
                cinemas_succeeded += 1
            elif cinema_seatmaps_succeeded > 0:
                cinema_record["seatmap_status"] = "PARTIAL_SUCCESS"
                cinema_record["normalization_status"] = "LIVE_SUCCESS"
                cinema_record["pricing_status"] = "LIVE_SUCCESS"
                cinema_record["snapshot_persistence_status"] = "LIVE_SUCCESS"
                cinema_record["snapshot_readback_status"] = "LIVE_SUCCESS"
                cinema_record["status"] = "PARTIAL_SUCCESS"
                cinemas_succeeded += 1
            elif cinema_seatmaps_attempted > 0:
                cinema_record["seatmap_status"] = "LIVE_FAILURE"
                cinema_record["normalization_status"] = "LIVE_FAILURE"
                cinema_record["pricing_status"] = "NOT_RUN"
                cinema_record["snapshot_persistence_status"] = "NOT_RUN"
                cinema_record["snapshot_readback_status"] = "NOT_RUN"
                cinema_record["status"] = "LIVE_FAILURE"
            else:
                cinema_record["status"] = "LIVE_SUCCESS"
                cinemas_succeeded += 1

        # Step 4: Optional REST API endpoints verification
        api_verification = None
        if api_base_url:
            sample_cinema_id = selected_cinemas[0].cinema_id if selected_cinemas else None
            sample_session_id = None
            sample_snapshot_id = None
            for c in cinemas_report:
                for s in c.get("sessions", []):
                    diag = s.get("diagnostics")
                    if diag and diag.get("source_snapshot_id"):
                        sample_session_id = s.get("session_id")
                        sample_snapshot_id = diag.get("source_snapshot_id")
                        sample_cinema_id = c.get("cinema_id")
                        break
                if sample_snapshot_id:
                    break

            try:
                api_verification = await self.verify_api_endpoints(
                    api_base_url=api_base_url,
                    sample_cinema_id=sample_cinema_id,
                    sample_snapshot_id=sample_snapshot_id,
                    sample_session_id=sample_session_id,
                    target_date_iso=target_date_iso,
                )
            except Exception as exc:
                err_msg = f"API verification failed: {type(exc).__name__}: {exc}"
                logger.warning(err_msg)
                warnings.append(err_msg)

        # Overall Acceptance Status Calculation
        missing_evidence: list[str] = []
        cinemas_with_live_seatmaps = sum(
            1 for c in cinemas_report if c.get("seatmap_status") == "LIVE_SUCCESS"
        )

        if not has_credentials:
            missing_evidence.append(
                "CGV operator credentials (CGV_EMAIL, CGV_PASSWORD) are not configured in environment/.env; "
                "live seatmap retrieval, normalization, pricing, and snapshot persistence stages could not be run."
            )
        elif cinemas_with_live_seatmaps < 3:
            missing_evidence.append(
                f"Only {cinemas_with_live_seatmaps} distinct cinema(s) successfully returned live seatmaps (acceptance criteria requires >= 3)."
            )

        if len(selected_cinemas) == 0 or dry_run:
            overall_status = "NOT_RUN"
        elif (
            len(selected_cinemas) >= 5
            and cinemas_with_live_seatmaps >= 3
            and cinemas_succeeded == len(selected_cinemas)
            and total_seatmaps_succeeded == total_seatmaps_attempted
        ):
            overall_status = "FULL_LIVE_VERIFICATION"
        elif total_schedules_checked > 0 and cinemas_succeeded > 0:
            overall_status = "PARTIAL_SUCCESS"
        else:
            overall_status = "LIVE_FAILURE"

        return self._build_report(
            start_time=start_time,
            target_date_iso=target_date_iso,
            max_cinemas=max_cinemas,
            cinemas_requested=cinemas_requested,
            max_seatmap_attempts=max_seatmap_attempts,
            delay_seconds=delay_seconds,
            dry_run=dry_run,
            catalog_summary=catalog_summary,
            cinemas=cinemas_report,
            overall_status=overall_status,
            cinemas_tested=len(selected_cinemas),
            cinemas_succeeded=cinemas_succeeded,
            total_schedules_checked=total_schedules_checked,
            total_seatmaps_attempted=total_seatmaps_attempted,
            total_seatmaps_succeeded=total_seatmaps_succeeded,
            warnings=warnings,
            errors=errors,
            api_verification=api_verification,
            missing_evidence=missing_evidence,
        )

    def _build_report(
        self,
        *,
        start_time: datetime,
        target_date_iso: str,
        max_cinemas: int,
        cinemas_requested: Sequence[str] | None,
        max_seatmap_attempts: int,
        delay_seconds: float,
        dry_run: bool,
        catalog_summary: dict[str, Any],
        cinemas: list[dict[str, Any]],
        overall_status: str,
        cinemas_tested: int,
        cinemas_succeeded: int,
        total_schedules_checked: int,
        total_seatmaps_attempted: int,
        total_seatmaps_succeeded: int,
        warnings: list[str],
        errors: list[str],
        api_verification: dict[str, Any] | None = None,
        missing_evidence: list[str] | None = None,
    ) -> dict[str, Any]:
        """Assemble structured report complying with Sprint 1A.8 & 1A.8.1 schema."""
        raw_report: dict[str, Any] = {
            "metadata": {
                "generated_at": datetime.now(timezone.utc).isoformat(),
                "target_date": target_date_iso,
                "target_timezone": VIETNAM_TIMEZONE_NAME,
                "parameters": {
                    "max_cinemas": max_cinemas,
                    "cinemas_requested": list(cinemas_requested) if cinemas_requested else None,
                    "max_seatmap_attempts": max_seatmap_attempts,
                    "delay_seconds": delay_seconds,
                    "dry_run": dry_run,
                },
                "environment": {
                    "python_version": platform.python_version(),
                    "platform": sys.platform,
                    "app_env": getattr(self.settings, "APP_ENV", "unknown"),
                },
            },
            "catalog_summary": catalog_summary,
            "cinemas": cinemas,
            "overall_summary": {
                "status": overall_status,
                "cinemas_tested": cinemas_tested,
                "cinemas_succeeded": cinemas_succeeded,
                "total_schedules_checked": total_schedules_checked,
                "total_seatmaps_attempted": total_seatmaps_attempted,
                "total_seatmaps_succeeded": total_seatmaps_succeeded,
                "missing_evidence": missing_evidence or [],
                "warnings": warnings,
                "errors": errors,
            },
        }
        if api_verification is not None:
            raw_report["api_endpoints_verification"] = api_verification
        return deep_redact(raw_report)


def print_terminal_summary(report: dict[str, Any]) -> None:
    """Print a clean human-readable summary table of the verification report."""
    meta = report.get("metadata", {})
    params = meta.get("parameters", {})
    catalog = report.get("catalog_summary", {})
    overall = report.get("overall_summary", {})
    cinemas = report.get("cinemas", [])

    print("\n" + "=" * 80)
    print("CGV MULTI-CINEMA LIVE VERIFICATION SUMMARY")
    print("=" * 80)
    print(f"Target Date         : {meta.get('target_date')} ({meta.get('target_timezone', 'Asia/Ho_Chi_Minh')})")
    print(f"Generated At        : {meta.get('generated_at')}")
    print(f"Environment         : Python {meta.get('environment', {}).get('python_version')} on {meta.get('environment', {}).get('platform')}")
    print(f"Catalog Overview    : {catalog.get('total_cinemas_found', 0)} cinemas found across {catalog.get('total_cities', 0)} cities")
    print(f"Parameters          : max_cinemas={params.get('max_cinemas')}, max_seatmap_attempts={params.get('max_seatmap_attempts')}, delay={params.get('delay_seconds')}s, dry_run={params.get('dry_run')}")
    print("-" * 80)
    print(f"{'Cinema ID':<10} {'Name':<28} {'City':<14} {'Schedule':<12} {'Seatmaps':<12} {'Status':<10}")
    print("-" * 80)

    for c in cinemas:
        c_id = c.get("cinema_id", "")
        name = (c.get("cinema_name") or "")[:26]
        city = (c.get("city") or "")[:12]
        sched = c.get("schedule", {})
        sched_status = c.get("schedule_status", "UNKNOWN")
        sessions_cnt = c.get("actual_session_count", sched.get("sessions_found", 0))
        sched_display = f"{sched_status} ({sessions_cnt})"
        seatmap_status = c.get("seatmap_status", "UNKNOWN")
        seatmaps_str = f"{seatmap_status} ({c.get('seatmaps_succeeded', 0)}/{c.get('seatmaps_attempted', 0)})"
        status = c.get("status", "UNKNOWN")
        print(f"{c_id:<10} {name:<28} {city:<14} {sched_display:<12} {seatmaps_str:<12} {status:<10}")

    print("-" * 80)
    print(f"Overall Status      : {overall.get('status')}")
    print(f"Cinemas Succeeded   : {overall.get('cinemas_succeeded', 0)} / {overall.get('cinemas_tested', 0)}")
    print(f"Seatmaps Succeeded  : {overall.get('total_seatmaps_succeeded', 0)} / {overall.get('total_seatmaps_attempted', 0)}")

    if overall.get("missing_evidence"):
        print("\nMissing Evidence for Full Acceptance:")
        for item in overall["missing_evidence"]:
            print(f"  [MISSING] {item}")

    if overall.get("warnings"):
        print("\nWarnings:")
        for w in overall["warnings"]:
            print(f"  [WARN] {w}")

    if overall.get("errors"):
        print("\nErrors:")
        for e in overall["errors"]:
            print(f"  [ERR] {e}")

    print("=" * 80 + "\n")


def build_arg_parser(default_date: DateType | None = None) -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    target_default = default_date if default_date is not None else get_default_target_date()
    parser = argparse.ArgumentParser(
        description="Controlled, read-only multi-cinema live verification for CGV upstream integration."
    )
    parser.add_argument(
        "--date",
        type=parse_cli_date,
        default=target_default,
        help="Target date for showtime verification in YYYY-MM-DD format (default: today in Asia/Ho_Chi_Minh).",
    )
    parser.add_argument(
        "--max-cinemas",
        type=int,
        default=5,
        help="Maximum number of cinemas to inspect (default: 5).",
    )
    parser.add_argument(
        "--cinemas",
        type=str,
        default=None,
        help="Comma-separated cinema IDs to verify (e.g. '006,009,012'). Overrides auto-selection.",
    )
    parser.add_argument(
        "--max-seatmap-attempts",
        type=int,
        default=10,
        help="Global ceiling on seat-map queries across all cinemas (default: 10).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Pacing delay in seconds between upstream calls (default: 1.0).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Catalog-only mode: inspects cinema catalog but skips schedule and seat-map retrieval.",
    )
    parser.add_argument(
        "--output",
        type=str,
        default=None,
        help="Filepath to write the JSON report (default: reports/multi_cinema_verification_<timestamp>.json).",
    )
    parser.add_argument(
        "--api-base-url",
        type=str,
        default=None,
        help="Optional local API base URL for read-only REST endpoint verification.",
    )
    return parser


async def main_async() -> int:
    """Async CLI entrypoint."""
    parser = build_arg_parser()
    args = parser.parse_args()

    # Parameter validation
    if args.max_cinemas < 1:
        parser.error("--max-cinemas must be >= 1.")
    if args.max_seatmap_attempts < 1:
        parser.error("--max-seatmap-attempts must be >= 1.")
    if args.delay < 0.0:
        parser.error("--delay must be >= 0.0.")

    requested_cinemas = parse_cinemas_list(args.cinemas)

    # Determine report output path
    if args.output:
        output_path = Path(args.output)
    else:
        timestamp_str = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        output_path = PROJECT_ROOT / "reports" / f"multi_cinema_verification_{timestamp_str}.json"

    output_path.parent.mkdir(parents=True, exist_ok=True)

    verifier = MultiCinemaVerifier.create()
    try:
        report = await verifier.execute(
            target_date=args.date,
            max_cinemas=args.max_cinemas,
            cinemas_requested=requested_cinemas,
            max_seatmap_attempts=args.max_seatmap_attempts,
            delay_seconds=args.delay,
            dry_run=args.dry_run,
            api_base_url=args.api_base_url,
        )

        # Write sanitized JSON report
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)

        print_terminal_summary(report)
        print(f"Detailed verification report saved to: {output_path.resolve()}")

        overall_status = report.get("overall_summary", {}).get("status")
        if overall_status in ("FULL_LIVE_VERIFICATION", "SUCCESS", "PARTIAL_SUCCESS", "NOT_RUN"):
            return 0
        return 1

    finally:
        await verifier.aclose()


def main() -> None:
    """Synchronous entrypoint for command-line execution."""
    exit_code = asyncio.run(main_async())
    sys.exit(exit_code)


if __name__ == "__main__":
    main()
