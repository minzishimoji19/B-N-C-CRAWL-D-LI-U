"""Script độc lập parse file HTML seatmap của CGV (hỗ trợ cả file không có đuôi .html)
và gộp (atomic merge) vào `_api_friend_check/real_room_layouts.json` theo đúng cấu trúc
của `dump_seatmaps.py`.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import unicodedata
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_PATH = SCRIPT_DIR / "real_room_layouts.json"
DEFAULT_LOCAL_CINEMAS_API = "http://127.0.0.1:8000/api/v1/cinemas"

CLASS_TO_SEAT_TYPE: dict[str, str] = {
    "seat-standard": "Standard",
    "seat-vip": "VIP",
    "seat-vipprime": "VIP",
    "seat-sw": "Sweet Box",
    "seat-couple": "Sweet Box",
    "seat-gold": "Gold Class",
    "seat-bed": "L'amour",
    "seat-sofa": "Cine & Living",
    "seat-beanbag": "Cine & Foret",
    "seat-4d": "4DX",
    "seat-deluxe": "Deluxe",
}

ZONE_TO_SEAT_TYPE: dict[str, str] = {
    "thuong": "Standard",
    "standard": "Standard",
    "vip": "VIP",
    "vip prime": "VIP",
    "sweetbox": "Sweet Box",
    "sweet box": "Sweet Box",
    "gold class": "Gold Class",
    "l'amour": "L'amour",
    "lamour": "L'amour",
    "cine & living": "Cine & Living",
    "cine & foret": "Cine & Foret",
    "4dx": "4DX",
    "deluxe": "Deluxe",
}


def normalize_vi_text(text: str | None) -> str:
    if not text:
        return ""
    decomposed = unicodedata.normalize("NFD", str(text))
    stripped = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    return stripped.replace("đ", "d").replace("Đ", "D").strip().lower()


def slugify_cinema_name(name: str) -> str:
    norm = normalize_vi_text(name)
    slug = re.sub(r"[^a-z0-9]+", "-", norm).strip("-")
    return slug or "unknown-cinema"


class CGVTicketboxParser(HTMLParser):
    """Parser trích xuất các hàng <div class='row'> và ô <div class='seat ...'> trong <div class='ticketbox'>."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.in_ticketbox = False
        self.tb_depth = 0
        self.in_row = False
        self.row_depth = 0
        self.rows: list[list[dict[str, Any]]] = []
        self.cur_row: list[dict[str, Any]] | None = None
        self.cur_seat: dict[str, Any] | None = None
        self.seat_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "div":
            return
        attr_dict = {k.lower(): (v or "") for k, v in attrs}
        cls_tokens = attr_dict.get("class", "").split()

        if not self.in_ticketbox:
            if "ticketbox" in cls_tokens:
                self.in_ticketbox = True
                self.tb_depth = 1
            return

        self.tb_depth += 1

        if not self.in_row and "row" in cls_tokens:
            self.in_row = True
            self.row_depth = 1
            self.cur_row = []
            return

        if self.in_row:
            self.row_depth += 1
            if self.cur_seat is not None:
                self.seat_depth += 1
            elif "seat" in cls_tokens:
                self.cur_seat = {
                    "classes": cls_tokens,
                    "attrs": attr_dict,
                    "text": "",
                }
                self.seat_depth = 1

    def handle_data(self, data: str) -> None:
        if self.cur_seat is not None:
            self.cur_seat["text"] += data

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "div" or not self.in_ticketbox:
            return

        if self.cur_seat is not None:
            self.seat_depth -= 1
            if self.seat_depth == 0:
                self.cur_seat["text"] = re.sub(r"\s+", "", self.cur_seat["text"])
                if self.cur_row is not None:
                    self.cur_row.append(self.cur_seat)
                self.cur_seat = None

        if self.in_row:
            self.row_depth -= 1
            if self.row_depth == 0:
                if self.cur_row is not None:
                    self.rows.append(self.cur_row)
                self.cur_row = None
                self.in_row = False

        self.tb_depth -= 1
        if self.tb_depth == 0:
            self.in_ticketbox = False


def extract_html_metadata(html_text: str) -> dict[str, Any]:
    """Tự động trích xuất tên rạp, tên phòng và tổng số ghế hiển thị trên web CGV."""
    cinema_name = None
    room_name = None
    reported_total_seats = None

    # Dạng chuẩn trên web CGV: <p>CGV Hà Nội Centerpoint | Cinema 1 | Số ghế (<em>38</em>/190)</p>
    m = re.search(
        r"<p[^>]*>\s*([^|<]+?)\s*\|\s*([^|<]+?)\s*\|\s*Số\s*ghế\s*\(\s*(?:<em[^>]*>)?\s*\d+\s*(?:</em>)?\s*/\s*(\d+)\s*\)\s*</p>",
        html_text,
        re.IGNORECASE | re.DOTALL,
    )
    if m:
        cinema_name = re.sub(r"\s+", " ", m.group(1)).strip()
        room_name = re.sub(r"\s+", " ", m.group(2)).strip()
        reported_total_seats = int(m.group(3))

    return {
        "cinema_name": cinema_name,
        "room_name": room_name,
        "reported_total_seats": reported_total_seats,
    }


