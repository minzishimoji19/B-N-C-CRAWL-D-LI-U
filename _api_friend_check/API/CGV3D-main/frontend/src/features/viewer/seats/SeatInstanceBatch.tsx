/**
 * High-performance `THREE.InstancedMesh` batch renderer for the 432 synthetic graybox seats.
 *
 * - Uses 2 instanced draw calls total (1 for seat cushions/backrests with dynamic per-instance state color,
 *   1 for dark armrest frames).
 * - Composes every seat transform through `toThreeTransform()` in `MODEL_LOCAL` meters.
 * - Translates pointer hover and click `e.instanceId` through `SeatInteractionLayer` into `viewerStore`.
 * - Disposes geometries and materials cleanly on unmount.
 */

import React, { useEffect, useMemo, useRef } from "react";
import { useThree, type ThreeEvent } from "@react-three/fiber";
import * as THREE from "three";
import { toThreeTransform } from "../domain/coordinateSystem";
import { createSeatGeometryParts } from "./seatGeometry";
import {
  applyGrayboxInstanceHover,
  resolveSyntheticSeatFromInstanceId,
} from "./SeatInteractionLayer";
import {
  SYNTHETIC_SEAT_COLOR_HEX,
  createSeatMaterialSet,
  resolveSyntheticSeatVisualState,
} from "./seatMaterials";
import type {
  GrayboxRoomConfig,
  SeatInstanceMapping,
  SyntheticGrayboxSeat,
} from "./seatTypes";

export interface SeatInstanceBatchProps {
  readonly config: GrayboxRoomConfig;
  readonly seats: readonly SyntheticGrayboxSeat[];
  readonly mapping: SeatInstanceMapping;
  readonly hoveredSeatId: string | null;
  readonly selectedSeatIds: ReadonlySet<string>;
  readonly onHoverSeat: (syntheticSeatId: string | null) => void;
  readonly onToggleSeat: (syntheticSeatId: string) => void;
}

export function SeatInstanceBatch({
  config,
  seats,
  mapping,
  hoveredSeatId,
  selectedSeatIds,
  onHoverSeat,
  onToggleSeat,
}: SeatInstanceBatchProps): React.JSX.Element {
  const bodyMeshRef = useRef<THREE.InstancedMesh | null>(null);
  const armMeshRef = useRef<THREE.InstancedMesh | null>(null);
  const invalidate = useThree((s) => s.invalidate);

  const geometryParts = useMemo(
    () =>
      createSeatGeometryParts({
        seatWidth: config.seatWidth,
        seatDepth: config.seatDepth,
        seatHeight: config.seatHeight,
      }),
    [config.seatWidth, config.seatDepth, config.seatHeight],
  );

  const materialSet = useMemo(() => createSeatMaterialSet(), []);

  // Cleanup geometries and materials on unmount or replacement
  useEffect(() => {
    return () => {
      geometryParts.dispose();
    };
  }, [geometryParts]);

  useEffect(() => {
    return () => {
      materialSet.dispose();
      if (typeof document !== "undefined") {
        document.body.style.cursor = "auto";
      }
    };
  }, [materialSet]);

  // Populate static model-local instance transform matrices once when seats change
  useEffect(() => {
    const bodyMesh = bodyMeshRef.current;
    const armMesh = armMeshRef.current;
    if (!bodyMesh || !armMesh) {
      return;
    }

    const dummyMatrix = new THREE.Matrix4();
    const posVec = new THREE.Vector3();
    const rotQuat = new THREE.Quaternion();
    const unitScale = new THREE.Vector3(1, 1, 1);

    for (let i = 0; i < seats.length; i += 1) {
      const seat = seats[i];
      if (!seat) {
        continue;
      }

      const validated = toThreeTransform(seat.position, seat.rotation);
      if (!validated.ok) {
        continue;
      }

      const { position, quaternion } = validated.transform;
      posVec.set(position.x, position.y, position.z);
      rotQuat.set(quaternion.x, quaternion.y, quaternion.z, quaternion.w);
      dummyMatrix.compose(posVec, rotQuat, unitScale);

      bodyMesh.setMatrixAt(i, dummyMatrix);
      armMesh.setMatrixAt(i, dummyMatrix);
    }

    bodyMesh.instanceMatrix.needsUpdate = true;
    armMesh.instanceMatrix.needsUpdate = true;
    bodyMesh.computeBoundingSphere();
    armMesh.computeBoundingSphere();
    invalidate();
  }, [seats, invalidate]);

  // Update per-instance colors whenever hover or selection state changes
  useEffect(() => {
    const bodyMesh = bodyMeshRef.current;
    if (!bodyMesh) {
      return;
    }

    const tempColor = new THREE.Color();
    for (let i = 0; i < seats.length; i += 1) {
      const seat = seats[i];
      if (!seat) {
        continue;
      }
      const visualState = resolveSyntheticSeatVisualState(
        seat.syntheticSeatId,
        hoveredSeatId,
        selectedSeatIds,
      );
      tempColor.set(SYNTHETIC_SEAT_COLOR_HEX[visualState]);
      bodyMesh.setColorAt(i, tempColor);
    }

    if (bodyMesh.instanceColor) {
      bodyMesh.instanceColor.needsUpdate = true;
    }
    invalidate();
  }, [seats, hoveredSeatId, selectedSeatIds, invalidate]);

  const handlePointerMove = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    const nextHoverId = applyGrayboxInstanceHover(e.instanceId, mapping);
    if (typeof document !== "undefined") {
      document.body.style.cursor = nextHoverId ? "pointer" : "auto";
    }
    if (nextHoverId !== hoveredSeatId) {
      onHoverSeat(nextHoverId);
    }
  };

  const handlePointerOut = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    if (typeof document !== "undefined") {
      document.body.style.cursor = "auto";
    }
    if (hoveredSeatId !== null) {
      onHoverSeat(null);
    }
  };

  const handleClick = (e: ThreeEvent<MouseEvent>) => {
    e.stopPropagation();
    // Ignore drag-release events where the user orbited the camera (> 5px pointer delta)
    if (typeof e.delta === "number" && e.delta > 5) {
      return;
    }
    const resolved = resolveSyntheticSeatFromInstanceId(e.instanceId, mapping);
    if (resolved) {
      onToggleSeat(resolved.syntheticSeatId);
    }
  };

  return (
    <group name="GrayboxSeatInstanceGroup">
      <instancedMesh
        ref={bodyMeshRef}
        args={[
          geometryParts.cushionAndBackrestGeometry,
          materialSet.bodyMaterial,
          seats.length,
        ]}
        onPointerMove={handlePointerMove}
        onPointerOut={handlePointerOut}
        onClick={handleClick}
      />
      <instancedMesh
        ref={armMeshRef}
        args={[
          geometryParts.armrestsGeometry,
          materialSet.armrestMaterial,
          seats.length,
        ]}
      />
    </group>
  );
}
