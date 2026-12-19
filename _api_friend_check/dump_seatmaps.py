"""Script độc lập thu thập ma trận ghế thật của từng phòng vật lý tại các rạp CGV.

Chỉ đọc cấu hình/adapter từ `_api_friend_check/API/CGV3D-main/src`, tuyệt đối không sửa
bất kỳ file nào của backend. Hỗ trợ resume/checkpoint và atomic write sau mỗi phòng.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import sys
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

# Thêm src của CGV3D-main vào sys.path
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
from app.integrations.cgv.exceptions import (
    CGVAuthenticationError,
    CGVConfigurationError,
    CGVConnectionError,
    CGVIntegrationError,
    CGVRequestTimeoutError,
    CGVResponseError,
    CGVUpstreamError,
)
from app.integrations.cgv.models import Seat, SeatMapResponse

DEFAULT_OUTPUT_PATH = SCRIPT_DIR / "real_room_layouts.json"


def normalize_vi_text(text: str | None) -> str:
    """Chuẩn hóa chuỗi tiếng Việt không dấu, chữ thường để so khớp tên tỉnh/thành."""
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFD", str(text))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D").strip().lower()


def is_layout_placeholder(seat: Seat) -> bool:
    """Nhận diện ô trống/lối đi trong ma trận ghế CGV."""
    has_id = bool(seat.id and seat.id.strip())
    has_areacode = bool(seat.areacode and seat.areacode.strip())
    return (
        not has_id
        and not has_areacode
        and seat.status is None
        and seat.seat_type_name is None
        and seat.price is None
        and seat.real_price is None
    )


def _safe_int(value: Any, fallback: int) -> int:
    if value is None:
        return fallback
    raw = str(value).strip()
    if not raw:
        return fallback
    try:
        return int(raw)
    except ValueError:
        return fallback


def normalize_room_seatmap(
    seatmap_resp: SeatMapResponse,
    *,
    sample_session_id: str,
    fetched_at: str | None = None,
) -> dict[str, Any]:
    """Chuẩn hóa SeatMapResponse giữ nguyên tọa độ vật lý, bỏ status và price."""
    ts = fetched_at or datetime.now(timezone.utc).isoformat()
    raw_rows = seatmap_resp.data or []

    rows: list[str] = []
    seats: list[dict[str, Any]] = []
    max_row_slots = 0
    max_col_coord = -1

    for row_idx, raw_row in enumerate(raw_rows):
        row_label = raw_row.label.strip() if raw_row.label else ""
        if row_label:
            rows.append(row_label)

        row_slots = raw_row.seats or []
        if len(row_slots) > max_row_slots:
            max_row_slots = len(row_slots)

        for col_idx, raw_seat in enumerate(row_slots):
            if is_layout_placeholder(raw_seat):
                continue

            row_num = _safe_int(raw_seat.row, row_idx)
            col_num = _safe_int(raw_seat.col, col_idx)
            if col_num > max_col_coord:
                max_col_coord = col_num

            seats.append(
                {
                    "label": row_label,
                    "row": row_num,
                    "col": col_num,
                    "seat_type_name": (raw_seat.seat_type_name or "").strip(),
                    "couple_code": (raw_seat.couple_code or "").strip(),
                    "areacode": (raw_seat.areacode or "").strip(),
                }
            )

    row_count = len(rows) if rows else len(raw_rows)
    col_count = max(max_row_slots, max_col_coord + 1 if max_col_coord >= 0 else 0)

    return {
        "fetched_at": ts,
        "sample_session_id": str(sample_session_id),
        "row_count": row_count,
        "col_count": col_count,
        "rows": rows,
        "seats": seats,
    }


def load_checkpoint(output_path: Path) -> dict[str, Any]:
    """Đọc real_room_layouts.json hiện có để hỗ trợ resume."""
    if not output_path.is_file():
        return {
            "schema_version": 1,
            "updated_at": None,
            "cinemas": {},
        }

    try:
        with output_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not isinstance(data.get("cinemas"), dict):
            raise ValueError("Invalid checkpoint structure")
        return data
    except Exception as exc:
        raise RuntimeError(f"Không thể đọc file checkpoint '{output_path}': {exc}") from exc


def atomic_save_json(output_path: Path, payload: dict[str, Any]) -> None:
    """Ghi JSON an toàn (atomic write) qua file tạm cùng thư mục rồi os.replace."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, output_path)


