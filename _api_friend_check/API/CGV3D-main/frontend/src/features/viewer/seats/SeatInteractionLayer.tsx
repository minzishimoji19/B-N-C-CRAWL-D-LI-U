/**
 * Dedicated Graybox Seat Interaction Adapter & Pointer Handler Layer (Sprint 2.3).
 *
 * Architectural Boundary:
 * - `InstancedMesh` `instanceId` values (0..N-1) are strictly rendering indices and NEVER business IDs.
 * - This adapter translates `instanceId` -> `syntheticSeatId` (`GBX-Rxx-Sxx`) using `SeatInstanceMapping`.
 * - Synthetic graybox seats are isolated from real CGV `ViewerSeatDto` objects so we never fabricate
 *   fake backend DTOs or fake CGV `area_code` identifiers.
 */

import type { SeatInstanceMapping, SyntheticGrayboxSeat } from "./seatTypes";

export interface GrayboxSeatInteractionTarget {
  readonly instanceId: number;
  readonly syntheticSeatId: string;
  readonly seat: SyntheticGrayboxSeat;
}

/**
 * Translate a Three.js `InstancedMesh` `instanceId` into a verified `SyntheticGrayboxSeat`.
 * Returns `null` if `instanceId` is undefined, negative, non-integer, or out of bounds.
 */
export function resolveSyntheticSeatFromInstanceId(
  instanceId: number | undefined | null,
  mapping: SeatInstanceMapping,
): GrayboxSeatInteractionTarget | null {
  if (
    typeof instanceId !== "number" ||
    !Number.isInteger(instanceId) ||
    instanceId < 0 ||
    instanceId >= mapping.instanceIdToSeatId.length
  ) {
    return null;
  }

  const syntheticSeatId = mapping.instanceIdToSeatId[instanceId];
  if (!syntheticSeatId) {
    return null;
  }

  const seat = mapping.seatsById.get(syntheticSeatId);
  if (!seat) {
    return null;
  }

  return {
    instanceId,
    syntheticSeatId,
    seat,
  };
}

/**
 * Pure function computing the next synthetic selection set when an instance is clicked.
 * - Clicking a valid synthetic seat toggles its selection in `selectedIds`.
 * - Clicking an invalid/out-of-bounds instance or empty space (`instanceId === null/undefined`)
 *   leaves `selectedIds` completely unchanged.
 * - Never creates duplicate entries.
 */
export function applyGrayboxInstanceClick(
  instanceId: number | undefined | null,
  mapping: SeatInstanceMapping,
  currentSelectedIds: ReadonlySet<string>,
): {
  readonly changed: boolean;
  readonly toggledSeatId: string | null;
  readonly action: "SELECTED" | "DESELECTED" | "NONE";
  readonly nextSelectedIds: Set<string>;
} {
  const nextSelectedIds = new Set<string>(currentSelectedIds);
  const resolved = resolveSyntheticSeatFromInstanceId(instanceId, mapping);

  if (!resolved) {
    return {
      changed: false,
      toggledSeatId: null,
      action: "NONE",
      nextSelectedIds,
    };
  }

  const { syntheticSeatId } = resolved;
  if (nextSelectedIds.has(syntheticSeatId)) {
    nextSelectedIds.delete(syntheticSeatId);
    return {
      changed: true,
      toggledSeatId: syntheticSeatId,
      action: "DESELECTED",
      nextSelectedIds,
    };
  }

  nextSelectedIds.add(syntheticSeatId);
  return {
    changed: true,
    toggledSeatId: syntheticSeatId,
    action: "SELECTED",
    nextSelectedIds,
  };
}

/**
 * Pure function computing the next hovered synthetic seat ID from an `InstancedMesh` pointer event.
 */
export function applyGrayboxInstanceHover(
  instanceId: number | undefined | null,
  mapping: SeatInstanceMapping,
): string | null {
  const resolved = resolveSyntheticSeatFromInstanceId(instanceId, mapping);
  return resolved ? resolved.syntheticSeatId : null;
}
