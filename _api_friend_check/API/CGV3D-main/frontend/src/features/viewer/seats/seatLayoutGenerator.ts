/**
 * Deterministic procedural graybox seat layout generator for Sprint 2.3.
 *
 * Coordinate Convention:
 * - Right-handed glTF / Three.js coordinate system (`MODEL_LOCAL`, meters)
 * - `+Y` is up (stadium rows step upward from front to back)
 * - `-Z` is forward (the cinema screen is at negative Z; rows progress toward +Z from front to back,
 *   and every seat faces `-Z` toward the screen with unit quaternion `{ x: 0, y: 0, z: 0, w: 1 }`).
 */

import { toThreeTransform } from "../domain/coordinateSystem";
import type {
  GrayboxRoomConfig,
  SeatInstanceMapping,
  SyntheticGrayboxSeat,
  SyntheticSeatSection,
} from "./seatTypes";

export const DEFAULT_GRAYBOX_ROOM_CONFIG: GrayboxRoomConfig = {
  rowCount: 18,
  seatsPerRow: 24, // 18 * 24 = 432 seats (within the 400–450 target range)
  seatSpacing: 0.62,
  rowSpacing: 1.05,
  aisleWidth: 1.35,
  sideAisleWidth: 1.2,
  seatWidth: 0.52,
  seatDepth: 0.56,
  seatHeight: 0.88,
  firstRowZ: -8.5,
  firstRowElevationY: 0.25,
  rowElevationStepY: 0.26,
} as const;

export function formatRowLabel(rowIndex: number): string {
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";
  if (rowIndex >= 0 && rowIndex < alphabet.length) {
    return alphabet[rowIndex] ?? `R${rowIndex + 1}`;
  }
  const first = Math.floor(rowIndex / alphabet.length) - 1;
  const second = rowIndex % alphabet.length;
  return `${alphabet[first] ?? "A"}${alphabet[second] ?? "A"}`;
}

/**
 * Compute the X coordinate (in meters) and section for a seat column index within a row,
 * inserting left/right internal aisle gaps so the auditorium has a left bank, center bank, and right bank
 * symmetric around `X = 0`, plus outer side aisles.
 */
export function computeSeatColumnX(
  seatIndexInRow: number,
  config: GrayboxRoomConfig,
): { readonly x: number; readonly section: SyntheticSeatSection } {
  const totalCols = config.seatsPerRow;
  const leftBankCount = Math.floor(totalCols * 0.25);
  const rightBankStart = totalCols - leftBankCount;

  // Base centered index around 0
  const centerIndex = (totalCols - 1) / 2;
  const rawOffset = (seatIndexInRow - centerIndex) * config.seatSpacing;

  let aisleShift = 0;
  let section: SyntheticSeatSection = "CENTER_BANK";

  if (seatIndexInRow < leftBankCount) {
    aisleShift = -config.aisleWidth;
    section = "LEFT_BANK";
  } else if (seatIndexInRow >= rightBankStart) {
    aisleShift = config.aisleWidth;
    section = "RIGHT_BANK";
  }

  const x = Number((rawOffset + aisleShift).toFixed(4));
  return { x, section };
}

/**
 * Generate a deterministic array of synthetic graybox seats and their explicit instance index mapping.
 */
export function generateGrayboxSeatLayout(
  overrides?: Partial<GrayboxRoomConfig>,
): {
  readonly config: GrayboxRoomConfig;
  readonly seats: readonly SyntheticGrayboxSeat[];
  readonly mapping: SeatInstanceMapping;
} {
  const config: GrayboxRoomConfig = {
    ...DEFAULT_GRAYBOX_ROOM_CONFIG,
    ...overrides,
  };

  if (config.rowCount <= 0 || config.seatsPerRow <= 0) {
    throw new Error("rowCount and seatsPerRow must be positive integers.");
  }

  const seats: SyntheticGrayboxSeat[] = [];
  const instanceIdToSeatId: string[] = [];
  const seatIdToInstanceId = new Map<string, number>();
  const seatsById = new Map<string, SyntheticGrayboxSeat>();

  // Identity quaternion (0, 0, 0, 1) in Three.js faces -Z forward toward the cinema screen
  const forwardRotation = { x: 0, y: 0, z: 0, w: 1 } as const;

  for (let r = 0; r < config.rowCount; r += 1) {
    const rowLabel = formatRowLabel(r);
    const z = Number((config.firstRowZ + r * config.rowSpacing).toFixed(4));
    const y = Number(
      (config.firstRowElevationY + r * config.rowElevationStepY).toFixed(4),
    );

    for (let s = 0; s < config.seatsPerRow; s += 1) {
      const seatNumber = s + 1;
      const paddedRow = String(r + 1).padStart(2, "0");
      const paddedSeat = String(seatNumber).padStart(2, "0");
      const syntheticSeatId = `GBX-R${paddedRow}-S${paddedSeat}`;
      const displayLabel = `${rowLabel}${paddedSeat}`;

      const { x, section } = computeSeatColumnX(s, config);

      // Validate through Sprint 2.2 `toThreeTransform()` so coordinate rules remain unified
      const validated = toThreeTransform({ x, y, z }, forwardRotation);
      if (!validated.ok) {
        throw new Error(
          `Generated seat ${syntheticSeatId} failed coordinate validation: ${validated.reason}`,
        );
      }

      const seat: SyntheticGrayboxSeat = {
        syntheticSeatId,
        isSyntheticGraybox: true,
        rowIndex: r,
        rowLabel,
        seatIndexInRow: s,
        seatNumber,
        displayLabel,
        section,
        position: validated.transform.position,
        rotation: validated.transform.quaternion,
      };

      const instanceId = seats.length;
      seats.push(seat);
      instanceIdToSeatId.push(syntheticSeatId);
      seatIdToInstanceId.set(syntheticSeatId, instanceId);
      seatsById.set(syntheticSeatId, seat);
    }
  }

  return {
    config,
    seats,
    mapping: {
      instanceIdToSeatId,
      seatIdToInstanceId,
      seatsById,
    },
  };
}