async def perform_login(adapter: CGVAdapter, email: str, password: str) -> tuple[str, str]:
    """Đăng nhập CGV và trả về (customer_id, u_token)."""
    resp = await adapter.login(email=email, password=password)
    if resp.errors or resp.data is None:
        detail = "; ".join(str(e.detail) for e in (resp.errors or [])) or "Không có dữ liệu login"
        raise CGVAuthenticationError(f"Đăng nhập CGV thất bại: {detail}")

    customer_id = str(resp.data.entity_id or "").strip()
    u_token = str(resp.data.access_token or "").strip()
    if not customer_id or not u_token:
        raise CGVAuthenticationError("Login response thiếu entity_id hoặc access_token.")
    return customer_id, u_token


async def collect_unique_rooms_for_cinema(
    adapter: CGVAdapter,
    cinema_id: str,
    days: int,
) -> dict[str, dict[str, str]]:
    """Quét lịch chiếu N ngày tới để gom danh sách tất cả các room duy nhất của 1 rạp."""
    unique_rooms: dict[str, dict[str, str]] = {}
    today = datetime.now()

    for offset in range(days):
        target_dt = today + timedelta(days=offset)
        cgv_date = target_dt.strftime("%d%m%Y")
        yyyymmdd = target_dt.strftime("%Y%m%d")

        try:
            schedule_resp = await adapter.get_cinema_schedules(
                cinema_id=cinema_id, date=cgv_date
            )
        except CGVIntegrationError as exc:
            print(f"  ! Cảnh báo lỗi lịch chiếu {cinema_id} ngày {cgv_date}: {exc}")
            continue

        for day_sched in schedule_resp.data:
            for movie in day_sched.movies:
                for lang in movie.languages:
                    for session in lang.sessions:
                        room_name = (session.room or "").strip()
                        if not room_name:
                            continue

                        candidate = {
                            "session_id": str(session.id),
                            "seatmap_date": yyyymmdd,
                            "time": session.time,
                            "is_booking": "1" if session.is_booking else "0",
                        }
                        existing = unique_rooms.get(room_name)
                        if existing is None or (
                            existing["is_booking"] == "0" and candidate["is_booking"] == "1"
                        ):
                            unique_rooms[room_name] = candidate

        if offset < days - 1:
            await asyncio.sleep(random.uniform(0.25, 0.5))

    return unique_rooms


