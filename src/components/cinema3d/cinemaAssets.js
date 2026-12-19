import * as THREE from 'three';

// ============================================================================
// TÀI NGUYÊN 3D DÙNG CHUNG (GEOMETRY BO TRÒN, TEXTURE NHẸ & VẬT LIỆU PBR)
// Tối ưu để tái sử dụng cho InstancedMesh -> mượt 60fps trên điện thoại 4G
// ============================================================================

/**
 * Tạo khối hộp bo góc mềm mại bằng ExtrudeGeometry và căn giữa tâm (0,0,0)
 */
export function createRoundedRectExtrude(width, height, depth, radius = 0.04, bevel = 0.02, options = {}) {
  const { bevelSegments = 2, curveSegments = 5 } = options;
  const w = Math.max(0.02, width - bevel * 2);
  const h = Math.max(0.02, height - bevel * 2);
  const r = Math.min(radius, w / 2 - 0.002, h / 2 - 0.002);
  const hw = w / 2;
  const hh = h / 2;

  const shape = new THREE.Shape();
  shape.moveTo(-hw + r, -hh);
  shape.lineTo(hw - r, -hh);
  shape.quadraticCurveTo(hw, -hh, hw, -hh + r);
  shape.lineTo(hw, hh - r);
  shape.quadraticCurveTo(hw, hh, hw - r, hh);
  shape.lineTo(-hw + r, hh);
  shape.quadraticCurveTo(-hw, hh, -hw, hh - r);
  shape.lineTo(-hw, -hh + r);
  shape.quadraticCurveTo(-hw, -hh, -hw + r, -hh);

  const extrudeDepth = Math.max(0.01, depth - bevel * 2);
  const geo = new THREE.ExtrudeGeometry(shape, {
    depth: extrudeDepth,
    bevelEnabled: true,
    bevelThickness: bevel,
    bevelSize: bevel,
    bevelSegments,
    curveSegments,
  });

  geo.center();
  geo.computeVertexNormals();
  return geo;
}

/**
 * Tạo 1 texture 256x256 tileable vân vải nỉ/nhung mềm mịn dùng chung cho bumpMap & roughnessMap
 */
export function createSoftFeltWeaveTexture256() {
  const size = 256;
  const canvas = document.createElement('canvas');
  canvas.width = size;
  canvas.height = size;
  const ctx = canvas.getContext('2d');
  const img = ctx.createImageData(size, size);
  const data = img.data;

  for (let y = 0; y < size; y++) {
    for (let x = 0; x < size; x++) {
      // Vân dệt chéo 4px mịn + vi sợi nhẹ, giữ trong khoảng [212..244] để vừa làm bump vừa làm roughnessMap lì dịu
      const twill = ((x + y) % 4 < 2 ? 4 : -4) + ((x - y + size) % 8 < 2 ? 3 : -2);
      const fiber = (((x * 37 + y * 91) ^ (x * 13 - y * 29)) & 15) - 7;
      const v = Math.max(212, Math.min(244, Math.round(228 + twill + fiber * 0.7)));
      const idx = (y * size + x) * 4;
      data[idx] = v;
      data[idx + 1] = v;
      data[idx + 2] = v;
      data[idx + 3] = 255;
    }
  }
  ctx.putImageData(img, 0, 0);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.NoColorSpace;
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(6, 6);
  texture.anisotropy = 4;
  texture.needsUpdate = true;
  return texture;
}

/**
 * Tạo hốc để nước rỗng lòng sâu bằng LatheGeometry (có gờ miệng bo tròn & đáy lõm tối)
 */
export function createHollowCupholderGeometry(options = {}) {
  const {
    radialSegments = 20,
    outerRadius = 0.035,
    outerBottomRadius = 0.029,
    rimRadius = 0.04,
    innerTopRadius = 0.031,
    innerBottomRadius = 0.025,
    depth = 0.078,
    rimHeight = 0.007,
  } = options;

  const points = [
    new THREE.Vector2(0.0005, -depth),
    new THREE.Vector2(outerBottomRadius, -depth),
    new THREE.Vector2(outerRadius, -0.008),
    new THREE.Vector2(rimRadius, -0.008),
    new THREE.Vector2(rimRadius, rimHeight * 0.55),
    new THREE.Vector2(rimRadius - 0.0025, rimHeight),
    new THREE.Vector2(innerTopRadius + 0.0025, rimHeight),
    new THREE.Vector2(innerTopRadius, rimHeight * 0.45),
    new THREE.Vector2(innerBottomRadius, -depth + 0.008),
    new THREE.Vector2(0.0005, -depth + 0.008),
  ];

  const geo = new THREE.LatheGeometry(points, radialSegments);
  geo.computeVertexNormals();
  return geo;
}

