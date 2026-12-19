/**
 * Pure coordinate conversion and validation domain logic for Sprint 2.2.
 *
 * Canonical Coordinate Convention (matches Sprint 1B.4 Contract v1.1):
 * - Right-handed glTF 2.0 / Three.js coordinate system
 * - +Y is up
 * - -Z is forward (facing toward the screen)
 * - Unit: meters (`METERS`)
 * - Space: `MODEL_LOCAL`
 * - Rotation representation: `UNIT_QUATERNION_XYZW` (x, y, z, w)
 *
 * Pure TypeScript mathematics — no Three.js dependency in Sprint 2.2.
 */

import type {
  QuaternionDto,
  Vec3Dto,
  ViewerCoordinateSystemDto,
  ViewerSeatDto,
} from "../types/viewer.dto";

export const CANONICAL_COORDINATE_SYSTEM = {
  handedness: "RIGHT_HANDED",
  up_axis: "+Y",
  forward_axis: "-Z",
  position_unit: "METERS",
  rotation_representation: "UNIT_QUATERNION_XYZW",
  coordinate_space: "MODEL_LOCAL",
  origin_convention: "SCREEN_BOTTOM_CENTER",
} as const;

const MIN_QUATERNION_LENGTH_SQUARED = 1e-12;

export type CoordinateValidationErrorCode =
  | "MISSING_POSITION"
  | "MALFORMED_POSITION"
  | "NON_FINITE_POSITION"
  | "MISSING_ROTATION"
  | "INVALID_QUATERNION_COMPONENT_COUNT"
  | "NON_FINITE_QUATERNION"
  | "ZERO_LENGTH_QUATERNION"
  | "SEAT_NOT_MAPPED";

export interface ThreeCompatibleTransform {
  readonly position: Vec3Dto;
  readonly quaternion: QuaternionDto;
  readonly positionTuple: readonly [number, number, number];
  /** Normalized XYZW quaternion tuple compatible with `new THREE.Quaternion(x, y, z, w)` */
  readonly quaternionTuple: readonly [number, number, number, number];
}

export type CoordinateTransformResult =
  | {
      readonly ok: true;
      readonly transform: ThreeCompatibleTransform;
    }
  | {
      readonly ok: false;
      readonly code: CoordinateValidationErrorCode;
      readonly reason: string;
    };

function isPlainObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function extractVec3(
  input: unknown,
):
  | { readonly ok: true; readonly vec: Vec3Dto }
  | {
      readonly ok: false;
      readonly code: CoordinateValidationErrorCode;
      readonly reason: string;
    } {
  if (input === null || input === undefined) {
    return {
      ok: false,
      code: "MISSING_POSITION",
      reason: "Position is missing (null or undefined).",
    };
  }

  let x: unknown;
  let y: unknown;
  let z: unknown;

  if (Array.isArray(input)) {
    if (input.length !== 3) {
      return {
        ok: false,
        code: "MALFORMED_POSITION",
        reason: `Position array must contain exactly 3 components, got ${input.length}.`,
      };
    }
    [x, y, z] = input;
  } else if (isPlainObject(input)) {
    const keys = Object.keys(input);
    if (
      !("x" in input) ||
      !("y" in input) ||
      !("z" in input) ||
      keys.length !== 3
    ) {
      return {
        ok: false,
        code: "MALFORMED_POSITION",
        reason: "Position object must contain exact keys { x, y, z }.",
      };
    }
    x = input["x"];
    y = input["y"];
    z = input["z"];
  } else {
    return {
      ok: false,
      code: "MALFORMED_POSITION",
      reason: "Position must be a { x, y, z } object or 3-element tuple.",
    };
  }

  if (
    typeof x !== "number" ||
    typeof y !== "number" ||
    typeof z !== "number"
  ) {
    return {
      ok: false,
      code: "MALFORMED_POSITION",
      reason: "Position coordinates x, y, z must be numbers.",
    };
  }

  if (!Number.isFinite(x) || !Number.isFinite(y) || !Number.isFinite(z)) {
    return {
      ok: false,
      code: "NON_FINITE_POSITION",
      reason: "Position coordinates must be finite numbers (NaN or Infinity rejected).",
    };
  }

  // Normalize -0 to +0 while preserving exact finite coordinate values
  const cleanX = Object.is(x, -0) ? 0 : x;
  const cleanY = Object.is(y, -0) ? 0 : y;
  const cleanZ = Object.is(z, -0) ? 0 : z;

  return {
    ok: true,
    vec: { x: cleanX, y: cleanY, z: cleanZ },
  };
}

