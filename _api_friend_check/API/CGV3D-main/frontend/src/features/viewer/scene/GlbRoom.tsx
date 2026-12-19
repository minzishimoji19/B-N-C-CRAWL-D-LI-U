import React, { Component, useMemo } from "react";
import { useGLTF } from "@react-three/drei";
import type { Object3D } from "three";
import { redactCapabilityToken } from "../../../lib/utils/urlRedaction";
import {
  getRoomAssetIdentity,
  type RoomAssetContract,
} from "../assets/roomAsset";

interface GlbRoomProps {
  readonly asset: RoomAssetContract;
}

interface GlbRoomBoundaryProps {
  readonly asset: RoomAssetContract;
  readonly fallback: React.ReactNode;
  readonly children: React.ReactNode;
  readonly onError?: (() => void) | undefined;
}

interface GlbRoomBoundaryState {
  readonly failed: boolean;
}

class GlbRoomBoundary extends Component<
  GlbRoomBoundaryProps,
  GlbRoomBoundaryState
> {
  public state: GlbRoomBoundaryState = { failed: false };

  public static getDerivedStateFromError(): GlbRoomBoundaryState {
    return { failed: true };
  }

  public componentDidCatch(error: unknown): void {
    const message = error instanceof Error ? error.message : "unknown loader error";
    console.error(
      "[viewer] GLB asset failed; using graybox fallback",
      redactCapabilityToken(`${this.props.asset.versionId}: ${message}`),
    );
    this.props.onError?.();
  }

  public componentDidUpdate(previousProps: GlbRoomBoundaryProps): void {
    if (getRoomAssetIdentity(previousProps.asset) !== getRoomAssetIdentity(this.props.asset)) {
      this.setState({ failed: false });
    }
  }

  public render(): React.ReactNode {
    return this.state.failed ? this.props.fallback : this.props.children;
  }
}

function LoadedGlbRoom({ asset }: GlbRoomProps): React.JSX.Element {
  const gltf = useGLTF(asset.url);
  const scene = useMemo<Object3D>(() => gltf.scene.clone(true), [gltf.scene]);

  return <primitive object={scene} dispose={null} />;
}

export interface GlbRoomSceneProps {
  readonly asset: RoomAssetContract;
  readonly fallback: React.ReactNode;
  readonly onError?: (() => void) | undefined;
}

export function GlbRoomScene({
  asset,
  fallback,
  onError,
}: GlbRoomSceneProps): React.JSX.Element {
  return (
    <GlbRoomBoundary
      key={getRoomAssetIdentity(asset)}
      asset={asset}
      fallback={fallback}
      onError={onError}
    >
      <LoadedGlbRoom asset={asset} />
    </GlbRoomBoundary>
  );
}