/**
 * Tạo bumpMap họa tiết vải nỉ / nhung siêu nhẹ (128x128)
 */
export function createFabricBumpTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');

  ctx.fillStyle = '#808080';
  ctx.fillRect(0, 0, 128, 128);

  for (let y = 0; y < 128; y += 4) {
    for (let x = 0; x < 128; x += 4) {
      const shade = ((x + y) % 8 === 0) ? 148 : 112;
      ctx.fillStyle = `rgb(${shade},${shade},${shade})`;
      ctx.fillRect(x, y, 2, 2);
    }
  }

  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(4, 4);
  return texture;
}

/**
 * Tạo texture thảm sàn rạp chiếu phim tối màu (256x256)
 */
export function createCarpetTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');

  ctx.fillStyle = '#14121D';
  ctx.fillRect(0, 0, 256, 256);

  // Vân dệt chìm + điểm nhấn rất nhẹ
  for (let y = 0; y < 256; y += 8) {
    ctx.fillStyle = y % 16 === 0 ? 'rgba(255,255,255,0.025)' : 'rgba(0,0,0,0.16)';
    ctx.fillRect(0, y, 256, 4);
  }
  for (let x = 0; x < 256; x += 16) {
    ctx.fillStyle = 'rgba(229, 9, 20, 0.035)';
    ctx.fillRect(x, 0, 3, 256);
  }

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(10, 10);
  return texture;
}

/**
 * Tạo biển số hàng phát sáng theo khu vực (A-B Thường, C-G VIP, H Sweetbox)
 */
export function createRowBadgeTexture(letter, zoneType = 'vip') {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');

  const styles = {
    standard: { bg: '#1A1116', border: '#F87171', text: '#FFFFFF' },
    vip: { bg: '#14101A', border: '#F5B73B', text: '#FDE68A' },
    sweetbox: { bg: '#1F0E1B', border: '#F472B6', text: '#FBCFE8' },
  };
  const palette = styles[zoneType] || styles.vip;

  ctx.fillStyle = palette.bg;
  ctx.fillRect(0, 0, 128, 128);

  ctx.strokeStyle = palette.border;
  ctx.lineWidth = 8;
  ctx.strokeRect(8, 8, 112, 112);

  ctx.fillStyle = palette.text;
  ctx.font = '800 72px sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(letter, 64, 68);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}


/**
 * Tạo cặp map + bumpMap thảm sàn rạp tối màu nhám lì (256x256)
 */
export function createCarpetMaps() {
  const colorCanvas = document.createElement('canvas');
  colorCanvas.width = 256;
  colorCanvas.height = 256;
  const cCtx = colorCanvas.getContext('2d');

  const bumpCanvas = document.createElement('canvas');
  bumpCanvas.width = 256;
  bumpCanvas.height = 256;
  const bCtx = bumpCanvas.getContext('2d');

  cCtx.fillStyle = '#15121B';
  cCtx.fillRect(0, 0, 256, 256);

  bCtx.fillStyle = '#808080';
  bCtx.fillRect(0, 0, 256, 256);

  for (let y = 0; y < 256; y += 3) {
    for (let x = 0; x < 256; x += 3) {
      const hash = ((x * 73 + y * 151) % 37) / 37;
      const v = Math.floor(14 + hash * 14);
      cCtx.fillStyle = `rgb(${v + 4}, ${v}, ${v + 8})`;
      cCtx.fillRect(x, y, 2, 2);

      const bv = Math.floor(96 + hash * 64);
      bCtx.fillStyle = `rgb(${bv}, ${bv}, ${bv})`;
      bCtx.fillRect(x, y, 2, 2);
    }
  }

  const map = new THREE.CanvasTexture(colorCanvas);
  map.colorSpace = THREE.SRGBColorSpace;
  map.wrapS = THREE.RepeatWrapping;
  map.wrapT = THREE.RepeatWrapping;
  map.repeat.set(14, 14);

  const bumpMap = new THREE.CanvasTexture(bumpCanvas);
  bumpMap.wrapS = THREE.RepeatWrapping;
  bumpMap.wrapT = THREE.RepeatWrapping;
  bumpMap.repeat.set(14, 14);

  return { map, bumpMap };
}

/**
 * Tạo bumpMap sợi nỉ tiêu âm mịn cho vách tường (128x128)
 */
export function createAcousticFeltBumpTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');

  ctx.fillStyle = '#808080';
  ctx.fillRect(0, 0, 128, 128);

  for (let y = 0; y < 128; y += 2) {
    for (let x = 0; x < 128; x += 2) {
      const n = ((x * 31 + y * 59) % 23) / 23;
      const b = Math.floor(110 + n * 40);
      ctx.fillStyle = `rgb(${b},${b},${b})`;
      ctx.fillRect(x, y, 2, 2);
    }
  }

  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = THREE.RepeatWrapping;
  texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(8, 8);
  return texture;
}

