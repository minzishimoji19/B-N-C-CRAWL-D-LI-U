/**
 * Pure deterministic camera preset generator for the three required camera modes:
 * 1. `OVERVIEW` — frames the entire auditorium (screen + seating tiers) from an elevated rear-diagonal vantage.
 * 2. `SEAT_SELECTION` — elevated angle focused on the seating bowl for picking individual seats across rows.
 * 3. `FIRST_PERSON_PREVIEW` — seated viewer eye-level view (+0.78m above seat base) looking toward the screen (-Z).
 *
 * CRITICAL CONSTRAINT: Camera presets adjust only the camera and OrbitControls target.
 * They never mutate `RoomSceneRoot` or seat anchor coordinates.
 */

import type { Vec3Dto } from "../types/viewer.dto";
import type {
  AuditoriumBounds,
  CameraMode,
  CameraPose,
} from "./cameraTypes";

/** Approximate vertical offset from seat cushion base to a seated viewer's eyes (in meters) */
export const SEATED_EYE_HEIGHT_OFFSET_METERS = 0.78;

/** Polar angle limit slightly above horizontal (PI/2) so the camera never dips beneath the auditorium floor */
export const MAX_FLOOR_SAFE_POLAR_ANGLE = Math.PI / 2 - 0.05;

export function computeCameraPose(
  mode: CameraMode,
  bounds: AuditoriumBounds,
  selectedSeatPosition?: Vec3Dto | null,
): CameraPose {
  const [screenX, screenY, screenZ] = bounds.screenCenter;
  const [seatCenterX, seatCenterY, seatCenterZ] = bounds.seatingCenter;

  switch (mode) {
    case "REAR_CENTER":
    case "FRONT_CENTER":
    case "SIDE_VIEW": {
      const rearZ = screenZ + bounds.depth - 1;
      const height = Math.min(bounds.height - 0.8, seatCenterY + 2.5);
      const position: [number, number, number] = mode === "REAR_CENTER"
        ? [0, height, rearZ]
        : mode === "FRONT_CENTER" ? [0, 2, screenZ + 2]
        : [bounds.width * 0.43, height, seatCenterZ];
      return { mode, position, target: mode === "REAR_CENTER" ? [screenX, screenY, screenZ] : [seatCenterX, seatCenterY, seatCenterZ],
        fov: 60, minDistance: 2, maxDistance: bounds.depth, minPolarAngle: 0.15,
        maxPolarAngle: MAX_FLOOR_SAFE_POLAR_ANGLE, minAzimuthAngle: -Math.PI, maxAzimuthAngle: Math.PI,
        enableZoom: true, enablePan: false, enableRotate: true, usedFallbackSeat: false };
    }
    case "OVERVIEW": {
      // Positioned near the rear-right of the auditorium, elevated to show screen + all 18 rows
      const posX = bounds.width * 0.34;
      const posY = Math.min(bounds.height - 0.65, Math.max(bounds.height * 0.72, seatCenterY + 3));
      const posZ = screenZ + bounds.depth - 0.9;

      // Look slightly ahead of the seating center toward the screen
      const targetX = 0;
      const targetY = (screenY + seatCenterY) * 0.45;
      const targetZ = (screenZ + seatCenterZ) * 0.45;

      return {
        mode: "OVERVIEW",
        position: [
          Number(posX.toFixed(4)),
          Number(posY.toFixed(4)),
          Number(posZ.toFixed(4)),
        ],
        target: [
          Number(targetX.toFixed(4)),
          Number(targetY.toFixed(4)),
          Number(targetZ.toFixed(4)),
        ],
        fov: 50,
        minDistance: 6,
        maxDistance: 42,
        minPolarAngle: 0.15,
        maxPolarAngle: MAX_FLOOR_SAFE_POLAR_ANGLE,
        minAzimuthAngle: -Math.PI,
        maxAzimuthAngle: Math.PI,
        enableZoom: true,
        enablePan: true,
        enableRotate: true,
        usedFallbackSeat: false,
      };
    }

    case "SEAT_SELECTION": {
      // Elevated central overhead angle focused directly on the seating bowl
      const posX = 0;
      const posY = seatCenterY + bounds.depth * 0.55;
      const posZ = seatCenterZ + bounds.depth * 0.36;

      return {
        mode: "SEAT_SELECTION",
        position: [
          Number(posX.toFixed(4)),
          Number(posY.toFixed(4)),
          Number(posZ.toFixed(4)),
        ],
        target: [
          Number(seatCenterX.toFixed(4)),
          Number(seatCenterY.toFixed(4)),
          Number(seatCenterZ.toFixed(4)),
        ],
        fov: 45,
        minDistance: 4,
        maxDistance: 32,
        minPolarAngle: 0.12,
        maxPolarAngle: MAX_FLOOR_SAFE_POLAR_ANGLE,
        minAzimuthAngle: -Math.PI * 0.65,
        maxAzimuthAngle: Math.PI * 0.65,
        enableZoom: true,
        enablePan: true,
        enableRotate: true,
        usedFallbackSeat: false,
      };
    }

    case "FIRST_PERSON_PREVIEW": {
      const hasValidSeat =
        selectedSeatPosition !== null &&
        selectedSeatPosition !== undefined &&
        Number.isFinite(selectedSeatPosition.x) &&
        Number.isFinite(selectedSeatPosition.y) &&
        Number.isFinite(selectedSeatPosition.z);

      const eyeX = hasValidSeat ? selectedSeatPosition.x : seatCenterX;
      const eyeY =
        (hasValidSeat ? selectedSeatPosition.y : seatCenterY) +
        SEATED_EYE_HEIGHT_OFFSET_METERS;
      const eyeZ = hasValidSeat ? selectedSeatPosition.z : seatCenterZ;

      return {
        mode: "FIRST_PERSON_PREVIEW",
        position: [
          Number(eyeX.toFixed(4)),
          Number(eyeY.toFixed(4)),
          Number(eyeZ.toFixed(4)),
        ],
        target: [
          Number(screenX.toFixed(4)),
          Number(screenY.toFixed(4)),
          Number(screenZ.toFixed(4)),
        ],
        fov: 54,
        // Keep orbit target locked to the screen without allowing uncontrolled roaming through walls
        minDistance: 1.5,
        maxDistance: 30,
        minPolarAngle: Math.PI * 0.32,
        maxPolarAngle: MAX_FLOOR_SAFE_POLAR_ANGLE,
        minAzimuthAngle: -Math.PI * 0.35,
        maxAzimuthAngle: Math.PI * 0.35,
        enableZoom: false,
        enablePan: false,
        enableRotate: true,
        usedFallbackSeat: !hasValidSeat,
      };
    }
  }
}
