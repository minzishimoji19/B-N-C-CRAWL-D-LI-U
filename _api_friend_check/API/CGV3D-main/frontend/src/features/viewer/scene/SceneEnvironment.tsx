/**
 * 3D Scene environment configuring background color, subtle depth fog, and `LightingRig`.
 */

import React from "react";
import type { AuditoriumBounds } from "../camera/cameraTypes";
import { LightingRig } from "./LightingRig";

export interface SceneEnvironmentProps {
  readonly bounds: AuditoriumBounds;
}

export function SceneEnvironment({
  bounds,
}: SceneEnvironmentProps): React.JSX.Element {
  return (
    <>
      <color attach="background" args={["#070b14"]} />
      <fog attach="fog" args={["#070b14", 26, 68]} />
      <LightingRig bounds={bounds} />
    </>
  );
}
