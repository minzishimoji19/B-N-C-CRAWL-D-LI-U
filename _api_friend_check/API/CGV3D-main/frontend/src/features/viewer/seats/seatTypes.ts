/**
 * Synthetic graybox seat types for Sprint 2.3.
 *
 * CRITICAL BOUNDARY:
 * Synthetic graybox seats are procedural engine-verification entities.
 * Their IDs use the explicit `GBX-` prefix (e.g. `GBX-R01-S01`) and must NEVER be
 * confused with or substituted for real CGV `area_code` or `ViewerSeatDto` records.
 */

import type { QuaternionDto, Vec3Dto } from "../types/viewer.dto";

export interface GrayboxRoomConfig {
  readonly rowCount: number;
  readonly seatsPerRow: number;
  readonly seatSpacing: number;
  readonly rowSpacing: number;
  readonly aisleWidth: number;
  readonly sideAisleWidth: number;
  readonly seatWidth: number;
  readonly seatDepth: number;
  readonly seatHeight: number;
  /** Z coordinate of the first row (Row A, closest to screen at -Z) in model-local meters */
  readonly firstRowZ: number;
  /** Base floor Y elevation of the first row in meters */
  readonly firstRowElevationY: number;
  /** Stadium riser step height per row in meters */
  readonly rowElevationStepY: number;
}

export type SyntheticSeatVisualState = "AVAILABLE" | "HOVERED" | "SELECTED";

export type SyntheticSeatSection = "LEFT_BANK" | "CENTER_BANK" | "RIGHT_BANK";

export interface SyntheticGrayboxSeat {
  /** Clearly namespaced synthetic identity (e.g. "GBX-R01-S01") — never a CGV areacode */
  readonly syntheticSeatId: string;
  readonly isSyntheticGraybox: true;
  /** 0-based row index from front (0) to back (rowCount - 1) */
  readonly rowIndex: number;
  /** Human-readable row label ("A", "B", ...) */
  readonly rowLabel: string;
  /** 0-based seat index within the row (0 .. seatsPerRow - 1) */
  readonly seatIndexInRow: number;
  /** 1-based display number within the row (1 .. seatsPerRow) */
  readonly seatNumber: number;
  /** Display label such as "A01" */
  readonly displayLabel: string;
  readonly section: SyntheticSeatSection;
  /** Seat anchor position in model-local meters (+Y up, -Z forward toward screen) */
  readonly position: Vec3Dto;
  /** Seat anchor orientation quaternion (XYZW) in model-local space, facing -Z screen */
  readonly rotation: QuaternionDto;
}

export interface SeatInstanceMapping {
  /** Maps `InstancedMesh` `instanceId` (0..N-1) -> `syntheticSeatId` */
  readonly instanceIdToSeatId: readonly string[];
  /** Maps `syntheticSeatId` -> `InstancedMesh` `instanceId` */
  readonly seatIdToInstanceId: ReadonlyMap<string, number>;
  /** Maps `syntheticSeatId` -> `SyntheticGrayboxSeat` */
  readonly seatsById: ReadonlyMap<string, SyntheticGrayboxSeat>;
}
