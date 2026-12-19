/**
 * Reusable materials and visual state color palettes for instanced graybox seats.
 */

import * as THREE from "three";
import type { StaticSeatCategory } from "../layout/staticCinemaLayout";
import type { SyntheticSeatVisualState } from "./seatTypes";

export const SYNTHETIC_SEAT_COLOR_HEX: Readonly<
  Record<SyntheticSeatVisualState, string>
> = {
  AVAILABLE: "#3b82f6", // Cinema slate blue
  HOVERED: "#38bdf8", // Highlighted sky cyan
  SELECTED: "#10b981", // Active selection emerald green
} as const;

export const SEAT_PALETTE_HEX = {
  AVAILABLE: "#3b82f6",
  HOVERED: "#38bdf8",
  SELECTED: "#10b981",
  SOLD: "#475569",
  VIP: "#f59e0b",
  SWEETBOX: "#ec4899",
} as const;

export function resolveSyntheticSeatVisualState(
  syntheticSeatId: string,
  hoveredSeatId: string | null,
  selectedSeatIds: ReadonlySet<string>,
): SyntheticSeatVisualState {
  if (selectedSeatIds.has(syntheticSeatId)) {
    return "SELECTED";
  }
  if (hoveredSeatId === syntheticSeatId) {
    return "HOVERED";
  }
  return "AVAILABLE";
}

export function resolveStaticSeatColorHex(
  seatType: StaticSeatCategory,
  seatId: string,
  selectedSeatIds: ReadonlySet<string>,
  hoveredSeatId: string | null,
): string {
  if (selectedSeatIds.has(seatId)) {
    return SEAT_PALETTE_HEX.SELECTED;
  }
  if (hoveredSeatId === seatId) {
    return SEAT_PALETTE_HEX.HOVERED;
  }
  if (seatType === "VIP") {
    return SEAT_PALETTE_HEX.VIP;
  }
  if (seatType === "SWEETBOX") {
    return SEAT_PALETTE_HEX.SWEETBOX;
  }
  return SEAT_PALETTE_HEX.AVAILABLE;
}

export interface SeatMaterialSet {
  readonly bodyMaterial: THREE.MeshStandardMaterial;
  readonly armrestMaterial: THREE.MeshStandardMaterial;
  readonly dispose: () => void;
}

export function createSeatMaterialSet(): SeatMaterialSet {
  // White base color on bodyMaterial so per-instance `InstancedMesh.setColorAt()` drives the exact seat color
  const bodyMaterial = new THREE.MeshStandardMaterial({
    color: "#ffffff",
    roughness: 0.62,
    metalness: 0.12,
  });

  const armrestMaterial = new THREE.MeshStandardMaterial({
    color: "#1e293b",
    roughness: 0.75,
    metalness: 0.25,
  });

  return {
    bodyMaterial,
    armrestMaterial,
    dispose: () => {
      bodyMaterial.dispose();
      armrestMaterial.dispose();
    },
  };
}