/**
 * Tạo quầng sáng 2 chiều (hắt lên trên & xuống dưới) cho đèn tường wall sconce
 */
export function createUpDownSconceGlowTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');

  ctx.clearRect(0, 0, 128, 256);

  // Nón sáng hắt lên trên
  const upGrad = ctx.createRadialGradient(64, 118, 4, 64, 52, 95);
  upGrad.addColorStop(0, 'rgba(255, 198, 112, 0.72)');
  upGrad.addColorStop(0.45, 'rgba(245, 158, 11, 0.24)');
  upGrad.addColorStop(1, 'rgba(245, 158, 11, 0)');
  ctx.fillStyle = upGrad;
  ctx.fillRect(0, 0, 128, 128);

  // Nón sáng hắt xuống dưới
  const downGrad = ctx.createRadialGradient(64, 138, 4, 64, 204, 95);
  downGrad.addColorStop(0, 'rgba(255, 198, 112, 0.72)');
  downGrad.addColorStop(0.45, 'rgba(245, 158, 11, 0.24)');
  downGrad.addColorStop(1, 'rgba(245, 158, 11, 0)');
  ctx.fillStyle = downGrad;
  ctx.fillRect(0, 128, 128, 128);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}


/**
 * Tạo gradient mờ dần cho luồng sáng máy chiếu volumetric
 */
export function createProjectorBeamTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 64;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');

  const grad = ctx.createLinearGradient(0, 0, 0, 256);
  grad.addColorStop(0, 'rgba(255, 244, 214, 0.85)');
  grad.addColorStop(0.35, 'rgba(224, 242, 254, 0.35)');
  grad.addColorStop(0.82, 'rgba(191, 219, 254, 0.12)');
  grad.addColorStop(1, 'rgba(191, 219, 254, 0)');

  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 64, 256);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}


/**
 * Tạo nhãn mã ghế nhỏ gọn (A1, E5, H5-H6...) tối ưu hiển thị bằng Sprite
 */
export function createSeatLabelTexture(
  label,
  seatType = 'standard',
  highlighted = false,
  status = 'available'
) {
  const isSweetbox = seatType === 'sweetbox';
  const canvas = document.createElement('canvas');
  canvas.width = isSweetbox ? 144 : 96;
  canvas.height = 46;
  const ctx = canvas.getContext('2d');

  const borderColors = {
    standard: '#CBD5E1',
    vip: '#F5B73B',
    sweetbox: '#F472B6',
  };

  let bg = highlighted ? '#FACC15' : 'rgba(9, 9, 15, 0.88)';
  let border = highlighted ? '#FEF08A' : borderColors[seatType] || '#CBD5E1';
  let textColor = highlighted ? '#09090E' : '#FFFFFF';

  if (status === 'sold') {
    bg = 'rgba(24, 24, 30, 0.82)';
    border = '#475569';
    textColor = '#64748B';
  } else if (status === 'holding') {
    bg = 'rgba(124, 45, 18, 0.88)';
    border = '#F59E0B';
    textColor = '#FDE68A';
  }

  ctx.fillStyle = bg;
  ctx.beginPath();
  ctx.roundRect(3, 3, canvas.width - 6, canvas.height - 6, 12);
  ctx.fill();

  ctx.strokeStyle = border;
  ctx.lineWidth = highlighted ? 3.5 : 2.5;
  ctx.stroke();

  ctx.fillStyle = textColor;
  ctx.font = isSweetbox ? '800 24px sans-serif' : '800 26px sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText(label, canvas.width / 2, canvas.height / 2 + 1);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}


/**
 * Tạo hộp đèn EXIT xanh lá chuẩn rạp chiếu phim
 */
export function createExitSignTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 256;
  canvas.height = 112;
  const ctx = canvas.getContext('2d');

  ctx.fillStyle = '#042F1E';
  ctx.fillRect(0, 0, 256, 112);

  ctx.strokeStyle = '#34D399';
  ctx.lineWidth = 6;
  ctx.strokeRect(6, 6, 244, 100);

  ctx.fillStyle = '#6EE7B7';
  ctx.font = '900 54px sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillText('EXIT', 128, 58);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}


/**
 * Tạo quầng sáng mềm cho đèn tường (wall sconce)
 */
export function createSconceGlowTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 128;
  canvas.height = 256;
  const ctx = canvas.getContext('2d');

  const grad = ctx.createRadialGradient(64, 128, 4, 64, 128, 120);
  grad.addColorStop(0, 'rgba(255, 196, 107, 0.72)');
  grad.addColorStop(0.35, 'rgba(245, 158, 11, 0.28)');
  grad.addColorStop(1, 'rgba(245, 158, 11, 0)');

  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 128, 256);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}


