"""Local browser-session seat captures.

This endpoint accepts only the small, normalized result produced by the optional
Chrome extension.  It never receives cookies, passwords, or full CGV HTML.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
from threading import Lock

from fastapi import APIRouter, HTTPException, Query, Request, status
from pydantic import BaseModel, Field, field_validator

from app.api.dependencies import get_response_meta
from app.schemas.common import parse_strict_iso_date, validate_identifier

router = APIRouter(prefix="/seatmap-captures", tags=["seatmap-captures"])
_STORE_LOCK = Lock()
_MAX_SEATS = 2_000


class BrowserSeat(BaseModel):
    seat_id: str = Field(min_length=1, max_length=32)
    label: str = Field(min_length=1, max_length=16)
    row: str = Field(min_length=1, max_length=4)
    column: int = Field(ge=1, le=200)
    seat_type: str = Field(default="UNKNOWN", max_length=32)
    status: str = Field(default="UNKNOWN", max_length=32)
    price: int | None = Field(default=None, ge=0, le=10_000_000)
    source_status: str | None = Field(default=None, max_length=64)


class BrowserSeatCapture(BaseModel):
    cinema_id: str
    session_id: str
    show_date: str
    room_label: str | None = Field(default=None, max_length=128)
    captured_at: datetime
    seats: list[BrowserSeat] = Field(min_length=1, max_length=_MAX_SEATS)

    @field_validator("cinema_id", "session_id")
    @classmethod
    def validate_id(cls, value: str) -> str:
        return validate_identifier(value, "identifier")

    @field_validator("show_date")
    @classmethod
    def validate_date(cls, value: str) -> str:
        return parse_strict_iso_date(value, "show_date").isoformat()


def _store_path(request: Request) -> Path:
    root = Path(__file__).resolve().parents[3] / "storage" / "browser-seat-captures"
    root.mkdir(parents=True, exist_ok=True)
    return root / "latest.json"


def _key(cinema_id: str, session_id: str, show_date: str) -> str:
    return f"{cinema_id}|{session_id}|{show_date}"


def _read_store(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def save_browser_seat_capture(request: Request, payload: BrowserSeatCapture):
    """Persist a browser-session capture without requiring CGV credentials."""
    now = datetime.now(timezone.utc)
    capture = payload.model_dump(mode="json")
    capture["captured_at"] = payload.captured_at.astimezone(timezone.utc).isoformat()
    capture["received_at"] = now.isoformat()
    key = _key(payload.cinema_id, payload.session_id, payload.show_date)
    path = _store_path(request)
    with _STORE_LOCK:
        store = _read_store(path)
        store[key] = capture
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(store, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    return {"data": {"key": key, "captured_at": capture["captured_at"], "seat_count": len(payload.seats)}, "meta": get_response_meta(request)}


@router.get("/latest")
async def get_latest_browser_seat_capture(
    request: Request,
    cinema_id: str = Query(...),
    session_id: str = Query(...),
    show_date: str = Query(...),
):
    """Return the latest browser capture for an exact showtime, if present."""
    clean_cinema = validate_identifier(cinema_id, "cinema_id")
    clean_session = validate_identifier(session_id, "session_id")
    clean_date = parse_strict_iso_date(show_date, "show_date").isoformat()
    path = _store_path(request)
    with _STORE_LOCK:
        capture = _read_store(path).get(_key(clean_cinema, clean_session, clean_date))
    if capture is None:
        raise HTTPException(status_code=404, detail="No browser seat capture found")
    return {"data": capture, "meta": get_response_meta(request)}
