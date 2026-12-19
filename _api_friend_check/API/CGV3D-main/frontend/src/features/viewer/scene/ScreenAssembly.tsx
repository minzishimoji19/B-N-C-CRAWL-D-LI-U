/**
 * Front cinema screen assembly positioned at the `-Z` front wall of the auditorium,
 * facing `+Z` toward the seats.
 *
 * Includes:
 * - Raised front stage/platform beneath the screen
 * - Acoustic front screen wall
 * - Bezel surround frame
 * - Emissive cinema screen surface
 */

import React from "react";
import type { AuditoriumBounds } from "../camera/cameraTypes";

export interface ScreenAssemblyProps {
  readonly bounds: AuditoriumBounds;
  readonly screenWidth: number;
  readonly screenHeight: number;
  readonly frameThickness: number;
  readonly stageHeight: number;
  readonly stageDepth: number;
}

export function ScreenAssembly({
  bounds,
  screenWidth,
  screenHeight,
  frameThickness,
  stageHeight,
  stageDepth,
}: ScreenAssemblyProps): React.JSX.Element {
  const [screenX, screenY, screenZ] = bounds.screenCenter;

  return (
    <group name="ScreenAssembly">
      {/* Front screen wall at -Z */}
      <mesh position={[0, bounds.height * 0.5, screenZ - 0.35]}>
        <boxGeometry args={[bounds.width, bounds.height, 0.4]} />
        <meshStandardMaterial color="#090d16" roughness={0.92} metalness={0.05} />
      </mesh>

      {/* Raised stage platform beneath the screen */}
      <mesh
        position={[
          0,
          stageHeight * 0.5,
          screenZ + stageDepth * 0.5 - 0.15,
        ]}
      >
        <boxGeometry args={[bounds.width * 0.88, stageHeight, stageDepth]} />
        <meshStandardMaterial color="#111827" roughness={0.85} metalness={0.1} />
      </mesh>

      {/* Subtle stage edge LED strip */}
      <mesh
        position={[
          0,
          stageHeight + 0.015,
          screenZ + stageDepth - 0.18,
        ]}
      >
        <boxGeometry args={[bounds.width * 0.86, 0.03, 0.05]} />
        <meshStandardMaterial
          color="#0284c7"
          emissive="#0284c7"
          emissiveIntensity={0.75}
        />
      </mesh>

      {/* Screen masking frame / bezel */}
      <mesh position={[screenX, screenY, screenZ - 0.08]}>
        <boxGeometry
          args={[
            screenWidth + frameThickness * 2,
            screenHeight + frameThickness * 2,
            0.16,
          ]}
        />
        <meshStandardMaterial color="#030712" roughness={0.9} metalness={0.15} />
      </mesh>

      {/* Emissive cinema screen surface facing +Z toward the auditorium seats */}
      <mesh position={[screenX, screenY, screenZ + 0.02]}>
        <planeGeometry args={[screenWidth, screenHeight]} />
        <meshStandardMaterial
          color="#e2e8f0"
          emissive="#38bdf8"
          emissiveIntensity={0.28}
          roughness={0.35}
          metalness={0.05}
        />
      </mesh>
    </group>
  );
}