async def run_dump(args: argparse.Namespace) -> int:
    output_path = Path(args.output).resolve()
    checkpoint = load_checkpoint(output_path)
    cinemas_store: dict[str, Any] = checkpoint.setdefault("cinemas", {})

    settings = Settings()
    if not settings.CGV_SIGNATURE_SECRET_KEY:
        print(
            "Lỗi: Thiếu CGV_SIGNATURE_SECRET_KEY trong môi trường hoặc .env của CGV3D-main.",
            file=sys.stderr,
        )
        return 1

    cgv_email = (os.getenv("CGV_EMAIL") or settings.CGV_EMAIL or "").strip()
    cgv_password = (os.getenv("CGV_PASSWORD") or settings.CGV_PASSWORD or "").strip()
    if not cgv_email or not cgv_password:
        print(
            "Lỗi: Thiếu biến môi trường CGV_EMAIL hoặc CGV_PASSWORD (không hardcode).",
            file=sys.stderr,
        )
        return 1

    async with CGVAdapter(settings) as adapter:
        print("Đang lấy danh sách cụm rạp CGV từ get_cinema_list()...")
        cinema_list_resp = await adapter.get_cinema_list()

        target_cinemas: list[dict[str, str]] = []
        city_query_norm = normalize_vi_text(args.city) if args.city else ""

        for city_group in cinema_list_resp.data:
            city_name_norm = normalize_vi_text(city_group.name)
            for c in city_group.cinemas:
                cid = str(c.id).strip()
                if args.cinema_id and cid != str(args.cinema_id).strip():
                    continue
                if args.city and city_query_norm not in city_name_norm and city_name_norm not in city_query_norm:
                    continue
                target_cinemas.append(
                    {
                        "cinema_id": cid,
                        "cinema_name": c.name.strip(),
                        "city": city_group.name.strip(),
                    }
                )

        if not target_cinemas:
            print("Không tìm thấy rạp nào khớp điều kiện lọc.", file=sys.stderr)
            return 1

        print(f"Đã chọn {len(target_cinemas)} rạp để quét phòng chiếu ({args.days} ngày tới).")

        # Gom danh sách phòng cần lấy cho từng rạp
        pending_tasks: list[dict[str, Any]] = []
        skipped_count = 0

        for c_info in target_cinemas:
            cid = c_info["cinema_id"]
            cname = c_info["cinema_name"]
            unique_rooms = await collect_unique_rooms_for_cinema(adapter, cid, args.days)

            existing_cinema_entry = cinemas_store.get(cid, {})
            existing_rooms = existing_cinema_entry.get("rooms", {})

            if not unique_rooms:
                print(f"- {cname} ({cid}): Không có suất chiếu trong {args.days} ngày tới.")
                continue

            cinema_pending = 0
            for room_name in sorted(unique_rooms.keys()):
                if not args.force and room_name in existing_rooms:
                    skipped_count += 1
                    continue
                cinema_pending += 1
                pending_tasks.append(
                    {
                        "cinema_id": cid,
                        "cinema_name": cname,
                        "room_name": room_name,
                        "session_id": unique_rooms[room_name]["session_id"],
                        "seatmap_date": unique_rooms[room_name]["seatmap_date"],
                    }
                )

            print(
                f"- {cname} ({cid}): {len(unique_rooms)} phòng duy nhất "
                f"({cinema_pending} phòng cần tải mới)"
            )

        if not pending_tasks:
            print(
                f"\nHoàn tất: Không có phòng mới cần tải (đã bỏ qua {skipped_count} phòng có sẵn)."
            )
            return 0

        print(f"\nĐang đăng nhập CGV với tài khoản {cgv_email[:3]}***...")
        try:
            customer_id, u_token = await perform_login(adapter, cgv_email, cgv_password)
            print("Đăng nhập CGV thành công.")
        except (CGVAuthenticationError, CGVConfigurationError, CGVIntegrationError) as exc:
            print(f"Đăng nhập CGV thất bại: {exc}", file=sys.stderr)
            return 1

        total = len(pending_tasks)
        success_count = 0
        error_count = 0
        consecutive_errors = 0

        for idx, task in enumerate(pending_tasks, start=1):
            cid = task["cinema_id"]
            cname = task["cinema_name"]
            room_name = task["room_name"]
            session_id = task["session_id"]
            seatmap_date = task["seatmap_date"]

            if idx > 1:
                await asyncio.sleep(random.uniform(args.min_delay, args.max_delay))

            seatmap_resp: SeatMapResponse | None = None
            reauth_attempted = False

            while True:
                try:
                    seatmap_resp = await adapter.get_seatmap(
                        cinema_id=cid,
                        customer_id=customer_id,
                        u_token=u_token,
                        date=seatmap_date,
                        session_id=session_id,
                    )
                    break
                except CGVAuthenticationError as exc:
                    if not reauth_attempted:
                        reauth_attempted = True
                        print(
                            f"[{idx}/{total}] {cname} - {room_name}: Token hết hạn/401, đang login lại..."
                        )
                        try:
                            customer_id, u_token = await perform_login(
                                adapter, cgv_email, cgv_password
                            )
                            continue
                        except CGVIntegrationError as login_exc:
                            print(
                                f"[{idx}/{total}] {cname} - {room_name}: Login lại thất bại ({login_exc})."
                            )
                            seatmap_resp = None
                            break
                    print(f"[{idx}/{total}] {cname} - {room_name}: Lỗi xác thực ({exc}).")
                    seatmap_resp = None
                    break
                except (
                    CGVUpstreamError,
                    CGVResponseError,
                    CGVConnectionError,
                    CGVRequestTimeoutError,
                    CGVIntegrationError,
                ) as exc:
                    print(f"[{idx}/{total}] {cname} - {room_name}: LỖI ({exc})")
                    seatmap_resp = None
                    break

            if seatmap_resp is None:
                error_count += 1
                consecutive_errors += 1
                if consecutive_errors >= args.max_consecutive_errors:
                    print(
                        f"\nDừng an toàn do lỗi liên tiếp {consecutive_errors} lần "
                        f"(đã lưu {success_count} phòng trước đó vào {output_path}).",
                        file=sys.stderr,
                    )
                    return 2
                continue

            consecutive_errors = 0
            normalized_room = normalize_room_seatmap(
                seatmap_resp, sample_session_id=session_id
            )

            cinema_bucket = cinemas_store.setdefault(
                cid, {"cinema_name": cname, "rooms": {}}
            )
            cinema_bucket["cinema_name"] = cname
            cinema_bucket.setdefault("rooms", {})[room_name] = normalized_room
            checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()

            atomic_save_json(output_path, checkpoint)
            success_count += 1

            print(
                f"[{idx}/{total}] {cname} - {room_name}: "
                f"{len(normalized_room['seats'])} seats "
                f"({normalized_room['row_count']} rows x {normalized_room['col_count']} cols)"
            )

        print(
            f"\nTổng kết: Thành công {success_count} phòng | Bỏ qua {skipped_count} | "
            f"Lỗi {error_count} -> {output_path}"
        )
        return 0 if error_count == 0 else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Thu thập ma trận ghế thật của từng phòng vật lý tại các rạp CGV."
    )
    target_group = parser.add_mutually_exclusive_group(required=True)
    target_group.add_argument(
        "--cinema-id",
        help="ID cụm rạp CGV cần lấy (ví dụ: 006, 001).",
    )
    target_group.add_argument(
        "--city",
        help='Tên tỉnh/thành phố cần lấy toàn bộ rạp (ví dụ: "Hà Nội").',
    )
    target_group.add_argument(
        "--all",
        action="store_true",
        help="Quét toàn bộ cụm rạp từ get_cinema_list.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=5,
        help="Số ngày lịch chiếu cần quét để gom đủ phòng duy nhất (mặc định: 5).",
    )
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_PATH),
        help="Đường dẫn file JSON đầu ra (mặc định: _api_friend_check/real_room_layouts.json).",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Ghi đè lại cả những phòng đã có trong real_room_layouts.json.",
    )
    parser.add_argument(
        "--min-delay",
        type=float,
        default=2.5,
        help="Thời gian nghỉ tối thiểu (giây) giữa các lần gọi get_seatmap (mặc định: 2.5).",
    )
    parser.add_argument(
        "--max-delay",
        type=float,
        default=4.0,
        help="Thời gian nghỉ tối đa (giây) giữa các lần gọi get_seatmap (mặc định: 4.0).",
    )
    parser.add_argument(
        "--max-consecutive-errors",
        type=int,
        default=5,
        help="Dừng an toàn nếu gặp lỗi liên tiếp N lần (mặc định: 5).",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.days < 1:
        parser.error("--days phải >= 1")
    if args.min_delay < 0 or args.max_delay < args.min_delay:
        parser.error("--max-delay phải >= --min-delay >= 0")
    return asyncio.run(run_dump(args))


if __name__ == "__main__":
    raise SystemExit(main())
