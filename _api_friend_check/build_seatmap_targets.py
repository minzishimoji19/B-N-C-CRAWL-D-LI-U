"""Script tạo danh sách URL trang sơ đồ ghế thật của CGV theo từng cặp (cinema_id, room_name).

Chỉ sử dụng các endpoint lịch chiếu công khai (không cần login CGV) và không sửa
bất kỳ file nào trong backend.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
BACKEND_ROOT = SCRIPT_DIR / "API" / "CGV3D-main"
BACKEND_SRC = BACKEND_ROOT / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

try:
    from dotenv import load_dotenv

    for env_candidate in (BACKEND_ROOT / ".env", SCRIPT_DIR / ".env"):
        if env_candidate.is_file():
            load_dotenv(dotenv_path=env_candidate, override=False)
except ImportError:
    pass

from app.core.config import Settings
from app.integrations.cgv.adapter import CGVAdapter
from app.integrations.cgv.exceptions import CGVIntegrationError

DEFAULT_OUTPUT_PATH = SCRIPT_DIR / "seatmap_targets.json"
CGV_SEATMAP_URL_TEMPLATE = (
    "https://www.cgv.vn/default/cinemas/booking/tickets/site/{cinema_id}/seq/{seq_id}/dy/{date_yyyymmdd}"
)


def normalize_vi_text(text: str | None) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFD", str(text))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D").strip().lower()


def atomic_save_json(output_path: Path, payload: Any) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, output_path)


def pick_better_candidate(
    existing: dict[str, Any] | None,
    candidate: dict[str, Any],
) -> dict[str, Any]:
    """Ưu tiên suất đang mở đặt (is_booking=True) và thời gian chiếu gần nhất."""
    if existing is None:
        return candidate
    if candidate["is_booking"] != existing["is_booking"]:
        return candidate if candidate["is_booking"] else existing
    if candidate["sort_key"] < existing["sort_key"]:
        return candidate
    return existing


async def collect_targets_for_cinema(
    adapter: CGVAdapter,
    cinema_info: dict[str, str],
    days: int,
) -> list[dict[str, Any]]:
    cid = cinema_info["cinema_id"]
    cname = cinema_info["cinema_name"]
    city = cinema_info["city"]

    rooms_map: dict[str, dict[str, Any]] = {}
    today = datetime.now()

    for offset in range(days):
        target_dt = today + timedelta(days=offset)
        cgv_date = target_dt.strftime("%d%m%Y")
        yyyymmdd = target_dt.strftime("%Y%m%d")

        try:
            sched_resp = await adapter.get_cinema_schedules(cinema_id=cid, date=cgv_date)
        except CGVIntegrationError as exc:
            print(f"  ! Cảnh báo lỗi lịch chiếu {cid} ngày {cgv_date}: {exc}")
            continue

        for day_sched in sched_resp.data:
            for movie in day_sched.movies:
                for lang in movie.languages:
                    for session in lang.sessions:
                        room_name = (session.room or "").strip()
                        if not room_name:
                            continue

                        seq_id = str(session.id).strip()
                        if not seq_id:
                            continue

                        date_part = (
                            str(session.showing_date_time or "")[:8]
                            if len(str(session.showing_date_time or "")) >= 8
                            else yyyymmdd
                        )
                        sort_key = str(session.showing_date_time or f"{date_part}{session.time.replace(':', '')}")

                        candidate = {
                            "cinema_id": cid,
                            "cinema_name": cname,
                            "city": city,
                            "room_name": room_name,
                            "seq_id": seq_id,
                            "date_yyyymmdd": date_part,
                            "url": CGV_SEATMAP_URL_TEMPLATE.format(
                                cinema_id=cid,
                                seq_id=seq_id,
                                date_yyyymmdd=date_part,
                            ),
                            "is_booking": bool(session.is_booking),
                            "sort_key": sort_key,
                        }
                        rooms_map[room_name] = pick_better_candidate(
                            rooms_map.get(room_name), candidate
                        )

        if offset < days - 1:
            await asyncio.sleep(random.uniform(0.2, 0.4))

    results = []
    for room_name in sorted(rooms_map.keys()):
        item = rooms_map[room_name]
        results.append(
            {
                "cinema_id": item["cinema_id"],
                "cinema_name": item["cinema_name"],
                "city": item["city"],
                "room_name": item["room_name"],
                "seq_id": item["seq_id"],
                "date_yyyymmdd": item["date_yyyymmdd"],
                "url": item["url"],
            }
        )
    return results


async def run_build(args: argparse.Namespace) -> int:
    settings = Settings()
    output_path = Path(args.output).resolve()

    async with CGVAdapter(settings) as adapter:
        print("Đang lấy danh sách cụm rạp CGV công khai...")
        cinema_list_resp = await adapter.get_cinema_list()

        target_cinemas: list[dict[str, str]] = []
        city_query_norm = normalize_vi_text(args.city) if args.city else ""

        for city_group in cinema_list_resp.data:
            city_norm = normalize_vi_text(city_group.name)
            for c in city_group.cinemas:
                cid = str(c.id).strip()
                if args.cinema_id and cid != str(args.cinema_id).strip():
                    continue
                if args.city and city_query_norm not in city_norm and city_norm not in city_query_norm:
                    continue
                target_cinemas.append(
                    {
                        "cinema_id": cid,
                        "cinema_name": c.name.strip(),
                        "city": city_group.name.strip(),
                    }
                )

        if not target_cinemas:
            print("Không tìm thấy cụm rạp nào khớp điều kiện.", file=sys.stderr)
            return 1

        all_targets: list[dict[str, Any]] = []
        for idx, c_info in enumerate(target_cinemas, start=1):
            cinema_targets = await collect_targets_for_cinema(adapter, c_info, args.days)
            all_targets.extend(cinema_targets)
            print(
                f"[{idx}/{len(target_cinemas)}] {c_info['cinema_name']} ({c_info['cinema_id']}): "
                f"{len(cinema_targets)} phòng"
            )

        atomic_save_json(output_path, all_targets)
        print(f"\nTổng cộng: {len(all_targets)} phòng -> {output_path}")
        return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Tạo danh sách URL sơ đồ ghế CGV theo từng phòng vật lý."
    )
    target_group = parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument("--cinema-id", help="Chạy cho 1 rạp (ví dụ: 046).")
    target_group.add_argument("--city", help='Chạy cho 1 tỉnh/thành (ví dụ: "Hà Nội").')
    target_group.add_argument("--all", action="store_true", help="Chạy toàn bộ cụm rạp.")
    parser.add_argument(
        "--days",
        type=int,
        default=5,
        help="Số ngày quét tới để không sót phòng (mặc định: 5).",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_PATH),
        help="Đường dẫn file JSON đầu ra (mặc định: _api_friend_check/seatmap_targets.json).",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days phải >= 1")
    return asyncio.run(run_build(args))


if __name__ == "__main__":
    raise SystemExit(main())
