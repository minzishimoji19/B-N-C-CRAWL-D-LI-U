"""Poll CGV seat snapshots through the existing FastAPI snapshot service.

This worker is deliberately separate from Vite and the customer browser. It
discovers today's/tomorrow's showtimes, keeps only rooms present in
public/data/real_room_layouts.json, and asks the backend to create immutable
seat/pricing snapshots. It is safe to run with --once from Task Scheduler or
continuously with --interval-minutes.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import json
import logging
import time
from datetime import date, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


LOG = logging.getLogger("seat-sync-worker")


def get_json(base_url: str, path: str, timeout: float = 30.0) -> dict:
    request = Request(
        f"{base_url.rstrip('/')}{path}",
        headers={"Accept": "application/json", "User-Agent": "CGV-WB-3d-seat-sync/1.0"},
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def post_json(base_url: str, path: str, payload: dict, timeout: float = 90.0) -> dict:
    body = json.dumps(payload).encode("utf-8")
    request = Request(
        f"{base_url.rstrip('/')}{path}",
        data=body,
        method="POST",
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "CGV-WB-3d-seat-sync/1.0",
        },
    )
    with urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode("utf-8"))


def load_room_keys(layout_path: Path) -> set[tuple[str, str]]:
    data = json.loads(layout_path.read_text(encoding="utf-8"))
    return {
        (str(cinema_id), str(room_name).strip().casefold())
        for cinema_id, cinema in data.items()
        for room_name in (cinema.get("rooms") or {})
    }


def discover_showtimes(base_url: str, target_date: str, room_keys: set[tuple[str, str]]) -> list[dict]:
    cinemas = get_json(base_url, "/api/v1/cinemas").get("data", {}).get("items", [])
    discovered: dict[tuple[str, str, str], dict] = {}
    for cinema in cinemas:
        cinema_id = str(cinema.get("cinema_id") or "").strip()
        if not cinema_id:
            continue
        try:
            response = get_json(
                base_url,
                f"/api/v1/showtimes/by-cinema/{quote(cinema_id, safe='')}?date={quote(target_date)}",
            )
        except (HTTPError, URLError, TimeoutError) as exc:
            LOG.warning("showtime discovery failed cinema=%s: %s", cinema_id, exc)
            continue
        for item in response.get("data", {}).get("items", []):
            session_id = str(item.get("session_id") or "").strip()
            room_name = str(item.get("room_name") or "").strip()
            key = (cinema_id, room_name.casefold())
            if not session_id or key not in room_keys:
                continue
            discovered[(cinema_id, session_id, target_date)] = {
                "cinema_id": cinema_id,
                "session_id": session_id,
                "show_date": target_date,
                "cgv_room_label": room_name,
            }
    return list(discovered.values())


def create_snapshot(base_url: str, payload: dict) -> bool:
    try:
        post_json(base_url, "/api/v1/seatmap-snapshots", payload)
        LOG.info(
            "snapshot created cinema=%s session=%s date=%s room=%s",
            payload["cinema_id"], payload["session_id"], payload["show_date"], payload["cgv_room_label"],
        )
        return True
    except (HTTPError, URLError, TimeoutError) as exc:
        LOG.warning("snapshot failed cinema=%s session=%s: %s", payload["cinema_id"], payload["session_id"], exc)
        return False


def run_once(base_url: str, layout_path: Path, dates: list[str], workers: int) -> tuple[int, int]:
    room_keys = load_room_keys(layout_path)
    all_showtimes: list[dict] = []
    for target_date in dates:
        all_showtimes.extend(discover_showtimes(base_url, target_date, room_keys))
    LOG.info("discovered %d matching showtimes across %d known rooms", len(all_showtimes), len(room_keys))
    succeeded = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        futures = [pool.submit(create_snapshot, base_url, item) for item in all_showtimes]
        for future in concurrent.futures.as_completed(futures):
            succeeded += int(future.result())
    return succeeded, len(all_showtimes)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--api-base", default="http://127.0.0.1:8000")
    parser.add_argument("--layout", default="public/data/real_room_layouts.json")
    parser.add_argument("--interval-minutes", type=int, default=10)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    root = Path(__file__).resolve().parents[1]
    layout_path = (root / args.layout).resolve()

    while True:
        today = date.today()
        try:
            succeeded, total = run_once(
                args.api_base,
                layout_path,
                [(today + timedelta(days=offset)).isoformat() for offset in (0, 1)],
                args.workers,
            )
        except (HTTPError, URLError, TimeoutError) as exc:
            LOG.error("seat sync unavailable: cannot reach backend %s (%s)", args.api_base, exc)
            return 2
        LOG.info("seat sync finished: %d/%d snapshots created", succeeded, total)
        if args.once:
            return 0
        time.sleep(max(1, args.interval_minutes) * 60)


if __name__ == "__main__":
    raise SystemExit(main())
