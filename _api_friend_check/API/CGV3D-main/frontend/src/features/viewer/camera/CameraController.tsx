/**
 * R3F Camera Controller managing the three camera modes:
 * - `OVERVIEW`
 * - `SEAT_SELECTION`
 * - `FIRST_PERSON_PREVIEW`
 *
 * Uses Drei `<OrbitControls>` and updates the active Three.js PerspectiveCamera
 * from the active `StaticCinemaLayout` bounds and latest selected seat position
 * without ever mutating `RoomSceneRoot`.
 */

import React, { useEffect, useMemo, useRef } from "react";
import { OrbitControls } from "@react-three/drei";
import { useThree } from "@react-three/fiber";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { useViewerStore } from "../hooks/useViewerStore";
import { viewerStore, type ViewerStore } from "../store/viewerStore";
import { computeCameraPose } from "./cameraPresets";

export interface CameraControllerProps {
  readonly store?: ViewerStore;
}

export function CameraController({
  store = viewerStore,
}: CameraControllerProps): React.JSX.Element {
  const controlsRef = useRef<OrbitControlsImpl | null>(null);
  const camera = useThree((s) => s.camera);
  const invalidate = useThree((s) => s.invalidate);

  const viewerMode = useViewerStore((s) => s.viewerMode, store);
  const cameraMode = useViewerStore((s) => s.cameraMode, store);
  const cameraResetCounter = useViewerStore((s) => s.cameraResetCounter, store);

  const staticLayout = useViewerStore((s) => s.staticLayout, store);
  const selectedSeatIds = useViewerStore((s) => s.selectedSeatIds, store);

  const grayboxFixture = useViewerStore((s) => s.grayboxFixture, store);
  const selectedSyntheticSeatIds = useViewerStore(
    (s) => s.selectedSyntheticSeatIds,
    store,
  );

  const activeBounds =
    viewerMode === "GRAYBOX_SANDBOX"
      ? grayboxFixture.bounds
      : staticLayout.bounds;

  // Pick the most recently selected seat for First-Person eye-level screen preview
  const primarySelectedSeatPosition = useMemo(() => {
    if (viewerMode === "GRAYBOX_SANDBOX") {
      let lastId: string | null = null;
      for (const id of selectedSyntheticSeatIds) {
        lastId = id;
      }
      if (!lastId) {
        return null;
      }
      return grayboxFixture.mapping.seatsById.get(lastId)?.position ?? null;
    }

    let lastSeatId: string | null = null;
    for (const id of selectedSeatIds) {
      lastSeatId = id;
    }
    if (!lastSeatId) {
      return null;
    }
    return staticLayout.mapping.seatsById.get(lastSeatId)?.position ?? null;
  }, [
    viewerMode,
    selectedSeatIds,
    staticLayout.mapping.seatsById,
    selectedSyntheticSeatIds,
    grayboxFixture.mapping.seatsById,
  ]);

  const pose = useMemo(
    () =>
      computeCameraPose(cameraMode, activeBounds, primarySelectedSeatPosition),
    [cameraMode, activeBounds, primarySelectedSeatPosition],
  );

  useEffect(() => {
    camera.position.set(pose.position[0], pose.position[1], pose.position[2]);
    if (camera instanceof THREE.PerspectiveCamera) {
      camera.fov = pose.fov;
      camera.near = 0.1;
      camera.far = 160;
      camera.updateProjectionMatrix();
    }

    const ctrl = controlsRef.current;
    if (ctrl) {
      ctrl.target.set(pose.target[0], pose.target[1], pose.target[2]);
      ctrl.update();
    } else {
      camera.lookAt(pose.target[0], pose.target[1], pose.target[2]);
    }
    invalidate();
  }, [camera, pose, cameraResetCounter, invalidate]);

  return (
    <OrbitControls
      ref={controlsRef}
      makeDefault
      enableDamping={false}
      enableZoom={pose.enableZoom}
      enablePan={pose.enablePan}
      enableRotate={pose.enableRotate}
      minDistance={pose.minDistance}
      maxDistance={pose.maxDistance}
      minPolarAngle={pose.minPolarAngle}
      maxPolarAngle={pose.maxPolarAngle}
      minAzimuthAngle={pose.minAzimuthAngle}
      maxAzimuthAngle={pose.maxAzimuthAngle}
      onChange={() => invalidate()}
    />
  );
}
