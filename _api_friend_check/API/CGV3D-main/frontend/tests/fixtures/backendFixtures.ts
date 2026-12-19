/**
 * Representative backend JSON fixtures matching the active FastAPI Pydantic schemas:
 * - `CinemaListApiResponse` (`src/app/schemas/catalog.py`)
 * - `MovieListApiResponse` (`src/app/schemas/catalog.py`)
 * - `ShowtimeListApiResponse` (`src/app/schemas/catalog.py`)
 * - `StaticRoomLayoutListApiResponse` & `StaticRoomLayoutResolutionApiResponse` (`src/app/schemas/room_layouts.py`)
 */

import type {
  CinemaListApiResponseDto,
  MovieListApiResponseDto,
} from "../../src/features/catalog/types/catalog.dto";
import type { ShowtimeListApiResponseDto } from "../../src/features/showtimes/types/showtime.dto";
import type {
  StaticRoomLayoutListApiResponseDto,
  StaticRoomLayoutResolutionApiResponseDto,
  ViewerCoordinateSystemDto,
} from "../../src/features/viewer/types/viewer.dto";

export const SAMPLE_COORDINATE_SYSTEM: ViewerCoordinateSystemDto = {
  handedness: "RIGHT_HANDED",
  up_axis: "+Y",
  forward_axis: "-Z",
  position_unit: "METERS",
  rotation_representation: "UNIT_QUATERNION_XYZW",
  coordinate_space: "MODEL_LOCAL",
  origin_convention: "SCREEN_BOTTOM_CENTER",
  stored_metadata: {
    axes: "Y_UP_RIGHT_HANDED",
    unit: "METERS",
    origin: "SCREEN_BOTTOM_CENTER",
  },
};

export const SAMPLE_CINEMAS_RESPONSE: CinemaListApiResponseDto = {
  data: {
    total: 1,
    items: [
      {
        cinema_id: "006",
        cinema_code: "006",
        cinema_name: "CGV Vincom Center Ba Trieu",
        address: "191 Ba Trieu, Hai Ba Trung, Ha Noi",
        city: "Ha Noi",
        latitude: "21.0114",
        longitude: "105.8494",
        is_gerp: true,
        specials: [
          {
            id: 1,
            code: "IMAX",
            title: "IMAX",
            small_image: "https://example.com/imax_s.png",
            main_image: "https://example.com/imax_m.png",
          },
        ],
      },
    ],
  },
  meta: {
    request_id: "req-cinemas-001",
  },
};

export const SAMPLE_MOVIES_RESPONSE: MovieListApiResponseDto = {
  data: {
    total: 1,
    items: [
      {
        movie_id: "101",
        sku: "MOV_101",
        title: "Inception",
        thumbnail: "https://example.com/poster.jpg",
        release_date: "2026-11-20",
        trailer: null,
        category_id: 1,
        category: "Sci-Fi",
        rating_code: "T16",
        rating_icon: "t16.png",
        duration_minutes: 148,
        is_booking: true,
        is_sneakshow: false,
        is_new: true,
        showing_date: "2026-11-23",
        codes: "2D,IMAX",
      },
    ],
  },
  meta: {
    request_id: "req-movies-001",
  },
};

export const SAMPLE_SHOWTIMES_RESPONSE: ShowtimeListApiResponseDto = {
  data: {
    total: 1,
    query_date: "2026-11-23",
    items: [
      {
        session_id: "3001",
        cinema_id: "006",
        cinema_name: "CGV Vincom Center Ba Trieu",
        city: "Ha Noi",
        movie_id: "101",
        movie_sku: "MOV_101",
        movie_title: "Inception",
        show_date: "2026-11-23",
        start_time: "19:30",
        end_time: "22:00",
        room_name: "Cinema 1",
        theater: "CGV Test",
        format_name: "2D",
        language_code: "2D",
        cinema_type: "Standard",
        showing_type: "Standard",
        remaining_seats: 100,
        is_booking: true,
        showing_date_time: "2026-11-23 19:30:00",
      },
    ],
  },
  meta: {
    request_id: "req-showtimes-001",
  },
};

export const SAMPLE_ROOM_LAYOUTS_RESPONSE: StaticRoomLayoutListApiResponseDto = {
  data: {
    total: 1,
    items: [
      {
        layout_id: "standard-auditorium",
        layout_name: "Phòng Chiếu Tiêu Chuẩn (Standard 2D/3D)",
        description:
          "Cấu hình phòng chiếu bậc thang tiêu chuẩn 14 hàng x 20 ghế.",
        total_seats: 280,
        dimensions: {
          row_count: 14,
          seats_per_row: 20,
          seat_spacing: 0.62,
          row_spacing: 1.05,
          aisle_width: 1.3,
          side_aisle_width: 1.2,
          seat_width: 0.52,
          seat_depth: 0.56,
          seat_height: 0.88,
          first_row_z: -7.5,
          first_row_elevation_y: 0.25,
          row_elevation_step_y: 0.26,
        },
        row_tiers: [
          { from_row_index: 0, to_row_index: 3, seat_type: "STANDARD" },
          { from_row_index: 4, to_row_index: 11, seat_type: "VIP" },
          { from_row_index: 12, to_row_index: 13, seat_type: "SWEETBOX" },
        ],
        is_static_layout: true,
      },
    ],
  },
  meta: {
    request_id: "req-layouts-001",
  },
};

export const SAMPLE_ROOM_LAYOUT_RESOLVE_RESPONSE: StaticRoomLayoutResolutionApiResponseDto =
  {
    data: {
      cinema_id: "006",
      requested_room_name: "Cinema 1",
      requested_format_name: "2D",
      matched_rule: "DEFAULT_STANDARD",
      layout: SAMPLE_ROOM_LAYOUTS_RESPONSE.data.items[0]!,
    },
    meta: {
      request_id: "req-layout-resolve-001",
    },
  };