def resolve_seat_type(classes: list[str], zone_attr: str) -> str:
    for cls in classes:
        if cls in CLASS_TO_SEAT_TYPE:
            return CLASS_TO_SEAT_TYPE[cls]
    zone_norm = normalize_vi_text(zone_attr)
    if zone_norm in ZONE_TO_SEAT_TYPE:
        return ZONE_TO_SEAT_TYPE[zone_norm]
    return ""


def parse_cgv_seatmap_html(
    html_text: str,
    *,
    source_name: str,
) -> dict[str, Any]:
    """Parse HTML seatmap CGV thành payload phòng chuẩn hóa giống dump_seatmaps.py."""
    parser = CGVTicketboxParser()
    parser.feed(html_text)
    parser.close()

    # Lọc các hàng có ít nhất 1 ghế thật (bỏ hàng đệm toàn 'empty' ở đầu/cuối)
    non_empty_rows: list[list[dict[str, Any]]] = []
    for raw_row in parser.rows:
        has_seat = any("empty" not in slot["classes"] for slot in raw_row)
        if has_seat:
            non_empty_rows.append(raw_row)

    if not non_empty_rows:
        raise ValueError(f"Không tìm thấy ghế nào trong <div class='ticketbox'> của '{source_name}'.")

    # Tìm biên cột trái/phải có ghế thật để cắt bỏ cột đệm lề trống 100%
    min_col = min(
        col_idx
        for row in non_empty_rows
        for col_idx, slot in enumerate(row)
        if "empty" not in slot["classes"]
    )
    max_col = max(
        col_idx
        for row in non_empty_rows
        for col_idx, slot in enumerate(row)
        if "empty" not in slot["classes"]
    )

    rows_labels: list[str] = []
    seats: list[dict[str, Any]] = []

    for r_idx, raw_row in enumerate(non_empty_rows):
        row_seats_raw: list[tuple[int, dict[str, Any], str]] = []
        inferred_row_type = ""

        for c_idx in range(min_col, min(max_col + 1, len(raw_row))):
            slot = raw_row[c_idx]
            if "empty" in slot["classes"]:
                continue
            seat_type = resolve_seat_type(slot["classes"], slot["attrs"].get("zone", ""))
            if seat_type and not inferred_row_type:
                inferred_row_type = seat_type
            row_seats_raw.append((c_idx - min_col, slot, seat_type))

        row_label = ""
        for _, slot, _ in row_seats_raw:
            code = slot["text"]
            m_lbl = re.match(r"^([A-Za-z]+)", code)
            if m_lbl:
                row_label = m_lbl.group(1).upper()
                break
        if row_label:
            rows_labels.append(row_label)

        for norm_col, slot, seat_type in row_seats_raw:
            areacode = slot["text"]
            couple_code = (
                slot["attrs"].get("spec")
                or slot["attrs"].get("couple_code")
                or ""
            ).strip()
            final_type = seat_type or inferred_row_type

            seats.append(
                {
                    "label": row_label,
                    "row": r_idx,
                    "col": norm_col,
                    "seat_type_name": final_type,
                    "couple_code": couple_code,
                    "areacode": areacode,
                }
            )

    return {
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "sample_session_id": f"html:{source_name}",
        "row_count": len(non_empty_rows),
        "col_count": (max_col - min_col + 1),
        "rows": rows_labels,
        "seats": seats,
    }


def load_checkpoint(output_path: Path) -> dict[str, Any]:
    if not output_path.is_file():
        return {"schema_version": 1, "updated_at": None, "cinemas": {}}
    with output_path.open("r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or not isinstance(data.get("cinemas"), dict):
        raise ValueError(f"Cấu trúc JSON không hợp lệ trong '{output_path}'.")
    return data


def atomic_save_json(output_path: Path, payload: dict[str, Any]) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = output_path.with_suffix(output_path.suffix + ".tmp")
    with tmp_path.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp_path, output_path)


