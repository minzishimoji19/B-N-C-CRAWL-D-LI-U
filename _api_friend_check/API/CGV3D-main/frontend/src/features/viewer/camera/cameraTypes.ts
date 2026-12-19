/**
 * Typed camera mode and camera preset contracts for the Sprint 2.3 3D Viewer Engine.
 *
 * Follows the canonical coordinate system:
 * - Right-handed glTF / Three.js space
 * - +Y is up
 * - -Z is forward (screen is located at negative Z, facing +Z toward seats)
 * - Unit: meters (`MODEL_LOCAL`)
 */

export type CameraMode =
  | "REAR_CENTER" | "FRONT_CENTER" | "SIDE_VIEW"
  | "OVERVIEW"
  | "SEAT_SELECTION"
  | "FIRST_PERSON_PREVIEW";

export const ALL_CAMERA_MODES: readonly CameraMode[] = [
  "REAR_CENTER", "FRONT_CENTER", "SIDE_VIEW",
  "OVERVIEW",
  "SEAT_SELECTION",
  "FIRST_PERSON_PREVIEW",
] as const;

export interface AuditoriumBounds {
  /** Total auditorium width along X axis in meters */
  readonly width: number;
  /** Total auditorium depth along Z axis in meters */
  readonly depth: number;
  /** Auditorium ceiling height along Y axis in meters */
  readonly height: number;
  /** Minimum floor Y elevation in meters */
  readonly floorY: number;
  /** Center point of the cinema screen surface [x, y, z] in model-local meters */
  readonly screenCenter: readonly [number, number, number];
  /** Center point of the seating bowl [x, y, z] in model-local meters */
  readonly seatingCenter: readonly [number, number, number];
}

export interface CameraPose {
  readonly mode: CameraMode;
  /** Camera eye position [x, y, z] in model-local meters */
  readonly position: readonly [number, number, number];
  /** Camera look-at target [x, y, z] in model-local meters */
  readonly target: readonly [number, number, number];
  /** Vertical field of view in degrees */
  readonly fov: number;
  /** Minimum OrbitControls zoom distance in meters */
  readonly minDistance: number;
  /** Maximum OrbitControls zoom distance in meters */
  readonly maxDistance: number;
  /** Minimum polar angle in radians (0 = straight down from +Y) */
  readonly minPolarAngle: number;
  /** Maximum polar angle in radians (< PI/2 prevents camera going below floor) */
  readonly maxPolarAngle: number;
  /** Minimum azimuth angle in radians */
  readonly minAzimuthAngle: number;
  /** Maximum azimuth angle in radians */
  readonly maxAzimuthAngle: number;
  readonly enableZoom: boolean;
  readonly enablePan: boolean;
  readonly enableRotate: boolean;
  /** Whether First Person mode fell back to the default reference seat because no seat was selected */
  readonly usedFallbackSeat: boolean;
}
