import { useEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { useFrame, useThree } from '@react-three/fiber';
import { getStandardAuditoriumLayout } from '../../config/cinemaFormats';
import { fitCameraToSeats } from './cameraFit';

const MAX_YAW_OFFSET = THREE.MathUtils.degToRad(120); // ±120° nhìn trái/phải
const MIN_PITCH = THREE.MathUtils.degToRad(-25); // Cúi tối đa -25°
const MAX_PITCH = THREE.MathUtils.degToRad(45); // Ngẩng tối đa +45°

// Đúng 2 góc Camera khóa cứng cho Chế độ 1 (Đang chọn ghế)
export const CAMERA_PRESETS = [
  {
    id: 'ceiling',
    label: 'Trên trần',
  },
  {
    id: 'from-screen',
    label: 'Từ màn hình',
  },
];

export default function CameraController({
  viewMode,
  selectedSeat,
  activePresetId = 'ceiling',
  activeZone = null,
  targetSeats = null,
  formatConfig = getStandardAuditoriumLayout().config,
}) {
  const { camera, gl, events, size, invalidate } = useThree();
  const isPov = viewMode === 'pov' && Boolean(selectedSeat);
  const aspect = size.width / Math.max(1, size.height);

  const initializedRef = useRef(false);
  const currentLookAtRef = useRef(new THREE.Vector3(0, 1.4, -0.8));
  const lookDirRef = useRef(new THREE.Vector3());
  const desiredTargetRef = useRef(new THREE.Vector3());
  const desiredPosRef = useRef(new THREE.Vector3());

  // Góc xoay tự do tại chỗ trong Chế độ 2 (POV)
  const targetOffsetsRef = useRef({ yaw: 0, pitch: 0 });
  const currentOffsetsRef = useRef({ yaw: 0, pitch: 0 });
  const dragStateRef = useRef({ active: false, lastX: 0, lastY: 0 });

  const screenCenter = useMemo(
    () => new THREE.Vector3(0, formatConfig.screen.centerY, formatConfig.screen.z),
    [formatConfig.screen.centerY, formatConfig.screen.z]
  );

  // Tính vị trí gốc & hướng nhìn gốc từ mắt ghế -> màn hình
  const povBase = useMemo(() => {
    if (!isPov || !selectedSeat) return null;
    const isSweetbox = selectedSeat.type === 'sweetbox';
    const eye = new THREE.Vector3(
      selectedSeat.x,
      selectedSeat.y + (isSweetbox ? 1.0 : 1.04),
      selectedSeat.z + (isSweetbox ? -0.12 : -0.14)
    );
    const dir = new THREE.Vector3().subVectors(screenCenter, eye).normalize();
    const baseYaw = Math.atan2(dir.x, -dir.z);
    const basePitch = Math.asin(THREE.MathUtils.clamp(dir.y, -0.95, 0.95));
    return { eye, baseYaw, basePitch };
  }, [isPov, selectedSeat, screenCenter]);

  // Preset đang chọn cho Chế độ 1: tự động fit khít 8 đỉnh bounding box mục tiêu & aspect thực tế
  const activePreset = useMemo(() => {
    return fitCameraToSeats({
      targetSeats,
      targetBox: activeZone?.bounds || formatConfig.seatBounds,
      viewType: activePresetId === 'from-screen' ? 'from-screen' : 'ceiling',
      aspect,
      room: formatConfig.room,
      screen: formatConfig.screen,
      isZoomedZone: Boolean(activeZone),
    });
  }, [
    targetSeats,
    activePresetId,
    activeZone,
    aspect,
    formatConfig.seatBounds,
    formatConfig.room,
    formatConfig.screen,
  ]);

  // Đặt camera đúng góc mặc định ngay khung hình đầu tiên
  useEffect(() => {
    if (!initializedRef.current) {
      camera.position.set(...activePreset.position);
      currentLookAtRef.current.set(...activePreset.target);
      camera.fov = activePreset.fov;
      camera.updateProjectionMatrix();
      camera.lookAt(currentLookAtRef.current);
      initializedRef.current = true;
      invalidate();
    }
  }, [camera, activePreset, invalidate]);

  // Reset góc nhìn về thẳng màn hình mỗi khi chuyển ghế hoặc thoát POV
  useEffect(() => {
    targetOffsetsRef.current = { yaw: 0, pitch: 0 };
    if (!isPov) {
      currentOffsetsRef.current = { yaw: 0, pitch: 0 };
    }
    invalidate();
  }, [isPov, selectedSeat?.id, activePreset, activeZone, invalidate]);

  // Lắng nghe kéo/vuốt trực tiếp trên container/canvas CHỈ khi đang ở Chế độ 2 (POV)
  useEffect(() => {
    const dom = events.connected || gl.domElement.parentNode || gl.domElement;
    if (!dom || !isPov || !povBase) return undefined;

    const handlePointerDown = (e) => {
      dragStateRef.current = { active: true, lastX: e.clientX, lastY: e.clientY };
    };

    const handlePointerMove = (e) => {
      if (!dragStateRef.current.active) return;
      const dx = e.clientX - dragStateRef.current.lastX;
      const dy = e.clientY - dragStateRef.current.lastY;
      dragStateRef.current.lastX = e.clientX;
      dragStateRef.current.lastY = e.clientY;

      const sensitivity = 0.0045;
      const nextYaw = THREE.MathUtils.clamp(
        targetOffsetsRef.current.yaw - dx * sensitivity,
        -MAX_YAW_OFFSET,
        MAX_YAW_OFFSET
      );

      const minPitchOffset = MIN_PITCH - povBase.basePitch;
      const maxPitchOffset = MAX_PITCH - povBase.basePitch;
      const nextPitch = THREE.MathUtils.clamp(
        targetOffsetsRef.current.pitch + dy * sensitivity,
        minPitchOffset,
        maxPitchOffset
      );

      targetOffsetsRef.current = { yaw: nextYaw, pitch: nextPitch };
      invalidate();
    };

    const stopDrag = () => {
      dragStateRef.current.active = false;
    };

    dom.addEventListener('pointerdown', handlePointerDown);
    window.addEventListener('pointermove', handlePointerMove);
    window.addEventListener('pointerup', stopDrag);
    window.addEventListener('pointercancel', stopDrag);

    return () => {
      dom.removeEventListener('pointerdown', handlePointerDown);
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerup', stopDrag);
      window.removeEventListener('pointercancel', stopDrag);
      dragStateRef.current.active = false;
    };
  }, [gl, events, isPov, povBase, invalidate]);

  // Nội suy mượt cho cả 2 chế độ + FOV thích ứng định dạng (~0.5-0.6s)
  useFrame((_, delta) => {
    const dt = Math.min(delta, 0.05);
    const moveAlpha = 1 - Math.exp(-5.8 * dt);
    let moving = false;

    const targetFov = isPov ? formatConfig.cameras.povFov : activePreset.fov;
    if (Math.abs(camera.fov - targetFov) > 0.03) {
      camera.fov = THREE.MathUtils.lerp(camera.fov, targetFov, moveAlpha);
      camera.updateProjectionMatrix();
      moving = true;
    } else if (camera.fov !== targetFov) {
      camera.fov = targetFov;
      camera.updateProjectionMatrix();
    }

    if (isPov && povBase) {
      const rotAlpha = 1 - Math.exp(-10.0 * dt);
      if (Math.abs(currentOffsetsRef.current.yaw - targetOffsetsRef.current.yaw) > 1e-4) {
        currentOffsetsRef.current.yaw = THREE.MathUtils.lerp(
          currentOffsetsRef.current.yaw,
          targetOffsetsRef.current.yaw,
          rotAlpha
        );
        moving = true;
      } else {
        currentOffsetsRef.current.yaw = targetOffsetsRef.current.yaw;
      }

      if (Math.abs(currentOffsetsRef.current.pitch - targetOffsetsRef.current.pitch) > 1e-4) {
        currentOffsetsRef.current.pitch = THREE.MathUtils.lerp(
          currentOffsetsRef.current.pitch,
          targetOffsetsRef.current.pitch,
          rotAlpha
        );
        moving = true;
      } else {
        currentOffsetsRef.current.pitch = targetOffsetsRef.current.pitch;
      }

      const yaw = povBase.baseYaw + currentOffsetsRef.current.yaw;
      const pitch = THREE.MathUtils.clamp(
        povBase.basePitch + currentOffsetsRef.current.pitch,
        MIN_PITCH,
        MAX_PITCH
      );

      const cosPitch = Math.cos(pitch);
      lookDirRef.current.set(
        Math.sin(yaw) * cosPitch,
        Math.sin(pitch),
        -Math.cos(yaw) * cosPitch
      );
      desiredTargetRef.current.copy(povBase.eye).addScaledVector(lookDirRef.current, 10);

      if (camera.position.distanceToSquared(povBase.eye) > 1e-5) {
        camera.position.lerp(povBase.eye, moveAlpha);
        moving = true;
      } else {
        camera.position.copy(povBase.eye);
      }

      if (currentLookAtRef.current.distanceToSquared(desiredTargetRef.current) > 1e-5) {
        currentLookAtRef.current.lerp(desiredTargetRef.current, Math.max(moveAlpha, rotAlpha));
        moving = true;
      } else {
        currentLookAtRef.current.copy(desiredTargetRef.current);
      }

      camera.lookAt(currentLookAtRef.current);
      if (moving) invalidate();
      return;
    }

    // Chế độ 1: Khóa cứng về 1 trong 2 preset
    desiredPosRef.current.set(...activePreset.position);
    desiredTargetRef.current.set(...activePreset.target);

    if (camera.position.distanceToSquared(desiredPosRef.current) > 1e-5) {
      camera.position.lerp(desiredPosRef.current, moveAlpha);
      moving = true;
    } else {
      camera.position.copy(desiredPosRef.current);
    }

    if (currentLookAtRef.current.distanceToSquared(desiredTargetRef.current) > 1e-5) {
      currentLookAtRef.current.lerp(desiredTargetRef.current, moveAlpha);
      moving = true;
    } else {
      currentLookAtRef.current.copy(desiredTargetRef.current);
    }

    camera.lookAt(currentLookAtRef.current);
    if (moving) invalidate();
  });

  return null;
}