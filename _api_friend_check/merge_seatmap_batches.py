"""Quét các file lô JSON tải về từ Chrome Console, gộp vào real_room_layouts.json
(atomic merge, không ghi đè phòng cũ) và xuất danh sách các phòng còn thiếu.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from import_seatmap_html import (
    atomic_save_json,
    extract_html_metadata,
    load_checkpoint,
    parse_cgv_seatmap_html,
)

DEFAULT_OUTPUT_PATH = SCRIPT_DIR / "real_room_layouts.json"
DEFAULT_TARGETS_PATH = SCRIPT_DIR / "targets_hanoi.json"
DEFAULT_MISSING_PATH = SCRIPT_DIR / "missing_hanoi.json"
DEFAULT_SEATMAP_HTML_DIR = SCRIPT_DIR / "seatmap_html"


def discover_batch_json_files(extra_inputs: list[str]) -> list[Path]:
    """Tìm tất cả file JSON lô seatmap ở Downloads, seatmap_html và --input truyền thêm."""
    candidates: list[Path] = []
    seen: set[Path] = set()

    def add_if_valid(p: Path) -> None:
        rp = p.resolve()
        if rp in seen or not rp.is_file() or rp.suffix.lower() != ".json":
            return
        name_l = rp.name.lower()
        if name_l.startswith(("targets_", "missing_")) or name_l == "real_room_layouts.json":
            return
        seen.add(rp)
        candidates.append(rp)

    downloads_dir = Path.home() / "Downloads"
    if downloads_dir.is_dir():
        for pat in ("*cgv*seatmap*.json", "*seatmap*batch*.json"):
            for p in sorted(downloads_dir.glob(pat)):
                add_if_valid(p)

    if DEFAULT_SEATMAP_HTML_DIR.is_dir():
        for p in sorted(DEFAULT_SEATMAP_HTML_DIR.glob("*.json")):
            add_if_valid(p)

    for raw in extra_inputs:
        p = Path(raw)
        if p.is_dir():
            for child in sorted(p.glob("*.json")):
                add_if_valid(child)
        elif p.is_file():
            add_if_valid(p)

    return candidates


def merge_batches(
    batch_files: list[Path],
    checkpoint: dict[str, Any],
) -> dict[str, int]:
    cinemas_store: dict[str, Any] = checkpoint.setdefault("cinemas", {})
    stats = {
        "files_scanned": len(batch_files),
        "items_total": 0,
        "added_new": 0,
        "skipped_existing": 0,
        "invalid_or_waf": 0,
    }

    for bf in batch_files:
        try:
            raw_data = json.loads(bf.read_text(encoding="utf-8", errors="ignore"))
        except Exception as exc:
            print(f"! Bỏ qua file lỗi JSON '{bf.name}': {exc}")
            continue

        if not isinstance(raw_data, list):
            print(f"! Bỏ qua '{bf.name}': không phải mảng JSON.")
            continue

        for entry in raw_data:
            if not isinstance(entry, dict):
                stats["invalid_or_waf"] += 1
                continue
            stats["items_total"] += 1

            cid = str(entry.get("cinema_id") or "").strip()
            cname = str(entry.get("cinema_name") or "").strip()
            room_name = str(entry.get("room_name") or "").strip()
            seq_id = str(entry.get("seq_id") or "").strip()
            html_text = str(entry.get("html") or "")

            if not cid or not room_name or not html_text:
                stats["invalid_or_waf"] += 1
                continue

            existing_rooms = cinemas_store.get(cid, {}).get("rooms", {})
            if room_name in existing_rooms:
                stats["skipped_existing"] += 1
                continue

            try:
                room_payload = parse_cgv_seatmap_html(
                    html_text,
                    source_name=f"batch:{cid}:{room_name}",
                )
            except Exception:
                stats["invalid_or_waf"] += 1
                continue

            if not room_payload.get("seats"):
                stats["invalid_or_waf"] += 1
                continue

            meta = extract_html_metadata(html_text)
            if meta.get("reported_total_seats") is not None:
                room_payload["reported_total_seats"] = meta["reported_total_seats"]
            if seq_id:
                room_payload["sample_session_id"] = seq_id

            cinema_bucket = cinemas_store.setdefault(
                cid, {"cinema_name": cname or meta.get("cinema_name") or cid, "rooms": {}}
            )
            if cname:
                cinema_bucket["cinema_name"] = cname
            cinema_bucket.setdefault("rooms", {})[room_name] = room_payload
            checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()
            stats["added_new"] += 1

    return stats


def build_missing_list(
    targets_path: Path,
    checkpoint: dict[str, Any],
) -> tuple[list[dict[str, Any]], int, int]:
    targets = json.loads(targets_path.read_text(encoding="utf-8"))
    cinemas_store = checkpoint.get("cinemas", {})

    missing: list[dict[str, Any]] = []
    have_count = 0

    for item in targets:
        cid = str(item.get("cinema_id") or "").strip()
        room_name = str(item.get("room_name") or "").strip()
        if room_name in cinemas_store.get(cid, {}).get("rooms", {}):
            have_count += 1
        else:
            missing.append(item)

    return missing, have_count, len(targets)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Gộp các file batch JSON seatmap vào real_room_layouts.json và xuất danh sách còn thiếu."
    )
    parser.add_argument(
        "--input",
        action="append",
        default=[],
        help="File hoặc thư mục bổ sung chứa batch JSON (có thể truyền nhiều lần).",
    )
    parser.add_argument(
        "--targets",
        default=str(DEFAULT_TARGETS_PATH),
        help="File targets cần đối chiếu (mặc định: _api_friend_check/targets_hanoi.json).",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_PATH),
        help="File real_room_layouts.json đích.",
    )
    parser.add_argument(
        "--missing-output",
        default=str(DEFAULT_MISSING_PATH),
        help="File JSON xuất các phòng còn thiếu (mặc định: _api_friend_check/missing_hanoi.json).",
    )
    args = parser.parse_args()

    output_path = Path(args.output).resolve()
    targets_path = Path(args.targets).resolve()
    missing_path = Path(args.missing_output).resolve()

    checkpoint = load_checkpoint(output_path)
    batch_files = discover_batch_json_files(args.input)
    stats = merge_batches(batch_files, checkpoint)

    if stats["added_new"] > 0:
        atomic_save_json(output_path, checkpoint)

    missing, have_count, total_targets = build_missing_list(targets_path, checkpoint)
    atomic_save_json(missing_path, missing)

    print(
        f"Batch JSON quét được: {stats['files_scanned']} file | "
        f"Mới thêm: {stats['added_new']} | Giữ nguyên cũ: {stats['skipped_existing']} | "
        f"Lỗi/WAF bỏ qua: {stats['invalid_or_waf']}"
    )
    print(
        f"Đối chiếu {targets_path.name}: Đã có {have_count}/{total_targets} phòng | "
        f"Còn thiếu: {len(missing)} phòng -> {missing_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
