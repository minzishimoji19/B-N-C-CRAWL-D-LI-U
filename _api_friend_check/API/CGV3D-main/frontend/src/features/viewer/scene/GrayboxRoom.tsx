/**
 * Complete procedural graybox cinema auditorium geometry:
 * - Auditorium floor & stepped risers (`AuditoriumFloor`)
 * - Front screen wall, stage, frame, and emissive cinema screen (`ScreenAssembly`)
 * - Left & right acoustic walls with architectural wall sconces/panels
 * - Rear wall with projection booth window
 * - Ceiling acoustic baffles
 * - Walkways and illuminated aisle markers (`Aisles`)
 */

import React from "react";
import type { GrayboxRoomFixture } from "../fixtures/grayboxRoomFixture";
import { Aisles } from "./Aisles";
import { AuditoriumFloor } from "./AuditoriumFloor";
import { ScreenAssembly } from "./ScreenAssembly";

export interface AuditoriumShellGeometry {
  readonly bounds: GrayboxRoomFixture["bounds"];
  readonly config: GrayboxRoomFixture["config"];
  readonly screenDimensions: GrayboxRoomFixture["screenDimensions"];
}

export interface GrayboxRoomProps {
  readonly fixture: AuditoriumShellGeometry;
}

export function GrayboxRoom({ fixture }: GrayboxRoomProps): React.JSX.Element {
  const { bounds, config, screenDimensions } = fixture;
  const screenZ = bounds.screenCenter[2];
  const lastRowZ =
    config.firstRowZ + (config.rowCount - 1) * config.rowSpacing;
  const rearWallZ = lastRowZ + 2.2;
  const roomCenterZ = (screenZ + rearWallZ) * 0.5;
  const halfWidth = bounds.width * 0.5;

  return (
    <group name="GrayboxRoom">
      <AuditoriumFloor bounds={bounds} config={config} />
      <Aisles config={config} />
      <ScreenAssembly
        bounds={bounds}
        screenWidth={screenDimensions.width}
        screenHeight={screenDimensions.height}
        frameThickness={screenDimensions.frameThickness}
        stageHeight={screenDimensions.stageHeight}
        stageDepth={screenDimensions.stageDepth}
      />

      {/* Left Auditorium Wall */}
      <mesh position={[-halfWidth, bounds.height * 0.5, roomCenterZ]}>
        <boxGeometry args={[0.3, bounds.height, bounds.depth]} />
        <meshStandardMaterial color="#111827" roughness={0.92} metalness={0.05} />
      </mesh>

      {/* Right Auditorium Wall */}
      <mesh position={[halfWidth, bounds.height * 0.5, roomCenterZ]}>
        <boxGeometry args={[0.3, bounds.height, bounds.depth]} />
        <meshStandardMaterial color="#111827" roughness={0.92} metalness={0.05} />
      </mesh>

      {/* Rear Auditorium Wall & Projection Window */}
      <mesh position={[0, bounds.height * 0.5, rearWallZ]}>
        <boxGeometry args={[bounds.width, bounds.height, 0.35]} />
        <meshStandardMaterial color="#0f172a" roughness={0.92} metalness={0.05} />
      </mesh>
      <mesh position={[0, bounds.height * 0.78, rearWallZ - 0.2]}>
        <boxGeometry args={[2.2, 0.9, 0.1]} />
        <meshStandardMaterial
          color="#1e293b"
          emissive="#38bdf8"
          emissiveIntensity={0.2}
        />
      </mesh>

      {/* Upper Ceiling Acoustic Canopy (semi-open to keep Overview & Seat Selection camera unobstructed) */}
      <mesh position={[0, bounds.height + 0.15, screenZ + 3.5]}>
        <boxGeometry args={[bounds.width, 0.25, 7.0]} />
        <meshStandardMaterial color="#090d16" roughness={0.95} />
      </mesh>
    </group>
  );
}