def fetch_local_cinemas_catalog() -> list[dict[str, Any]]:
    try:
        req = urllib.request.Request(
            DEFAULT_LOCAL_CINEMAS_API,
            headers={"Accept": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            if resp.status != 200:
                return []
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
            items = payload.get("data", {}).get("items", [])
            return items if isinstance(items, list) else []
    except Exception:
        return []


def resolve_cinema_id(
    cinema_name: str,
    checkpoint: dict[str, Any],
    local_catalog: list[dict[str, Any]],
) -> str:
    target_norm = normalize_vi_text(cinema_name)
    for cid, entry in checkpoint.get("cinemas", {}).items():
        if normalize_vi_text(entry.get("cinema_name", "")) == target_norm:
            return str(cid)

    for item in local_catalog:
        if normalize_vi_text(item.get("cinema_name", "")) == target_norm:
            return str(item.get("cinema_id"))

    for item in local_catalog:
        api_norm = normalize_vi_text(item.get("cinema_name", ""))
        if api_norm and (target_norm in api_norm or api_norm in target_norm):
            return str(item.get("cinema_id"))

    return slugify_cinema_name(cinema_name)


def process_file(
    file_path: Path,
    checkpoint: dict[str, Any],
    local_catalog: list[dict[str, Any]],
    *,
    override_cinema_id: str | None = None,
    override_cinema_name: str | None = None,
    override_room_name: str | None = None,
) -> dict[str, Any]:
    html_text = file_path.read_text(encoding="utf-8", errors="ignore")
    meta = extract_html_metadata(html_text)

    cinema_name = (override_cinema_name or meta["cinema_name"] or "").strip()
    room_name = (override_room_name or meta["room_name"] or "").strip()
    if not cinema_name:
        raise ValueError(f"Không trích xuất được tên rạp từ '{file_path}'. Hãy truyền --cinema-name.")
    if not room_name:
        raise ValueError(f"Không trích xuất được tên phòng từ '{file_path}'. Hãy truyền --room-name.")

    cinema_id = (
        override_cinema_id.strip()
        if override_cinema_id and override_cinema_id.strip()
        else resolve_cinema_id(cinema_name, checkpoint, local_catalog)
    )

    room_payload = parse_cgv_seatmap_html(html_text, source_name=file_path.name)
    if meta["reported_total_seats"] is not None:
        room_payload["reported_total_seats"] = meta["reported_total_seats"]

    cinemas_store = checkpoint.setdefault("cinemas", {})
    cinema_bucket = cinemas_store.setdefault(
        cinema_id, {"cinema_name": cinema_name, "rooms": {}}
    )
    cinema_bucket["cinema_name"] = cinema_name
    cinema_bucket.setdefault("rooms", {})[room_name] = room_payload
    checkpoint["updated_at"] = datetime.now(timezone.utc).isoformat()

    return {
        "file": str(file_path),
        "cinema_id": cinema_id,
        "cinema_name": cinema_name,
        "room_name": room_name,
        "row_count": room_payload["row_count"],
        "col_count": room_payload["col_count"],
        "parsed_seats": len(room_payload["seats"]),
        "reported_total_seats": meta["reported_total_seats"],
        "rows": room_payload["rows"],
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Parse HTML seatmap CGV và gộp vào real_room_layouts.json."
    )
    parser.add_argument(
        "input_path",
        help="Đường dẫn tới file HTML seatmap (có hoặc không có đuôi .html) hoặc thư mục chứa nhiều file.",
    )
    parser.add_argument("--cinema-id", help="Ghi đè cinema_id (nếu muốn chỉ định cụ thể).")
    parser.add_argument("--cinema-name", help="Ghi đè tên rạp.")
    parser.add_argument("--room-name", help="Ghi đè tên phòng.")
    parser.add_argument(
        "--output",
        default=str(DEFAULT_OUTPUT_PATH),
        help="Đường dẫn file JSON đầu ra (mặc định: _api_friend_check/real_room_layouts.json).",
    )
    args = parser.parse_args()

    target = Path(args.input_path)
    if not target.exists():
        print(f"Lỗi: Không tìm thấy đường dẫn '{target}'.", file=sys.stderr)
        return 1

    files = (
        sorted(p for p in target.iterdir() if p.is_file() and not p.name.startswith("."))
        if target.is_dir()
        else [target]
    )
    if not files:
        print(f"Không có file nào trong '{target}'.", file=sys.stderr)
        return 1

    output_path = Path(args.output).resolve()
    checkpoint = load_checkpoint(output_path)
    local_catalog = fetch_local_cinemas_catalog()

    for f in files:
        summary = process_file(
            f,
            checkpoint,
            local_catalog,
            override_cinema_id=args.cinema_id,
            override_cinema_name=args.cinema_name,
            override_room_name=args.room_name,
        )
        atomic_save_json(output_path, checkpoint)

        reported = summary["reported_total_seats"]
        diff_note = ""
        if reported is not None and reported != summary["parsed_seats"]:
            diff_note = (
                f" | Web hiển thị tổng: {reported} "
                f"(chênh {reported - summary['parsed_seats']} ô đang để 'seat empty' trong DOM)"
            )
        elif reported is not None:
            diff_note = f" | Khớp 100% tổng {reported} ghế trên web"

        print(
            f"[OK] {summary['cinema_name']} (id={summary['cinema_id']}) - {summary['room_name']}: "
            f"{summary['parsed_seats']} seats ({summary['row_count']} rows x {summary['col_count']} cols)"
            f"{diff_note}"
        )
        print(f"     Rows: {', '.join(summary['rows'])}")

    print(f"\nĐã lưu vào: {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