/**
 * Khởi tạo trọn bộ geometry + material PBR dùng chung cho tất cả ghế ngồi
 */
export function createSeatAssetBundle() {
  const fabricBump = createFabricBumpTexture();

  const geometries = {
    // Ghế đơn (Thường & VIP)
    singleCushion: createRoundedRectExtrude(0.60, 0.13, 0.48, 0.055, 0.022),
    singleBackrest: createRoundedRectExtrude(0.58, 0.66, 0.11, 0.06, 0.02),
    singleHeadrest: createRoundedRectExtrude(0.42, 0.17, 0.085, 0.045, 0.018),
    vipTrim: createRoundedRectExtrude(0.40, 0.026, 0.092, 0.01, 0.004),
    armrest: createRoundedRectExtrude(0.085, 0.065, 0.46, 0.028, 0.012),
    armSupport: new THREE.BoxGeometry(0.05, 0.22, 0.32),
    cupRim: new THREE.CylinderGeometry(0.052, 0.048, 0.042, 14),
    cupHole: new THREE.CylinderGeometry(0.039, 0.035, 0.046, 12),
    legStanchion: new THREE.BoxGeometry(0.055, 0.30, 0.24),
    legBase: new THREE.BoxGeometry(0.11, 0.024, 0.32),

    // Ghế đôi Sweetbox (không tay vịn giữa)
    sweetboxCushion: createRoundedRectExtrude(1.54, 0.14, 0.50, 0.06, 0.024),
    sweetboxBackrest: createRoundedRectExtrude(1.52, 0.70, 0.12, 0.07, 0.022),
    sweetboxHeadrest: createRoundedRectExtrude(0.48, 0.17, 0.088, 0.045, 0.018),
    sweetboxWing: createRoundedRectExtrude(0.085, 0.60, 0.52, 0.035, 0.014),

    // Hitbox tương tác
    singleHitbox: new THREE.BoxGeometry(0.76, 1.05, 0.68),
    sweetboxHitbox: new THREE.BoxGeometry(1.68, 1.08, 0.70),
  };

  const materials = {
    standardFabric: new THREE.MeshStandardMaterial({
      color: '#7A1822',
      roughness: 0.92,
      metalness: 0.02,
      bumpMap: fabricBump,
      bumpScale: 0.014,
    }),
    vipVelvet: new THREE.MeshPhysicalMaterial({
      color: '#D61424',
      roughness: 0.56,
      metalness: 0.05,
      sheen: 0.72,
      sheenRoughness: 0.48,
      sheenColor: new THREE.Color('#FF7A85'),
      bumpMap: fabricBump,
      bumpScale: 0.011,
    }),
    vipGoldTrim: new THREE.MeshStandardMaterial({
      color: '#F5B73B',
      metalness: 0.75,
      roughness: 0.28,
      emissive: '#F5B73B',
      emissiveIntensity: 0.18,
    }),
    sweetboxVelvet: new THREE.MeshPhysicalMaterial({
      color: '#A21754',
      roughness: 0.55,
      metalness: 0.05,
      sheen: 0.75,
      sheenRoughness: 0.45,
      sheenColor: new THREE.Color('#F472B6'),
      bumpMap: fabricBump,
      bumpScale: 0.011,
    }),
    sweetboxWing: new THREE.MeshStandardMaterial({
      color: '#5E0D32',
      roughness: 0.76,
      metalness: 0.04,
      bumpMap: fabricBump,
      bumpScale: 0.01,
    }),
    armrest: new THREE.MeshStandardMaterial({
      color: '#1C1C24',
      roughness: 0.46,
      metalness: 0.14,
    }),
    cupRim: new THREE.MeshStandardMaterial({
      color: '#2E2E3A',
      roughness: 0.35,
      metalness: 0.38,
    }),
    cupInner: new THREE.MeshStandardMaterial({
      color: '#050508',
      roughness: 0.95,
    }),
    legMetal: new THREE.MeshStandardMaterial({
      color: '#14141A',
      metalness: 0.58,
      roughness: 0.4,
    }),
    hitbox: new THREE.MeshBasicMaterial({
      transparent: true,
      opacity: 0,
      depthWrite: false,
    }),
  };

  const dispose = () => {
    fabricBump.dispose();
    Object.values(geometries).forEach((g) => g.dispose());
    Object.values(materials).forEach((m) => m.dispose());
  };

  return { geometries, materials, dispose };
}

