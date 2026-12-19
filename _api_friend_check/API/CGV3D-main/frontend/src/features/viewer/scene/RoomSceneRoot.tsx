/**
 * Canonical `MODEL_LOCAL` Coordinate Space Root (`RoomSceneRoot`).
 *
 * CRITICAL CONTRACT:
 * - Position MUST be `(0, 0, 0)`
 * - Rotation MUST be identity `(0, 0, 0)` / quaternion `(0, 0, 0, 1)`
 * - Scale MUST be `(1, 1, 1)`
 * - Never auto-centers, rescales, or applies hidden offsets to room geometry or seat anchors.
 */

import React from "react";

export const ROOM_SCENE_ROOT_TRANSFORM = {
  position: [0, 0, 0] as const,
  rotation: [0, 0, 0] as const,
  scale: [1, 1, 1] as const,
  quaternion: [0, 0, 0, 1] as const,
} as const;

export interface RoomSceneRootProps {
  readonly children: React.ReactNode;
}

export function RoomSceneRoot({
  children,
}: RoomSceneRootProps): React.JSX.Element {
  return (
    <group
      name="RoomSceneRoot"
      position={[...ROOM_SCENE_ROOT_TRANSFORM.position]}
      rotation={[...ROOM_SCENE_ROOT_TRANSFORM.rotation]}
      scale={[...ROOM_SCENE_ROOT_TRANSFORM.scale]}
    >
      {children}
    </group>
  );
}
