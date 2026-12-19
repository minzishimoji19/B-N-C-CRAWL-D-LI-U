/**
 * Reusable procedural seat geometries (cushion base, angled backrest, and armrests)
 * with explicit disposal lifecycle management.
 *
 * Designed for `THREE.InstancedMesh` so 400+ auditorium seats render in 2 instanced batches
 * (cushion/backrest body batch + armrest frame batch) rather than hundreds of separate React meshes.
 */

import * as THREE from "three";
import { RoundedBoxGeometry } from "three/examples/jsm/geometries/RoundedBoxGeometry.js";
import type { GrayboxRoomConfig } from "./seatTypes";

export interface SeatGeometryParts {
  /** Seat cushion + backrest merged or primary body geometry */
  readonly cushionAndBackrestGeometry: THREE.BufferGeometry;
  /** Left + right armrest frame geometry */
  readonly armrestsGeometry: THREE.BufferGeometry;
  /** Dispose both geometries when the viewer unmounts */
  readonly dispose: () => void;
}

function mergeBoxGeometries(boxes: readonly THREE.BufferGeometry[]): THREE.BufferGeometry {
  const merged = new THREE.BufferGeometry();
  const positions: number[] = [];
  const normals: number[] = [];
  const indices: number[] = [];
  let vertexOffset = 0;

  for (const box of boxes) {
    const posAttr = box.getAttribute("position");
    const normAttr = box.getAttribute("normal");
    const indexAttr = box.getIndex();

    if (!posAttr || !normAttr) {
      continue;
    }

    for (let i = 0; i < posAttr.count; i += 1) {
      positions.push(posAttr.getX(i), posAttr.getY(i), posAttr.getZ(i));
      normals.push(normAttr.getX(i), normAttr.getY(i), normAttr.getZ(i));
    }

    if (indexAttr) {
      for (let i = 0; i < indexAttr.count; i += 1) {
        indices.push(indexAttr.getX(i) + vertexOffset);
      }
    } else {
      for (let i = 0; i < posAttr.count; i += 1) indices.push(i + vertexOffset);
    }

    vertexOffset += posAttr.count;
    box.dispose();
  }

  merged.setAttribute(
    "position",
    new THREE.Float32BufferAttribute(positions, 3),
  );
  merged.setAttribute("normal", new THREE.Float32BufferAttribute(normals, 3));
  if (indices.length > 0) {
    merged.setIndex(indices);
  }
  merged.computeBoundingSphere();
  return merged;
}

/**
 * Create reusable seat geometry parts in model-local meters where the seat anchor `(0, 0, 0)`
 * is at floor/riser contact directly beneath the seat center, facing `-Z` (toward the screen).
 */
export function createSeatGeometryParts(
  config: Pick<GrayboxRoomConfig, "seatWidth" | "seatDepth" | "seatHeight">,
  category: "STANDARD" | "VIP" | "SWEETBOX" = "STANDARD",
): SeatGeometryParts {
  const { seatWidth, seatDepth, seatHeight } = config;

  // 1. Cushion base (elevated on pedestal legs at y = 0.34m)
  const cushionHeight = 0.12;
  const cushion = new RoundedBoxGeometry(
    seatWidth * 0.86,
    cushionHeight,
    seatDepth * 0.78,
    3, 0.035,
  );
  cushion.translate(0, 0.36, -0.02);

  // 2. Pedestal support under cushion
  const pedestal = new THREE.BoxGeometry(
    seatWidth * 0.32,
    0.3,
    seatDepth * 0.34,
  );
  pedestal.translate(0, 0.15, 0.04);

  // 3. Angled backrest (at the rear +Z edge of the seat so the occupant faces -Z toward the screen)
  const backrestHeight = Math.max(0.46, seatHeight - 0.38);
  const backrestThickness = 0.11;
  const backrest = new RoundedBoxGeometry(
    seatWidth * 0.86,
    backrestHeight,
    backrestThickness,
    3, 0.035,
  );
  // Slight reclined tilt backward (+Z)
  backrest.rotateX(0.11);
  backrest.translate(
    0,
    0.38 + backrestHeight * 0.5,
    seatDepth * 0.36,
  );

  const upholstery: THREE.BufferGeometry[] = [
    cushion,
    backrest,
  ];
  if (category !== "STANDARD") {
    const headrest = new RoundedBoxGeometry(seatWidth * .68, .16, .075, 3, .025);
    headrest.translate(0, seatHeight - .1, seatDepth * .28);
    upholstery.push(headrest);
    if (category === "SWEETBOX") {
      const shell = new RoundedBoxGeometry(seatWidth * .98, seatHeight * .8, .07, 3, .025);
      shell.translate(0, seatHeight * .5, seatDepth * .45);
      upholstery.push(shell);
    }
  }
  const cushionAndBackrestGeometry = mergeBoxGeometries(upholstery);

  // 4. Left & right armrests
  const armWidth = 0.055;
  const armHeight = 0.24;
  const armDepth = seatDepth * 0.72;
  const armOffsetX = seatWidth * 0.46;

  const leftArm = new RoundedBoxGeometry(armWidth, armHeight, armDepth, 2, .015);
  leftArm.translate(-armOffsetX, 0.44, 0.02);

  const rightArm = new RoundedBoxGeometry(armWidth, armHeight, armDepth, 2, .015);
  rightArm.translate(armOffsetX, 0.44, 0.02);

  const armrestsGeometry = mergeBoxGeometries([leftArm, rightArm, pedestal]);

  return {
    cushionAndBackrestGeometry,
    armrestsGeometry,
    dispose: () => {
      cushionAndBackrestGeometry.dispose();
      armrestsGeometry.dispose();
    },
  };
}
