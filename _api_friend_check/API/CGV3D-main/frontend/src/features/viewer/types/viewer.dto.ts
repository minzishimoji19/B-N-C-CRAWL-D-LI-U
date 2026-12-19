/**
 * TypeScript DTO contracts for 3D Coordinate System & Static Cinema Room Layouts
 * matching `src/app/schemas/room_layouts.py`.
 */

import type { ApiEnvelopeDto } from "../../../lib/api/apiClient";

export type StaticSeatCategoryDto = "STANDARD" | "VIP" | "SWEETBOX";

export interface Vec3Dto {
  readonly x: number;
  readonly y: number;
  readonly z: number;
}

export interface QuaternionDto {
  readonly x: number;
  readonly y: number;
  readonly z: number;
  readonly w: number;
}

export interface ViewerCoordinateSystemDto {
  readonly handedness: string;
  readonly up_axis: string;
  readonly forward_axis: string;
  readonly position_unit: string;
  readonly rotation_representation: string;
  readonly coordinate_space: string;
  readonly origin_convention: string;
  readonly stored_metadata?: Readonly<Record<string, unknown>> | undefined;
}

export interface ViewerSeatTransformInput {
  readonly mapping_status: string;
  readonly position: Vec3Dto | null;
  readonly rotation: QuaternionDto | null;
}

export type ViewerSeatDto = ViewerSeatTransformInput;

export interface StaticRoomDimensionsDto {
  readonly row_count: number;
  readonly seats_per_row: number;
  readonly seat_spacing: number;
  readonly row_spacing: number;
  readonly aisle_width: number;
  readonly side_aisle_width: number;
  readonly seat_width: number;
  readonly seat_depth: number;
  readonly seat_height: number;
  readonly first_row_z: number;
  readonly first_row_elevation_y: number;
  readonly row_elevation_step_y: number;
}

export interface StaticRowTierRuleDto {
  readonly from_row_index: number;
  readonly to_row_index: number;
  readonly seat_type: StaticSeatCategoryDto;
}

export interface StaticRoomLayoutDto {
  readonly layout_id: string;
  readonly layout_name: string;
  readonly description: string;
  readonly total_seats: number;
  readonly dimensions: StaticRoomDimensionsDto;
  readonly row_tiers: readonly StaticRowTierRuleDto[];
  readonly is_static_layout: true;
}

export interface StaticRoomLayoutListDataDto {
  readonly items: readonly StaticRoomLayoutDto[];
  readonly total: number;
}

export type StaticRoomLayoutListApiResponseDto =
  ApiEnvelopeDto<StaticRoomLayoutListDataDto>;

export type StaticRoomLayoutApiResponseDto =
  ApiEnvelopeDto<StaticRoomLayoutDto>;

export interface StaticRoomLayoutResolutionDataDto {
  readonly cinema_id: string | null;
  readonly requested_room_name: string | null;
  readonly requested_format_name: string | null;
  readonly matched_rule: string;
  readonly layout: StaticRoomLayoutDto;
}

export type StaticRoomLayoutResolutionApiResponseDto =
  ApiEnvelopeDto<StaticRoomLayoutResolutionDataDto>;