function extractQuaternionXYZW(
  input: unknown,
):
  | { readonly ok: true; readonly quat: QuaternionDto }
  | {
      readonly ok: false;
      readonly code: CoordinateValidationErrorCode;
      readonly reason: string;
    } {
  if (input === null || input === undefined) {
    return {
      ok: false,
      code: "MISSING_ROTATION",
      reason: "Rotation quaternion is missing (null or undefined).",
    };
  }

  let x: unknown;
  let y: unknown;
  let z: unknown;
  let w: unknown;

  if (Array.isArray(input)) {
    if (input.length !== 4) {
      return {
        ok: false,
        code: "INVALID_QUATERNION_COMPONENT_COUNT",
        reason: `Quaternion array must contain exactly 4 components (XYZW), got ${input.length}.`,
      };
    }
    [x, y, z, w] = input;
  } else if (isPlainObject(input)) {
    const keys = Object.keys(input);
    if (
      !("x" in input) ||
      !("y" in input) ||
      !("z" in input) ||
      !("w" in input) ||
      keys.length !== 4
    ) {
      return {
        ok: false,
        code: "INVALID_QUATERNION_COMPONENT_COUNT",
        reason: "Quaternion object must contain exact 4 components { x, y, z, w }.",
      };
    }
    x = input["x"];
    y = input["y"];
    z = input["z"];
    w = input["w"];
  } else {
    return {
      ok: false,
      code: "INVALID_QUATERNION_COMPONENT_COUNT",
      reason: "Quaternion must be a { x, y, z, w } object or 4-element XYZW tuple.",
    };
  }

  if (
    typeof x !== "number" ||
    typeof y !== "number" ||
    typeof z !== "number" ||
    typeof w !== "number"
  ) {
    return {
      ok: false,
      code: "INVALID_QUATERNION_COMPONENT_COUNT",
      reason: "Quaternion components x, y, z, w must all be numbers.",
    };
  }

  if (
    !Number.isFinite(x) ||
    !Number.isFinite(y) ||
    !Number.isFinite(z) ||
    !Number.isFinite(w)
  ) {
    return {
      ok: false,
      code: "NON_FINITE_QUATERNION",
      reason: "Quaternion components must be finite numbers (NaN or Infinity rejected).",
    };
  }

  const lenSq = x * x + y * y + z * z + w * w;
  if (!Number.isFinite(lenSq) || lenSq <= MIN_QUATERNION_LENGTH_SQUARED) {
    return {
      ok: false,
      code: "ZERO_LENGTH_QUATERNION",
      reason: "Quaternion has zero or near-zero magnitude and cannot be normalized.",
    };
  }

  const len = Math.sqrt(lenSq);
  const nx = x / len;
  const ny = y / len;
  const nz = z / len;
  const nw = w / len;

  return {
    ok: true,
    quat: {
      x: Object.is(nx, -0) ? 0 : nx,
      y: Object.is(ny, -0) ? 0 : ny,
      z: Object.is(nz, -0) ? 0 : nz,
      w: Object.is(nw, -0) ? 0 : nw,
    },
  };
}

/**
 * Validate and convert raw position (meters, MODEL_LOCAL) and rotation (XYZW quaternion)
 * into a normalized Three.js-compatible transform representation.
 *
 * - Never mutates or rescales position values.
 * - Normalizes valid non-zero quaternions to unit length.
 * - Rejects missing, malformed, non-finite, or zero-length inputs.
 */
export function toThreeTransform(
  position: unknown,
  rotation: unknown,
): CoordinateTransformResult {
  const posRes = extractVec3(position);
  if (!posRes.ok) {
    return posRes;
  }

  const rotRes = extractQuaternionXYZW(rotation);
  if (!rotRes.ok) {
    return rotRes;
  }

  const { vec } = posRes;
  const { quat } = rotRes;

  return {
    ok: true,
    transform: {
      position: vec,
      quaternion: quat,
      positionTuple: [vec.x, vec.y, vec.z],
      quaternionTuple: [quat.x, quat.y, quat.z, quat.w],
    },
  };
}

/**
 * Resolve a `ViewerSeatDto` into a 3D transform ONLY if the seat is explicitly `MAPPED`
 * and carries valid position and quaternion coordinates.
 * Never invents a fallback transform (such as [0,0,0]) for an unmapped seat.
 */
export function resolveSeatThreeTransform(
  seat: Pick<ViewerSeatDto, "mapping_status" | "position" | "rotation">,
): CoordinateTransformResult {
  if (seat.mapping_status !== "MAPPED") {
    return {
      ok: false,
      code: "SEAT_NOT_MAPPED",
      reason: `Seat mapping_status is '${seat.mapping_status}'; unmapped seats do not have a 3D transform.`,
    };
  }
  return toThreeTransform(seat.position, seat.rotation);
}

/**
 * Verify that a backend `ViewerCoordinateSystemDto` matches the expected glTF / Three.js
 * right-handed `+Y` up, `-Z` forward, `METERS`, `MODEL_LOCAL`, `UNIT_QUATERNION_XYZW` contract.
 */
export function isCompatibleCoordinateSystem(
  coordSystem: ViewerCoordinateSystemDto,
): boolean {
  return (
    coordSystem.handedness === CANONICAL_COORDINATE_SYSTEM.handedness &&
    coordSystem.up_axis === CANONICAL_COORDINATE_SYSTEM.up_axis &&
    coordSystem.forward_axis === CANONICAL_COORDINATE_SYSTEM.forward_axis &&
    coordSystem.position_unit === CANONICAL_COORDINATE_SYSTEM.position_unit &&
    coordSystem.rotation_representation ===
      CANONICAL_COORDINATE_SYSTEM.rotation_representation &&
    coordSystem.coordinate_space === CANONICAL_COORDINATE_SYSTEM.coordinate_space
  );
}
