import React, { Suspense, useMemo } from 'react';
import { useGLTF } from '@react-three/drei';
import { MODEL_3D_CONFIG } from '../../data/cinemaData';

// Component con chỉ được mount khi người dùng đã bật cờ useCustomHallModel / useCustomSeatModel = true
// Nhờ vậy sẽ KHÔNG phát sinh lỗi 404 trong Console khi chưa có file .glb trong public/models/
function GLTFModelInstance({ path, scale = 1, position = [0, 0, 0], rotation = [0, 0, 0] }) {
  const { scene } = useGLTF(path);
  const cloned = useMemo(() => scene.clone(), [scene]);

  return <primitive object={cloned} scale={scale} position={position} rotation={rotation} />;
}

export function CustomHallModel() {
  if (!MODEL_3D_CONFIG.useCustomHallModel) return null;

  return (
    <Suspense fallback={null}>
      <GLTFModelInstance
        path={MODEL_3D_CONFIG.customHallModelPath}
        scale={MODEL_3D_CONFIG.hallScale}
        position={MODEL_3D_CONFIG.hallPosition}
      />
    </Suspense>
  );
}

export function CustomSeatModel({ position = [0, 0, 0], rotation = [0, 0, 0] }) {
  if (!MODEL_3D_CONFIG.useCustomSeatModel) return null;

  return (
    <Suspense fallback={null}>
      <GLTFModelInstance
        path={MODEL_3D_CONFIG.customSeatModelPath}
        scale={MODEL_3D_CONFIG.seatScale}
        position={position}
        rotation={rotation}
      />
    </Suspense>
  );
}
