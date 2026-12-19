/**
 * Read-only API client for static cinema room layout configuration endpoints:
 * - `GET /api/v1/room-layouts`
 * - `GET /api/v1/room-layouts/resolve`
 *
 * NOTE: Strictly retrieves static room layout definitions. Never queries real-time
 * CGV seat availability or creates seatmap snapshots.
 */

import {
  apiClient,
  type ApiClient,
  type ApiSuccessResult,
} from "../../../lib/api/apiClient";
import {
  buildStaticCinemaLayout,
  type StaticCinemaLayout,
} from "../layout/staticCinemaLayout";
import type {
  StaticRoomLayoutDto,
  StaticRoomLayoutListDataDto,
  StaticRoomLayoutResolutionDataDto,
} from "../types/viewer.dto";

export async function fetchStaticRoomLayouts(options?: {
  readonly signal?: AbortSignal | undefined;
  readonly client?: ApiClient | undefined;
}): Promise<ApiSuccessResult<StaticRoomLayoutListDataDto>> {
  const client = options?.client ?? apiClient;
  return client.get<StaticRoomLayoutListDataDto>("/api/v1/room-layouts", {
    signal: options?.signal,
  });
}

export async function resolveStaticRoomLayoutFromApi(
  params: {
    readonly cinemaId?: string | null | undefined;
    readonly roomName?: string | null | undefined;
    readonly formatName?: string | null | undefined;
  },
  options?: {
    readonly signal?: AbortSignal | undefined;
    readonly client?: ApiClient | undefined;
  },
): Promise<ApiSuccessResult<StaticRoomLayoutResolutionDataDto>> {
  const client = options?.client ?? apiClient;
  const search = new URLSearchParams();
  if (params.cinemaId?.trim()) {
    search.set("cinema_id", params.cinemaId.trim());
  }
  if (params.roomName?.trim()) {
    search.set("room_name", params.roomName.trim());
  }
  if (params.formatName?.trim()) {
    search.set("format_name", params.formatName.trim());
  }
  const qs = search.toString();
  const path = qs
    ? `/api/v1/room-layouts/resolve?${qs}`
    : "/api/v1/room-layouts/resolve";
  return client.get<StaticRoomLayoutResolutionDataDto>(path, {
    signal: options?.signal,
  });
}

export function buildStaticCinemaLayoutFromDto(
  dto: StaticRoomLayoutDto,
): StaticCinemaLayout {
  return buildStaticCinemaLayout({
    layoutId: dto.layout_id,
    layoutName: dto.layout_name,
    description: dto.description,
    config: {
      rowCount: dto.dimensions.row_count,
      seatsPerRow: dto.dimensions.seats_per_row,
      seatSpacing: dto.dimensions.seat_spacing,
      rowSpacing: dto.dimensions.row_spacing,
      aisleWidth: dto.dimensions.aisle_width,
      sideAisleWidth: dto.dimensions.side_aisle_width,
      seatWidth: dto.dimensions.seat_width,
      seatDepth: dto.dimensions.seat_depth,
      seatHeight: dto.dimensions.seat_height,
      firstRowZ: dto.dimensions.first_row_z,
      firstRowElevationY: dto.dimensions.first_row_elevation_y,
      rowElevationStepY: dto.dimensions.row_elevation_step_y,
    },
    rowTiers: dto.row_tiers.map((tier) => ({
      fromRowIndex: tier.from_row_index,
      toRowIndex: tier.to_row_index,
      seatType: tier.seat_type,
    })),
  });
}
