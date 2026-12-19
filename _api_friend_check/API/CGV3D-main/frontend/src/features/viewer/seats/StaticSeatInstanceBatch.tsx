/**
 * High-performance `THREE.InstancedMesh` renderer for Static Cinema Layout seats.
 *
 * - Renders every physical seat in `StaticCinemaLayout` using 2 instanced draw calls
 *   (cushion/backrest with per-instance color + dark armrest frames).
 * - Colors seats strictly by User Seat Selection state (Selected / Hovered) and
 *   physical seat category (`STANDARD`, `VIP`, `SWEETBOX`).
 * - Never renders fake real-time "Sold / Locked" states.
 */

import React, { useEffect, useMemo, useRef } from "react";
import { useThree, type ThreeEvent } from "@react-three/fiber";
import * as THREE from "three";
import { toThreeTransform } from "../domain/coordinateSystem";
import type { StaticCinemaLayout } from "../layout/staticCinemaLayout";
import { createSeatGeometryParts } from "./seatGeometry";
import {
  createSeatMaterialSet,
  resolveStaticSeatColorHex,
} from "./seatMaterials";

export interface StaticSeatInstanceBatchProps {
  readonly layout: StaticCinemaLayout;
  readonly selectedSeatIds: ReadonlySet<string>;
  readonly hoveredSeatId: string | null;
  readonly onHoverSeat: (seatId: string | null) => void;
  readonly onToggleSeat: (seatId: string) => void;
}

export function StaticSeatInstanceBatch({
  layout,
  selectedSeatIds,
  hoveredSeatId,
  onHoverSeat,
  onToggleSeat,
}: StaticSeatInstanceBatchProps): React.JSX.Element | null {
  const bodyMeshRef = useRef<THREE.InstancedMesh | null>(null);
  const armMeshRef = useRef<THREE.InstancedMesh | null>(null);
  const invalidate = useThree((s) => s.invalidate);

  const { config, seats, mapping } = layout;
  const count = seats.length;

  const geometryParts = useMemo(
    () =>
      createSeatGeometryParts({
        seatWidth: config.seatWidth,
        seatDepth: config.seatDepth,
        seatHeight: config.seatHeight,
      }, seats[0]?.seatType),
    [config.seatWidth, config.seatDepth, config.seatHeight, seats],
  );

  const materialSet = useMemo(() => createSeatMaterialSet(), []);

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

  // Populate static MODEL_LOCAL transform matrices whenever the room layout changes
  useEffect(() => {
    const bodyMesh = bodyMeshRef.current;
    const armMesh = armMeshRef.current;
    if (!bodyMesh || !armMesh || count === 0) {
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
  }, [seats, count, invalidate]);

  // Update per-instance highlight colors when selection or hover changes
  useEffect(() => {
    const bodyMesh = bodyMeshRef.current;
    if (!bodyMesh || count === 0) {
      return;
    }

    const tempColor = new THREE.Color();
    for (let i = 0; i < seats.length; i += 1) {
      const seat = seats[i];
      if (!seat) {
        continue;
      }
      const colorHex = resolveStaticSeatColorHex(
        seat.seatType,
        seat.seatId,
        selectedSeatIds,
        hoveredSeatId,
      );
      tempColor.set(colorHex);
      bodyMesh.setColorAt(i, tempColor);
    }

    if (bodyMesh.instanceColor) {
      bodyMesh.instanceColor.needsUpdate = true;
    }
    invalidate();
  }, [seats, count, selectedSeatIds, hoveredSeatId, invalidate]);

  if (count === 0) {
    return null;
  }

  const handlePointerMove = (e: ThreeEvent<PointerEvent>) => {
    e.stopPropagation();
    if (
      typeof e.instanceId !== "number" ||
      e.instanceId < 0 ||
      e.instanceId >= count
    ) {
      return;
    }
    const seatId = mapping.instanceIdToSeatId[e.instanceId] ?? null;
    if (typeof document !== "undefined") {
      document.body.style.cursor = seatId ? "pointer" : "auto";
    }
    if (seatId !== hoveredSeatId) {
      onHoverSeat(seatId);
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
    if (typeof e.delta === "number" && e.delta > 5) {
      return; // Ignore orbit camera drags
    }
    if (
      typeof e.instanceId !== "number" ||
      e.instanceId < 0 ||
      e.instanceId >= count
    ) {
      return;
    }
    const seatId = mapping.instanceIdToSeatId[e.instanceId];
    if (seatId) {
      onToggleSeat(seatId);
    }
  };

  return (
    <group
      name="StaticSeatInstanceGroup"
    >
      <instancedMesh
        key={`body-${layout.layoutId}-${count}`}
        ref={bodyMeshRef}
        args={[
          geometryParts.cushionAndBackrestGeometry,
          materialSet.bodyMaterial,
          count,
        ]}
        onPointerMove={handlePointerMove}
        onPointerOut={handlePointerOut}
        onClick={handleClick}
      />
      <instancedMesh
        key={`arm-${layout.layoutId}-${count}`}
        ref={armMeshRef}
        args={[
          geometryParts.armrestsGeometry,
          materialSet.armrestMaterial,
          count,
        ]}
      />
    </group>
  );
}
