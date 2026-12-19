/**
 * Auditorium aisles (left inner aisle, right inner aisle, and outer side walkways)
 * with subtle low-luminance warm aisle step markers per row.
 */

import React, { useMemo } from "react";
import { computeSeatColumnX } from "../seats/seatLayoutGenerator";
import type { GrayboxRoomConfig } from "../seats/seatTypes";

export interface AislesProps {
  readonly config: GrayboxRoomConfig;
}

interface AisleRowStep {
  readonly rowIndex: number;
  readonly y: number;
  readonly z: number;
}

export function Aisles({ config }: AislesProps): React.JSX.Element {
  const aisleXPositions = useMemo(() => {
    const leftBankCount = Math.floor(config.seatsPerRow * 0.25);
    const rightBankStart = config.seatsPerRow - leftBankCount;

    const leftInnerEdge = computeSeatColumnX(leftBankCount - 1, config).x;
    const centerLeftEdge = computeSeatColumnX(leftBankCount, config).x;
    const leftAisleCenterX = (leftInnerEdge + centerLeftEdge) * 0.5;

    const centerRightEdge = computeSeatColumnX(rightBankStart - 1, config).x;
    const rightInnerEdge = computeSeatColumnX(rightBankStart, config).x;
    const rightAisleCenterX = (centerRightEdge + rightInnerEdge) * 0.5;

    return {
      leftAisleCenterX,
      rightAisleCenterX,
      stripWidth: Math.max(0.55, config.aisleWidth * 0.58),
    };
  }, [config]);

  const rowSteps = useMemo<readonly AisleRowStep[]>(() => {
    const steps: AisleRowStep[] = [];
    for (let r = 0; r < config.rowCount; r += 1) {
      steps.push({
        rowIndex: r,
        y:
          config.firstRowElevationY +
          r * config.rowElevationStepY +
          0.012,
        z: config.firstRowZ + r * config.rowSpacing,
      });
    }
    return steps;
  }, [config]);

  return (
    <group name="AuditoriumAisles">
      {rowSteps.map((step) => (
        <group key={step.rowIndex}>
          {/* Left internal aisle carpet & step marker */}
          <mesh
            position={[
              aisleXPositions.leftAisleCenterX,
              step.y,
              step.z,
            ]}
          >
            <boxGeometry
              args={[
                aisleXPositions.stripWidth,
                0.015,
                config.rowSpacing * 0.96,
              ]}
            />
            <meshStandardMaterial color="#1e293b" roughness={0.92} />
          </mesh>
          <mesh
            position={[
              aisleXPositions.leftAisleCenterX,
              step.y + 0.008,
              step.z - config.rowSpacing * 0.42,
            ]}
          >
            <boxGeometry args={[aisleXPositions.stripWidth * 0.7, 0.01, 0.04]} />
            <meshStandardMaterial
              color="#f59e0b"
              emissive="#f59e0b"
              emissiveIntensity={0.45}
            />
          </mesh>

          {/* Right internal aisle carpet & step marker */}
          <mesh
            position={[
              aisleXPositions.rightAisleCenterX,
              step.y,
              step.z,
            ]}
          >
            <boxGeometry
              args={[
                aisleXPositions.stripWidth,
                0.015,
                config.rowSpacing * 0.96,
              ]}
            />
            <meshStandardMaterial color="#1e293b" roughness={0.92} />
          </mesh>
          <mesh
            position={[
              aisleXPositions.rightAisleCenterX,
              step.y + 0.008,
              step.z - config.rowSpacing * 0.42,
            ]}
          >
            <boxGeometry args={[aisleXPositions.stripWidth * 0.7, 0.01, 0.04]} />
            <meshStandardMaterial
              color="#f59e0b"
              emissive="#f59e0b"
              emissiveIntensity={0.45}
            />
          </mesh>
        </group>
      ))}
    </group>
  );
}
