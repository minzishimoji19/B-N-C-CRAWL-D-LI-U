import * as THREE from 'three';

const round2 = (n) => Number(n.toFixed(2));

const _worldUp = new THREE.Vector3(0, 1, 0);
const _target = new THREE.Vector3();
const _back = new THREE.Vector3();
const _forward = new THREE.Vector3();
const _right = new THREE.Vector3();
const _camUp = new THREE.Vector3();
const _camPos = new THREE.Vector3();
const _corner = new THREE.Vector3();
const _rel = new THREE.Vector3();

function computeSeatBoundingBox(targetSeats, fallbackBox) {
  if (Array.isArray(targetSeats) && targetSeats.length > 0) {
    let minX = Infinity;
    let maxX = -Infinity;
    let minY = Infinity;
    let maxY = -Infinity;
    let minZ = Infinity;
    let maxZ = -Infinity;

    for (let i = 0; i < targetSeats.length; i++) {
      const s = targetSeats[i];
      const isSweetbox = s.type === 'sweetbox';
      const halfW = isSweetbox ? 0.76 : 0.42;
      const topH = isSweetbox ? 1.52 : 1.44; // Bao gồm chiều cao nút số ghế trên đỉnh tựa đầu

      if (s.x - halfW < minX) minX = s.x - halfW;
      if (s.x + halfW > maxX) maxX = s.x + halfW;
      if (s.y < minY) minY = s.y;
      if (s.y + topH > maxY) maxY = s.y + topH;
      if (s.z - 0.52 < minZ) minZ = s.z - 0.52;
      if (s.z + 0.52 > maxZ) maxZ = s.z + 0.52;
    }

    return { minX, maxX, minY, maxY, minZ, maxZ };
  }

  return (
    fallbackBox || {
      minX: -3.5,
      maxX: 3.5,
      minY: 0.18,
      maxY: 3.8,
      minZ: -4.6,
      maxZ: 5.6,
    }
  );
}

/**
 * Tính vị trí, điểm nhìn (đúng tâm thật của bounding box) và FOV theo 8 đỉnh bounding box 3D
 * cho cả 2 góc 'ceiling' (Trên trần) và 'from-screen' (Từ màn hình),
 * đảm bảo toàn bộ ghế mục tiêu nằm gọn giữa khung hình và không cắt ghế ở 2 biên.
 */
export function fitCameraToSeats({
  targetSeats = null,
  targetBox = null,
  viewType = 'ceiling',
  aspect = 1.75,
  room,
  screen,
  isZoomedZone = false,
}) {
  const safeAspect = Math.max(0.65, Number(aspect) || 1.75);
  const box = computeSeatBoundingBox(targetSeats, targetBox);

  const safeMinX = -(room.width / 2 - 0.45);
  const safeMaxX = room.width / 2 - 0.45;
  const safeMaxY = room.height - 0.35;
  const safeMaxZ = room.backZ - 0.5;
  const safeMinZ = screen.z + 0.35;

  const boxD = Math.max(1.2, box.maxZ - box.minZ);
  _target.set(
    (box.minX + box.maxX) / 2,
    (box.minY + box.maxY) / 2,
    (box.minZ + box.maxZ) / 2
  );

  // Góc cao chuẩn theo từng chế độ
  const elevDeg =
    viewType === 'from-screen'
      ? isZoomedZone
        ? boxD < 4.2
          ? 25
          : 30
        : 23
      : isZoomedZone
        ? 58
        : 62;
  const elevRad = THREE.MathUtils.degToRad(elevDeg);
  const zSign = viewType === 'from-screen' ? -1 : 1;

  _back.set(0, Math.sin(elevRad), zSign * Math.cos(elevRad)).normalize();
  _forward.copy(_back).negate();
  _right.crossVectors(_forward, _worldUp).normalize();
  _camUp.crossVectors(_right, _forward).normalize();

  const baseFov = isZoomedZone ? 48 : 54;
  const usableFracX = 0.85; // Chừa lề trái/phải ~7.5% mỗi bên để không cắt ghế biên
  const usableFracY = !isZoomedZone && viewType === 'from-screen' ? 0.68 : 0.74; // Trừ khoảng HUD trên & thanh chọn hạng ghế dưới
  const halfBaseTan = Math.tan(THREE.MathUtils.degToRad(baseFov / 2));
  const tanV = halfBaseTan * usableFracY;
  const tanH = halfBaseTan * safeAspect * usableFracX;

  const xs = [box.minX, box.maxX];
  const ys = [box.minY, box.maxY];
  const zs = [box.minZ, box.maxZ];

  let requiredDist = isZoomedZone ? 2.1 : 4.2;
  for (let ix = 0; ix < 2; ix++) {
    for (let iy = 0; iy < 2; iy++) {
      for (let iz = 0; iz < 2; iz++) {
        _corner.set(xs[ix], ys[iy], zs[iz]).sub(_target);
        const dx = Math.abs(_corner.dot(_right));
        const dy = Math.abs(_corner.dot(_camUp));
        const dz = _corner.dot(_back);
        requiredDist = Math.max(requiredDist, dz + dx / tanH, dz + dy / tanV);
      }
    }
  }

  _camPos.copy(_target).addScaledVector(_back, requiredDist);
  _camPos.x = THREE.MathUtils.clamp(_camPos.x, safeMinX, safeMaxX);
  _camPos.y = THREE.MathUtils.clamp(_camPos.y, 1.6, safeMaxY);
  _camPos.z = THREE.MathUtils.clamp(_camPos.z, safeMinZ, safeMaxZ);

  // Chiếu lại 8 đỉnh từ vị trí camera sau kẹp biên để bảo đảm 0% cắt ghế nếu phòng quá rộng
  _forward.subVectors(_target, _camPos).normalize();
  _right.crossVectors(_forward, _worldUp).normalize();
  _camUp.crossVectors(_right, _forward).normalize();

  let reqTanV = 0;
  let reqTanH = 0;
  for (let ix = 0; ix < 2; ix++) {
    for (let iy = 0; iy < 2; iy++) {
      for (let iz = 0; iz < 2; iz++) {
        _rel.set(xs[ix], ys[iy], zs[iz]).sub(_camPos);
        const depth = Math.max(0.6, _rel.dot(_forward));
        reqTanV = Math.max(reqTanV, Math.abs(_rel.dot(_camUp)) / (depth * usableFracY));
        reqTanH = Math.max(
          reqTanH,
          Math.abs(_rel.dot(_right)) / (depth * safeAspect * usableFracX)
        );
      }
    }
  }

  const reqFov = Math.ceil(THREE.MathUtils.radToDeg(2 * Math.atan(Math.max(reqTanV, reqTanH))));
  const fov = Math.round(THREE.MathUtils.clamp(Math.max(baseFov, reqFov), 36, 80));

  return {
    position: [round2(_camPos.x), round2(_camPos.y), round2(_camPos.z)],
    target: [round2(_target.x), round2(_target.y), round2(_target.z)],
    fov,
  };
}

export const computeFittedCamera = fitCameraToSeats;