/**
 * Tạo texture chữ SWEETBOX trắng ngà sắc nét gắn trên đỉnh vòm tựa lưng
 */
export function createSweetboxLogoTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 512;
  canvas.height = 128;
  const ctx = canvas.getContext('2d');

  ctx.clearRect(0, 0, 512, 128);

  const word = 'SWEETBOX';
  ctx.fillStyle = '#F4EFE6';
  ctx.font = '700 44px "Be Vietnam Pro", system-ui, sans-serif';
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';

  // Vẽ giãn chữ thanh lịch kiểu CGV
  const spacing = 42;
  const startX = 256 - ((word.length - 1) * spacing) / 2;
  for (let i = 0; i < word.length; i++) {
    ctx.fillText(word[i], startX + i * spacing, 64);
  }

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/**
 * Tạo texture tấm vải màn trắng ngà / xám sáng lì cho chế độ Đèn sáng (Chờ chiếu)
 * Có 5 vệt sáng vòng cung mềm từ dàn đèn âm trần rọi dọc mép trên màn hình
 */
export function createPreShowScreenTexture() {
  const canvas = document.createElement('canvas');
  canvas.width = 1024;
  canvas.height = 430;
  const ctx = canvas.getContext('2d');

  // Nền vải màn trắng ngà / xám sáng lì
  const baseGrad = ctx.createLinearGradient(0, 0, 0, 430);
  baseGrad.addColorStop(0, '#DCD8D0');
  baseGrad.addColorStop(0.55, '#D2CEC7');
  baseGrad.addColorStop(1, '#C5C1BA');
  ctx.fillStyle = baseGrad;
  ctx.fillRect(0, 0, 1024, 430);

  // 5 vệt sáng vòng cung mềm từ đèn âm trần rọi dọc mép trên màn hình
  const spotXs = [155, 333, 512, 691, 869];
  spotXs.forEach((sx) => {
    const arcGrad = ctx.createRadialGradient(sx, 12, 8, sx, 68, 175);
    arcGrad.addColorStop(0, 'rgba(255, 247, 232, 0.58)');
    arcGrad.addColorStop(0.45, 'rgba(255, 243, 222, 0.24)');
    arcGrad.addColorStop(1, 'rgba(255, 243, 222, 0)');
    ctx.fillStyle = arcGrad;
    ctx.beginPath();
    ctx.ellipse(sx, 48, 128, 145, 0, 0, Math.PI * 2);
    ctx.fill();
  });

  // Lưới micro-perforated rất mịn chuẩn màn chiếu rạp thật
  ctx.fillStyle = 'rgba(0, 0, 0, 0.025)';
  for (let y = 0; y < 430; y += 6) {
    ctx.fillRect(0, y, 1024, 1);
  }

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/**
 * Tạo texture đèn hắt 2 chiều hình nón IES mở rộng mềm tự nhiên
 */
export function createDoubleConeScallopTexture() {
  const w = 256;
  const h = 512;
  const canvas = document.createElement('canvas');
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');

  const img = ctx.createImageData(w, h);
  const data = img.data;
  const cx = 128;
  const cy = 256;

  // Phân bổ ánh sáng IES 2 chiều: loe rộng dần theo chiều cao, tan về 0 ở mọi mép
  for (let y = 0; y < h; y++) {
    const dy = Math.abs(y - cy);
    if (dy < 8 || dy > 246) continue;

    // Độ rộng chùm nón mở rộng tự nhiên
    const beamHalfW = 16 + dy * 0.44;
    const vFade = Math.exp(-dy / 108) * Math.min(1, (dy - 8) / 14) * Math.max(0, 1 - Math.max(0, dy - 185) / 61);

    for (let x = 0; x < w; x++) {
      const dx = Math.abs(x - cx);
      const normX = dx / beamHalfW;
      if (normX > 2.1) continue;

      const hFade = Math.exp(-2.2 * normX * normX);
      const edgeFade = Math.max(0, 1 - Math.max(0, dx - 92) / 34);
      const alpha = Math.min(1, vFade * hFade * edgeFade * 0.85);
      if (alpha <= 0.002) continue;

      const idx = (y * w + x) * 4;
      data[idx] = 255;
      data[idx + 1] = 236;
      data[idx + 2] = 202;
      data[idx + 3] = Math.round(alpha * 255);
    }
  }

  ctx.putImageData(img, 0, 0);

  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  return texture;
}

/**
 * Tạo bộ PBR 1024x1024 (map, bumpMap, roughnessMap) cho tấm vách vải nỉ tiêu âm
 * Roughness ~0.88-0.97, lộ rõ sợi vải dệt khi đèn hắt tường rọi xiên qua
 */
export function createAcousticWallPBR() {
  const size = 1024;
  const cCanvas = document.createElement('canvas');
  const bCanvas = document.createElement('canvas');
  const rCanvas = document.createElement('canvas');
  cCanvas.width = bCanvas.width = rCanvas.width = size;
  cCanvas.height = bCanvas.height = rCanvas.height = size;

  const cCtx = cCanvas.getContext('2d');
  const bCtx = bCanvas.getContext('2d');
  const rCtx = rCanvas.getContext('2d');

  cCtx.fillStyle = '#E4E2E6';
  cCtx.fillRect(0, 0, size, size);
  bCtx.fillStyle = '#808080';
  bCtx.fillRect(0, 0, size, size);
  rCtx.fillStyle = '#ECECEC';
  rCtx.fillRect(0, 0, size, size);

  // Sợi vải dệt dọc/ngang vi mô (lặp tile mượt theo chu kỳ 16px)
  for (let y = 0; y < size; y += 4) {
    const rowTone = (y % 16 === 0) ? 216 : (y % 8 === 0) ? 232 : 224;
    cCtx.fillStyle = `rgb(${rowTone},${rowTone},${rowTone + 2})`;
    cCtx.fillRect(0, y, size, 2);

    const rVal = 228 + ((y * 7) % 18);
    rCtx.fillStyle = `rgb(${rVal},${rVal},${rVal})`;
    rCtx.fillRect(0, y, size, 2);
  }

  for (let x = 0; x < size; x += 4) {
    const colAlpha = (x % 16 === 0) ? 0.14 : 0.06;
    cCtx.fillStyle = `rgba(20, 20, 26, ${colAlpha})`;
    cCtx.fillRect(x, 0, 2, size);

    const bVal = (x % 8 === 0) ? 162 : 102;
    bCtx.fillStyle = `rgb(${bVal},${bVal},${bVal})`;
    bCtx.fillRect(x, 0, 2, size);
  }

  // Hạt dệt nổi đan chéo giúp bắt sáng rọi xiên tự nhiên
  for (let y = 0; y < size; y += 8) {
    for (let x = 0; x < size; x += 8) {
      const h = ((x * 37 + y * 91) % 19) / 19;
      const b = Math.floor(110 + h * 58);
      bCtx.fillStyle = `rgb(${b},${b},${b})`;
      bCtx.fillRect(x, y, 4, 4);
    }
  }

  const map = new THREE.CanvasTexture(cCanvas);
  map.colorSpace = THREE.SRGBColorSpace;
  const bumpMap = new THREE.CanvasTexture(bCanvas);
  const roughnessMap = new THREE.CanvasTexture(rCanvas);

  [map, bumpMap, roughnessMap].forEach((t) => {
    t.wrapS = THREE.RepeatWrapping;
    t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(3, 3);
  });

  return { map, bumpMap, roughnessMap };
}

/**
 * Tạo bộ PBR 1024x1024 (map, bumpMap, roughnessMap) cho thảm rạp dệt nổi tối màu
 * Roughness ~0.92-0.98, họa tiết dệt chìm tinh tế, lặp tile mượt không lộ vết nối
 */
export function createCarpetPBR() {
  const size = 1024;
  const cCanvas = document.createElement('canvas');
  const bCanvas = document.createElement('canvas');
  const rCanvas = document.createElement('canvas');
  cCanvas.width = bCanvas.width = rCanvas.width = size;
  cCanvas.height = bCanvas.height = rCanvas.height = size;

  const cCtx = cCanvas.getContext('2d');
  const bCtx = bCanvas.getContext('2d');
  const rCtx = rCanvas.getContext('2d');

  cCtx.fillStyle = '#141218';
  cCtx.fillRect(0, 0, size, size);
  bCtx.fillStyle = '#787878';
  bCtx.fillRect(0, 0, size, size);
  rCtx.fillStyle = '#F2F2F2';
  rCtx.fillRect(0, 0, size, size);

  // Họa tiết dệt chìm tinh tế lặp đều theo chu kỳ 64px (không lộ vết nối)
  for (let y = 0; y < size; y += 4) {
    for (let x = 0; x < size; x += 4) {
      const h = ((x * 53 + y * 97) % 31) / 31;
      const diag = ((x + y) % 64 < 8) ? 3 : 0;
      const base = Math.floor(15 + h * 11 + diag);
      cCtx.fillStyle = `rgb(${base + 2},${base},${base + 4})`;
      cCtx.fillRect(x, y, 4, 4);

      const bv = Math.floor(92 + h * 76);
      bCtx.fillStyle = `rgb(${bv},${bv},${bv})`;
      bCtx.fillRect(x, y, 3, 3);

      const rv = Math.floor(236 + h * 16);
      rCtx.fillStyle = `rgb(${rv},${rv},${rv})`;
      rCtx.fillRect(x, y, 4, 4);
    }
  }

  const map = new THREE.CanvasTexture(cCanvas);
  map.colorSpace = THREE.SRGBColorSpace;
  const bumpMap = new THREE.CanvasTexture(bCanvas);
  const roughnessMap = new THREE.CanvasTexture(rCanvas);

  [map, bumpMap, roughnessMap].forEach((t) => {
    t.wrapS = THREE.RepeatWrapping;
    t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(8, 8);
  });

  return { map, bumpMap, roughnessMap };
}

/**
 * Tạo map & bumpMap gỗ tối/composite nhám mờ cho ốp chân tường chống va đập
 */
export function createWainscotingMaps() {
  const size = 512;
  const cCanvas = document.createElement('canvas');
  const bCanvas = document.createElement('canvas');
  cCanvas.width = bCanvas.width = size;
  cCanvas.height = bCanvas.height = size;

  const cCtx = cCanvas.getContext('2d');
  const bCtx = bCanvas.getContext('2d');

  cCtx.fillStyle = '#17151A';
  cCtx.fillRect(0, 0, size, size);
  bCtx.fillStyle = '#808080';
  bCtx.fillRect(0, 0, size, size);

  // Vân gỗ / composite dọc mảnh
  for (let x = 0; x < size; x += 2) {
    const h = ((x * 29) % 17) / 17;
    const v = Math.floor(19 + h * 9);
    cCtx.fillStyle = `rgb(${v + 2},${v},${v + 3})`;
    cCtx.fillRect(x, 0, 2, size);

    const bv = Math.floor(116 + h * 26);
    bCtx.fillStyle = `rgb(${bv},${bv},${bv})`;
    bCtx.fillRect(x, 0, 2, size);
  }

  const map = new THREE.CanvasTexture(cCanvas);
  map.colorSpace = THREE.SRGBColorSpace;
  const bumpMap = new THREE.CanvasTexture(bCanvas);

  [map, bumpMap].forEach((t) => {
    t.wrapS = THREE.RepeatWrapping;
    t.wrapT = THREE.RepeatWrapping;
    t.repeat.set(6, 2);
  });

  return { map, bumpMap };
}
