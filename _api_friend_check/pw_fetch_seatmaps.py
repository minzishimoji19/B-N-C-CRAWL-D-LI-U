"""Script Playwright mở trình duyệt thật (Edge/Chrome) dùng lại session/cookie đã đăng nhập
để tải HTML sơ đồ ghế còn thiếu trong missing_hanoi_clean.json, lưu từng lô vào
_api_friend_check/seatmap_html/ rồi tự động gọi merge_seatmap_batches.py cập nhật
real_room_layouts.json.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_TARGETS_PATH = SCRIPT_DIR / "missing_hanoi_clean.json"
DEFAULT_FULL_TARGETS_PATH = SCRIPT_DIR / "targets_hanoi.json"
DEFAULT_BATCH_DIR = SCRIPT_DIR / "seatmap_html"
DEFAULT_PROFILE_DIR = SCRIPT_DIR / "pw_cgv_profile"
DEFAULT_LAYOUTS_PATH = SCRIPT_DIR / "real_room_layouts.json"
MERGE_SCRIPT_PATH = SCRIPT_DIR / "merge_seatmap_batches.py"
CGV_LOGIN_URL = "https://www.cgv.vn/default/customer/account/login/"


def atomic_save_json(output_path: Path, payload: Any) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, output_path)


def extract_targets(raw_data: Any) -> list[dict[str, Any]]:
    if isinstance(raw_data, list):
        return raw_data
    if isinstance(raw_data, dict):
        for v in raw_data.values():
            if isinstance(v, list):
                return v
    raise ValueError("File targets không chứa mảng JSON hợp lệ.")


def load_existing_room_keys(layouts_path: Path) -> set[tuple[str, str]]:
    if not layouts_path.is_file():
        return set()
    try:
        data = json.loads(layouts_path.read_text(encoding="utf-8"))
        cinemas = data.get("cinemas", {})
        keys: set[tuple[str, str]] = set()
        for cid, cinfo in cinemas.items():
            for rname in (cinfo or {}).get("rooms", {}).keys():
                keys.add((str(cid).strip(), str(rname).strip()))
        return keys
    except Exception:
        return set()


def is_waf_rejected(status: int | None, body_text: str) -> bool:
    if status == 403:
        return True
    return bool(
        re.search(r"request rejected|the requested url was rejected", body_text or "", re.I)
    )


def compact_html(raw: str) -> str:
    return re.sub(r"\s+", " ", raw or "").strip()


def run_crawler(args: argparse.Namespace) -> int:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "Lỗi: Chưa cài gói 'playwright'. Hãy chạy lệnh sau trước:\n"
            f'  "{sys.executable}" -m pip install playwright',
            file=sys.stderr,
        )
        return 1

    targets_path = Path(args.targets).resolve()
    batch_dir = Path(args.batch_dir).resolve()
    profile_dir = Path(args.profile_dir).resolve()
    layouts_path = Path(args.layouts).resolve()

    if not targets_path.is_file():
        print(f"Lỗi: Không tìm thấy file targets '{targets_path}'.", file=sys.stderr)
        return 1

    all_targets = extract_targets(json.loads(targets_path.read_text(encoding="utf-8")))
    existing_keys = set() if args.force else load_existing_room_keys(layouts_path)
    pending = [
        t
        for t in all_targets
        if (str(t.get("cinema_id", "")).strip(), str(t.get("room_name", "")).strip())
        not in existing_keys
    ]

    print(
        f"Targets: {len(all_targets)} | Đã có trong real_room_layouts.json: "
        f"{len(all_targets) - len(pending)} | Cần quét: {len(pending)}"
    )
    if not pending:
        print("Không còn phòng nào cần tải.")
        return 0

    batch_dir.mkdir(parents=True, exist_ok=True)
    profile_dir.mkdir(parents=True, exist_ok=True)
    run_ts = datetime.now().strftime("%Y%m%d_%H%M%S")

    batch: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    batch_no = 1
    ok_count = 0
    waf_streak = 0

    def flush_batch() -> None:
        nonlocal batch, batch_no
        if not batch:
            return
        out_file = batch_dir / f"cgv_pw_{run_ts}_b{batch_no:02d}.json"
        atomic_save_json(out_file, batch)
        print(f"  -> Đã lưu lô {len(batch)} phòng: {out_file.name}")
        batch = []
        batch_no += 1

    launch_kwargs: dict[str, Any] = {
        "user_data_dir": str(profile_dir),
        "headless": False,
        "viewport": {"width": 1280, "height": 840},
        "args": ["--disable-blink-features=AutomationControlled"],
    }
    if args.channel and args.channel != "chromium":
        launch_kwargs["channel"] = args.channel

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(**launch_kwargs)
        try:
            page = context.pages[0] if context.pages else context.new_page()

            if not args.no_wait_login:
                print(f"\nĐang mở trình duyệt tại: {CGV_LOGIN_URL}")
                try:
                    page.goto(CGV_LOGIN_URL, wait_until="domcontentloaded", timeout=30000)
                except Exception as exc:
                    print(f"! Cảnh báo mở trang login: {exc}")
                input(
                    ">>> Hãy đăng nhập tài khoản CGV trên cửa sổ trình duyệt vừa mở "
                    "(hoặc kiểm tra đã đăng nhập sẵn), rồi nhấn Enter tại đây để bắt đầu quét..."
                )

            total = len(pending)
            for idx, t in enumerate(pending, start=1):
                cid = str(t.get("cinema_id", "")).strip()
                cname = str(t.get("cinema_name", "")).strip()
                room_name = str(t.get("room_name", "")).strip()
                url = str(t.get("url", "")).strip()
                did_rest = False

                try:
                    resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    status = resp.status if resp is not None else None
                    page_html = page.content()

                    if is_waf_rejected(status, page_html):
                        waf_streak += 1
                        print(
                            f"[{idx}/{total}] WAF ({status}) {cid}_{room_name} "
                            f"| waf_streak={waf_streak}/{args.max_waf_streak}"
                        )
                        skipped.append({**t, "reason": "waf_rejected", "status": status})
                        if waf_streak >= args.max_waf_streak:
                            print(
                                "Gặp WAF liên tiếp đạt ngưỡng -> lưu dữ liệu đang giữ và dừng an toàn."
                            )
                            break
                    else:
                        waf_streak = 0
                        has_ticketbox = False
                        try:
                            page.wait_for_selector(".ticketbox", timeout=6000)
                            has_ticketbox = True
                        except Exception:
                            has_ticketbox = False

                        if not has_ticketbox:
                            reason = f"http_{status}" if status and status >= 400 else "no_ticketbox_closed_or_expired"
                            skipped.append({**t, "reason": reason, "status": status})
                            print(f"[{idx}/{total}] SKIP {cname} - {room_name} ({reason})")
                        else:
                            snippet = page.evaluate(
                                """() => {
                                    const info = document.querySelector('.product-primary');
                                    const box = document.querySelector('.ticketbox');
                                    if (!box) return '';
                                    return ((info ? info.outerHTML : '') + '\\n' + box.outerHTML);
                                }"""
                            )
                            cleaned = compact_html(snippet)
                            if not cleaned:
                                skipped.append({**t, "reason": "empty_ticketbox", "status": status})
                                print(f"[{idx}/{total}] SKIP {cname} - {room_name} (empty_ticketbox)")
                            else:
                                batch.append({**t, "html": cleaned})
                                ok_count += 1
                                print(
                                    f"[{idx}/{total}] OK (#{ok_count}) {cname} - {room_name} "
                                    f"({len(cleaned) / 1024:.1f} KB)"
                                )

                                if len(batch) >= args.batch_size:
                                    flush_batch()
                                    if idx < total and args.rest_seconds > 0:
                                        print(f"Nghỉ {args.rest_seconds:.0f}s sau {args.batch_size} phòng...")
                                        time.sleep(args.rest_seconds)
                                        did_rest = True
                except KeyboardInterrupt:
                    print("\nĐã nhận Ctrl+C -> lưu dữ liệu hiện có và dừng an toàn.")
                    break
                except Exception as exc:
                    skipped.append({**t, "reason": f"pw_error: {exc}", "status": None})
                    print(f"[{idx}/{total}] SKIP lỗi {cid}_{room_name}: {exc}")

                if not did_rest and idx < total:
                    time.sleep(random.uniform(args.min_delay, args.max_delay))
        finally:
            flush_batch()
            if skipped:
                skipped_path = batch_dir / f"cgv_pw_skipped_{run_ts}.json"
                atomic_save_json(skipped_path, skipped)
                print(f"  -> Đã lưu danh sách SKIP ({len(skipped)} phòng): {skipped_path.name}")
            context.close()

    print(f"\nKết thúc quét: OK={ok_count} phòng | SKIP/WAF={len(skipped)} phòng.")

    if not args.no_auto_merge and MERGE_SCRIPT_PATH.is_file():
        print("\nĐang chạy merge_seatmap_batches.py để cập nhật real_room_layouts.json...")
        merge_cmd = [
            sys.executable,
            str(MERGE_SCRIPT_PATH),
            "--targets",
            str(Path(args.merge_targets).resolve()),
            "--output",
            str(layouts_path),
        ]
        subprocess.run(merge_cmd, check=False)

    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Quét seatmap CGV bằng Playwright (trình duyệt thật) và tự động merge."
    )
    parser.add_argument(
        "--targets",
        default=str(DEFAULT_TARGETS_PATH),
        help="File targets JSON cần quét (mặc định: _api_friend_check/missing_hanoi_clean.json).",
    )
    parser.add_argument(
        "--merge-targets",
        default=str(DEFAULT_FULL_TARGETS_PATH),
        help="File targets tổng để merge_seatmap_batches.py đối chiếu còn thiếu (mặc định: targets_hanoi.json).",
    )
    parser.add_argument(
        "--batch-dir",
        default=str(DEFAULT_BATCH_DIR),
        help="Thư mục lưu các file lô JSON (mặc định: _api_friend_check/seatmap_html).",
    )
    parser.add_argument(
        "--layouts",
        default=str(DEFAULT_LAYOUTS_PATH),
        help="File real_room_layouts.json đích.",
    )
    parser.add_argument(
        "--profile-dir",
        default=str(DEFAULT_PROFILE_DIR),
        help="Thư mục lưu profile/cookie trình duyệt để dùng lại session đã login.",
    )
    parser.add_argument(
        "--channel",
        default="msedge",
        choices=["msedge", "chrome", "chromium"],
        help="Trình duyệt mở bằng Playwright (mặc định: msedge có sẵn trên Windows).",
    )
    parser.add_argument(
        "--min-delay",
        type=float,
        default=6.0,
        help="Delay tối thiểu (giây) giữa mỗi phòng (mặc định: 6.0).",
    )
    parser.add_argument(
        "--max-delay",
        type=float,
        default=10.0,
        help="Delay tối đa (giây) giữa mỗi phòng (mặc định: 10.0).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=15,
        help="Số phòng mỗi file lô JSON (mặc định: 15).",
    )
    parser.add_argument(
        "--rest-seconds",
        type=float,
        default=45.0,
        help="Thời gian nghỉ (giây) sau mỗi lô (mặc định: 45.0).",
    )
    parser.add_argument(
        "--max-waf-streak",
        type=int,
        default=3,
        help="Dừng an toàn nếu gặp WAF liên tiếp N lần (mặc định: 3).",
    )
    parser.add_argument(
        "--no-wait-login",
        action="store_true",
        help="Bỏ qua bước chờ nhấn Enter nếu profile đã đăng nhập sẵn.",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Quét lại cả những phòng đã có trong real_room_layouts.json.",
    )
    parser.add_argument(
        "--no-auto-merge",
        action="store_true",
        help="Không tự động chạy merge_seatmap_batches.py sau khi quét xong.",
    )
    return parser


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if args.min_delay < 0 or args.max_delay < args.min_delay:
        parser.error("--max-delay phải >= --min-delay >= 0")
    return run_crawler(args)


if __name__ == "__main__":
    raise SystemExit(main())
