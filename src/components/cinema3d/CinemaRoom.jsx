import React, { memo, Suspense, useEffect, useLayoutEffect, useMemo, useRef } from 'react';
import * as THREE from 'three';
import { useFrame, useThree } from '@react-three/fiber';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';
import { MODEL_3D_CONFIG } from '../../data/cinemaData';
import { getStandardAuditoriumLayout } from '../../config/cinemaFormats';
import { CustomHallModel } from './CustomModelLoader';
import {
  createDoubleConeScallopTexture,
  createExitSignTexture,
  createProjectorBeamTexture,
} from './cinemaAssets';

const PROXY_IMAGE_HOSTS = new Set(['static-cgv.vncdn.vn', 'www.cgv.vn']);
const BANNER_CANVAS_W = 1280;

function buildScreenLoadCandidates(rawCandidates = []) {
  const urls = [];
  const seen = new Set();
  const pushUrl = (u) => {
    if (u && !seen.has(u)) {
      seen.add(u);
      urls.push(u);
    }
  };

  for (const rawUrl of rawCandidates) {
    if (!rawUrl || typeof rawUrl !== 'string') continue;
    const trimmed = rawUrl.trim();
    if (!trimmed) continue;
    if (trimmed.startsWith('/')) {
      pushUrl(trimmed);
      continue;
    }
    try {
      const parsed = new URL(trimmed);
      if (PROXY_IMAGE_HOSTS.has(parsed.hostname)) {
        pushUrl(`/__img_proxy?url=${encodeURIComponent(parsed.toString())}`);
      }
      pushUrl(parsed.toString());
    } catch {
      pushUrl(trimmed);
    }
  }
  return urls;
}

function makeBoxPart(w, h, d, x, y, z) {
  const geo = new THREE.BoxGeometry(w, h, d);
  geo.translate(x, y, z);
  return geo;
}

function mergeStaticGeometries(parts) {
  if (!parts || parts.length === 0) return null;
  const normalized = parts.map((p) => {
    const g = p.index ? p.toNonIndexed() : p.clone();
    if (!g.attributes.normal) g.computeVertexNormals();
    for (const attr of Object.keys(g.attributes)) {
      if (attr !== 'position' && attr !== 'normal') {
        g.deleteAttribute(attr);
      }
    }
    return g;
  });
  const merged = mergeGeometries(normalized, false);
  normalized.forEach((g) => g.dispose());
  parts.forEach((g) => g.dispose());
  return merged;
}

function createCurvedScreenGeometry(width = 13.4, height = 5.45, curveDepth = 0.36, segs = 24) {
  const geo = new THREE.PlaneGeometry(width, height, segs, 1);
  const pos = geo.attributes.position;
  const halfW = width / 2;

  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i);
    const normX = x / halfW;
    pos.setZ(i, curveDepth * (normX * normX));
  }
  geo.computeVertexNormals();
  return geo;
}

function createSlopedWainscotingAssets(room, walls, rows) {
  const lastRowY = rows.length > 0 ? rows[rows.length - 1].y : 2.7;
  const slopeEndY = Math.max(0.2, lastRowY + 0.05);
  const wHeight = walls.wainscotHeight ?? 1.03;
  const z0 = walls.wainscotStartZ ?? -8.0;
  const z1 = walls.wainscotSlopeStartZ ?? -4.6;
  const z2 = walls.wainscotSlopeEndZ ?? 5.6;
  const z3 = room.backZ - 0.15;

  const makeStripGeo = (yPts, depth = 0.06) => {
    const shape = new THREE.Shape();
    shape.moveTo(z0, yPts[0][0]);
    shape.lineTo(z1, yPts[1][0]);
    shape.lineTo(z2, yPts[2][0]);
    shape.lineTo(z3, yPts[3][0]);
    shape.lineTo(z3, yPts[3][1]);
    shape.lineTo(z2, yPts[2][1]);
    shape.lineTo(z1, yPts[1][1]);
    shape.lineTo(z0, yPts[0][1]);
    shape.closePath();

    const geo = new THREE.ExtrudeGeometry(shape, {
      depth,
      bevelEnabled: false,
    });
    geo.translate(0, 0, -depth / 2);
    geo.rotateY(-Math.PI / 2);
    geo.computeVertexNormals();
    return geo;
  };

  const wainscotGeo = makeStripGeo(
    [
      [-0.05, wHeight - 0.05],
      [-0.05, wHeight - 0.05],
      [slopeEndY, slopeEndY + wHeight],
      [slopeEndY, slopeEndY + wHeight],
    ],
    0.06
  );

  const baseboardGeo = makeStripGeo(
    [
      [-0.05, 0.09],
      [-0.05, 0.09],
      [slopeEndY, slopeEndY + 0.14],
      [slopeEndY, slopeEndY + 0.14],
    ],
    0.072
  );

  return { wainscotGeo, baseboardGeo };
}

function wrapTitleLines(ctx, text, maxWidth, maxLines = 2) {
  const words = String(text || 'CGV CINEMA')
    .trim()
    .split(/\s+/)
    .filter(Boolean);
  if (words.length === 0) return ['CGV CINEMA'];

  const lines = [];
  let current = '';

  for (const word of words) {
    const test = current ? `${current} ${word}` : word;
    if (ctx.measureText(test).width <= maxWidth) {
      current = test;
    } else {
      if (current) lines.push(current);
      current = word;
      if (lines.length === maxLines - 1) break;
    }
  }

  const usedWordsCount = lines.join(' ').split(/\s+/).filter(Boolean).length;
  const remaining = words.slice(usedWordsCount).join(' ');
  if (remaining) {
    let last = remaining;
    while (ctx.measureText(`${last}…`).width > maxWidth && last.length > 1) {
      last = last.slice(0, -1);
    }
    lines.push(last === remaining ? last : `${last}…`);
  } else if (current && lines.length < maxLines) {
    lines.push(current);
  }

  return lines.slice(0, maxLines);
}

function drawCleanSplitBanner(
  ctx,
  w,
  h,
  {
    movieTitle = 'CGV CINEMA',
    cinemaName = '',
    roomName = '',
    showtimeText = '',
    showDate = '',
    formatLabel = '2D',
    posterImg = null,
  }
) {
  // 1. Nền tối mịn điện ảnh (#0a0c14 -> #141826)
  const bg = ctx.createLinearGradient(0, 0, w, h);
  bg.addColorStop(0, '#0a0c14');
  bg.addColorStop(0.55, '#101320');
  bg.addColorStop(1, '#141826');
  ctx.fillStyle = bg;
  ctx.fillRect(0, 0, w, h);

  // Vầng sáng radial dịu phía sau cột poster bên phải
  const posterColCenterX = w * 0.8;
  const posterColCenterY = h * 0.5;
  const glow = ctx.createRadialGradient(
    posterColCenterX,
    posterColCenterY,
    24,
    posterColCenterX,
    posterColCenterY,
    h * 0.72
  );
  glow.addColorStop(0, 'rgba(245, 183, 59, 0.16)');
  glow.addColorStop(0.45, 'rgba(200, 16, 46, 0.11)');
  glow.addColorStop(1, 'rgba(10, 12, 20, 0)');
  ctx.fillStyle = glow;
  ctx.fillRect(0, 0, w, h);

  // 2. Cột phải (~40% bề ngang): khung poster tỉ lệ 2:3 chuẩn
  const posterH = Math.round(h * 0.8);
  const posterW = Math.round(posterH * (2 / 3));
  const posterX = Math.round(w * 0.8 - posterW / 2);
  const posterY = Math.round((h - posterH) / 2);
  const radius = 16;

  ctx.save();
  ctx.shadowColor = 'rgba(0, 0, 0, 0.75)';
  ctx.shadowBlur = 32;
  ctx.shadowOffsetY = 10;
  ctx.fillStyle = '#0d101a';
  ctx.beginPath();
  ctx.roundRect(posterX, posterY, posterW, posterH, radius);
  ctx.fill();
  ctx.restore();

  ctx.save();
  ctx.beginPath();
  ctx.roundRect(posterX, posterY, posterW, posterH, radius);
  ctx.clip();

  if (posterImg && posterImg.complete && posterImg.naturalWidth > 0 && posterImg.naturalHeight > 0) {
    const imgW = posterImg.naturalWidth;
    const imgH = posterImg.naturalHeight;
    const coverScale = Math.max(posterW / imgW, posterH / imgH);
    const dw = imgW * coverScale;
    const dh = imgH * coverScale;
    ctx.drawImage(posterImg, posterX + (posterW - dw) / 2, posterY + (posterH - dh) / 2, dw, dh);
  } else {
    const fbGrad = ctx.createLinearGradient(posterX, posterY, posterX + posterW, posterY + posterH);
    fbGrad.addColorStop(0, '#1e1624');
    fbGrad.addColorStop(0.55, '#131826');
    fbGrad.addColorStop(1, '#261118');
    ctx.fillStyle = fbGrad;
    ctx.fillRect(posterX, posterY, posterW, posterH);

    const initials = String(movieTitle || 'CGV')
      .trim()
      .split(/\s+/)
      .slice(0, 2)
      .map((s) => s[0]?.toUpperCase() || '')
      .join('');
    ctx.fillStyle = 'rgba(245, 183, 59, 0.85)';
    ctx.font = '800 54px sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    ctx.fillText(initials || 'CGV', posterX + posterW / 2, posterY + posterH / 2 - 14);

    ctx.fillStyle = 'rgba(226, 232, 240, 0.6)';
    ctx.font = '600 14px sans-serif';
    ctx.fillText('CGV CINEMA', posterX + posterW / 2, posterY + posterH / 2 + 34);
  }
  ctx.restore();

  ctx.save();
  ctx.strokeStyle = 'rgba(255, 255, 255, 0.22)';
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  ctx.roundRect(posterX, posterY, posterW, posterH, radius);
  ctx.stroke();
  ctx.restore();

  // 3. Cột trái (~60% bề ngang): căn lề trái thoáng, căn giữa theo chiều dọc
  const leftX = 76;
  const maxTextW = Math.max(360, posterX - leftX - 48);

  const eyebrowParts = [cinemaName, roomName]
    .map((s) => String(s || '').trim())
    .filter(Boolean);
  const eyebrowText = (eyebrowParts.join('  •  ') || 'CGV CINEMA').toUpperCase();

  const titleRaw = String(movieTitle || 'CGV CINEMA').trim().toUpperCase();
  let titleFontSize = 54;
  let titleLines = [];
  for (const size of [54, 46, 38]) {
    titleFontSize = size;
    ctx.font = `800 ${size}px sans-serif`;
    titleLines = wrapTitleLines(ctx, titleRaw, maxTextW, 2);
    const widest = Math.max(...titleLines.map((l) => ctx.measureText(l).width));
    if (widest <= maxTextW) break;
  }

  const metaParts = [showtimeText, showDate, formatLabel]
    .map((s) => String(s || '').trim())
    .filter(Boolean);
  const metaText = metaParts.join('  •  ');

  const lineHeight = Math.round(titleFontSize * 1.18);
  const eyebrowH = 24;
  const gap1 = 18;
  const titleBlockH = titleLines.length * lineHeight;
  const gap2 = 22;
  const accentH = 4;
  const gap3 = metaText ? 22 : 0;
  const metaH = metaText ? 26 : 0;
  const totalBlockH = eyebrowH + gap1 + titleBlockH + gap2 + accentH + gap3 + metaH;

  let curY = Math.round((h - totalBlockH) / 2);

  // Eyebrow: TÊN RẠP • TÊN PHÒNG
  ctx.fillStyle = '#e5c175';
  ctx.font = '700 18px sans-serif';
  ctx.textAlign = 'left';
  ctx.textBaseline = 'top';
  ctx.fillText(eyebrowText, leftX, curY, maxTextW);
  curY += eyebrowH + gap1;

  // Tiêu đề chính (tối đa 2 dòng)
  ctx.fillStyle = '#f8fafc';
  ctx.font = `800 ${titleFontSize}px sans-serif`;
  for (let i = 0; i < titleLines.length; i++) {
    ctx.fillText(titleLines[i], leftX, curY + i * lineHeight, maxTextW);
  }
  curY += titleBlockH + gap2;

  // Thanh gạch accent mảnh
  const accentGrad = ctx.createLinearGradient(leftX, curY, leftX + 68, curY);
  accentGrad.addColorStop(0, '#f59e0b');
  accentGrad.addColorStop(1, '#dc2626');
  ctx.fillStyle = accentGrad;
  ctx.beginPath();
  ctx.roundRect(leftX, curY, 68, accentH, 2);
  ctx.fill();
  curY += accentH + gap3;

  // Metadata 1 dòng: Giờ chiếu • Ngày chiếu • Định dạng
  if (metaText) {
    ctx.fillStyle = '#cbd5e1';
    ctx.font = '600 20px sans-serif';
    ctx.fillText(metaText, leftX, curY, maxTextW);
  }
}

const MovieScreen = memo(function MovieScreen({
  screenConfig,
  roomConfig,
  lightingMode,
  activeMovieTex,
}) {
  const { invalidate } = useThree();
  const isMovieMode = lightingMode === 'movie';
  const { width, height, curveDepth, centerY, z, frameThickness } = screenConfig;

  const assets = useMemo(() => {
    const frameW = width + frameThickness * 2;
    const frameH = height + frameThickness * 2;
    const halfW = width / 2 + frameThickness / 2;
    const halfH = height / 2 + frameThickness / 2;

    const stageRelY = roomConfig.stageY - centerY;
    const stageRelZ = roomConfig.stageZ - z;

    const frameParts = [
      makeBoxPart(frameW, frameThickness, curveDepth + 0.08, 0, halfH, curveDepth * 0.52),
      makeBoxPart(frameW, frameThickness, curveDepth + 0.08, 0, -halfH, curveDepth * 0.52),
      makeBoxPart(frameThickness, frameH, 0.18, -halfW, 0, curveDepth),
      makeBoxPart(frameThickness, frameH, 0.18, halfW, 0, curveDepth),
      makeBoxPart(
        roomConfig.stageWidth,
        roomConfig.stageHeight,
        roomConfig.stageDepth,
        0,
        stageRelY,
        stageRelZ
      ),
    ];
    const frameAndStageGeo = mergeStaticGeometries(frameParts);
    const screenGeo = createCurvedScreenGeometry(width, height, curveDepth, 24);

    const frameMat = new THREE.MeshStandardMaterial({
      color: '#06060A',
      roughness: 0.95,
      metalness: 0,
    });

    return {
      frameAndStageGeo,
      screenGeo,
      frameMat,
      dispose: () => {
        frameAndStageGeo.dispose();
        screenGeo.dispose();
        frameMat.dispose();
      },
    };
  }, [
    width,
    height,
    curveDepth,
    centerY,
    z,
    frameThickness,
    roomConfig.stageWidth,
    roomConfig.stageHeight,
    roomConfig.stageDepth,
    roomConfig.stageY,
    roomConfig.stageZ,
  ]);

  useEffect(() => () => assets.dispose(), [assets]);

  const screenMatRef = useRef(null);
  const brightnessRef = useRef(isMovieMode ? 1.0 : 0.82);

  useEffect(() => {
    invalidate();
  }, [isMovieMode, activeMovieTex, invalidate]);

  useFrame((_, delta) => {
    const dt = Math.min(delta, 0.05);
    const alpha = 1 - Math.exp(-4.2 * dt);
    const targetBrightness = isMovieMode ? 1.0 : 0.82;
    const diff = Math.abs(brightnessRef.current - targetBrightness);

    if (diff > 0.003) {
      brightnessRef.current = THREE.MathUtils.lerp(brightnessRef.current, targetBrightness, alpha);
      if (screenMatRef.current) {
        const b = brightnessRef.current;
        screenMatRef.current.color.setRGB(b, b, b);
      }
      invalidate();
    } else if (brightnessRef.current !== targetBrightness) {
      brightnessRef.current = targetBrightness;
      if (screenMatRef.current) {
        screenMatRef.current.color.setRGB(targetBrightness, targetBrightness, targetBrightness);
      }
      invalidate();
    }
  });

  return (
    <group position={[0, centerY, z]}>
      <mesh
        geometry={assets.frameAndStageGeo}
        material={assets.frameMat}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
      />
      <mesh
        geometry={assets.screenGeo}
        position={[0, 0, 0.012]}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
      >
        <meshBasicMaterial
          ref={screenMatRef}
          map={activeMovieTex}
          color={isMovieMode ? '#ffffff' : '#cfd4dc'}
          toneMapped={false}
        />
      </mesh>
    </group>
  );
});

const StepsAndLeds = memo(function StepsAndLeds({
  rows,
  seating,
  room,
  walls,
  frontFloorDepth,
  frontFloorCenterZ,
  lightingMode,
}) {
  const { invalidate } = useThree();
  const isMovieMode = lightingMode === 'movie';

  const carpetStepsRef = useRef(null);
  const trimsRef = useRef(null);
  const unifiedLedsRef = useRef(null);

  const aisleXs = seating.aisleLedXs || [];
  const rowCount = rows.length;
  const carpetCount = rowCount + 1;
  const walkwayRows = useMemo(() => rows.filter((r) => r.hasWalkwayBefore), [rows]);
  const bayCentersZ = walls?.bayCentersZ || [];
  const defaultBayLen = walls?.bayLen || 1.72;

  const trimCount = rowCount + rowCount * aisleXs.length + walkwayRows.length + bayCentersZ.length * 2;
  const ledCount = rowCount + rowCount * aisleXs.length + bayCentersZ.length * 2;

  const assets = useMemo(() => {
    const unitBoxGeo = new THREE.BoxGeometry(1, 1, 1);

    const stepCarpetMat = new THREE.MeshStandardMaterial({
      color: '#1b1824',
      roughness: 0.94,
      metalness: 0,
    });
    const trimMat = new THREE.MeshStandardMaterial({
      color: '#13141a',
      roughness: 0.72,
      metalness: 0.16,
    });
    const ledMat = new THREE.MeshStandardMaterial({
      color: '#fbbf24',
      emissive: '#f59e0b',
      emissiveIntensity: 0.38,
      roughness: 0.48,
      polygonOffset: true,
      polygonOffsetFactor: -2,
    });

    return {
      unitBoxGeo,
      stepCarpetMat,
      trimMat,
      ledMat,
      dispose: () => {
        unitBoxGeo.dispose();
        stepCarpetMat.dispose();
        trimMat.dispose();
        ledMat.dispose();
      },
    };
  }, []);

  useEffect(() => () => assets.dispose(), [assets]);

  useLayoutEffect(() => {
    if (rowCount === 0) return;
    const dummy = new THREE.Object3D();
    const stepHalfD = seating.stepDepth / 2;
    const ledFloorGold = new THREE.Color('#fbbf24');
    const ledWallAmber = new THREE.Color('#f59e0b');

    if (carpetStepsRef.current) {
      dummy.position.set(0, -0.05, frontFloorCenterZ);
      dummy.rotation.set(0, 0, 0);
      dummy.scale.set(room.width + 0.5, 0.1, frontFloorDepth);
      dummy.updateMatrix();
      carpetStepsRef.current.setMatrixAt(0, dummy.matrix);

      for (let i = 0; i < rowCount; i++) {
        const row = rows[i];
        const stepHeight = row.y + 0.1;
        dummy.position.set(0, stepHeight / 2 - 0.1, row.z);
        dummy.scale.set(seating.stepWidth, stepHeight, seating.stepDepth);
        dummy.updateMatrix();
        carpetStepsRef.current.setMatrixAt(i + 1, dummy.matrix);
      }
      carpetStepsRef.current.instanceMatrix.needsUpdate = true;
      carpetStepsRef.current.computeBoundingSphere();
    }

    if (trimsRef.current) {
      let tIdx = 0;
      for (let i = 0; i < rowCount; i++) {
        const row = rows[i];
        dummy.position.set(0, row.y + 0.004, row.z - stepHalfD + 0.022);
        dummy.scale.set(seating.nosingWidth, 0.024, 0.048);
        dummy.updateMatrix();
        trimsRef.current.setMatrixAt(tIdx++, dummy.matrix);

        for (let s = 0; s < aisleXs.length; s++) {
          dummy.position.set(aisleXs[s], row.y + 0.005, row.z);
          dummy.scale.set(0.044, 0.01, seating.stepDepth - 0.24);
          dummy.updateMatrix();
          trimsRef.current.setMatrixAt(tIdx++, dummy.matrix);
        }
      }
      const barrierW = Math.max(4, seating.stepWidth - 1.4);
      for (let i = 0; i < walkwayRows.length; i++) {
        const r = walkwayRows[i];
        dummy.position.set(0, r.y + 0.26, r.z - stepHalfD + 0.08);
        dummy.scale.set(barrierW, 0.52, 0.045);
        dummy.updateMatrix();
        trimsRef.current.setMatrixAt(tIdx++, dummy.matrix);
      }
      const trimX = room.width / 2 - 0.19;
      for (let i = 0; i < bayCentersZ.length; i++) {
        const zPos = bayCentersZ[i];
        for (const side of [-1, 1]) {
          dummy.position.set(side * trimX, room.height * 0.52, zPos + defaultBayLen / 2);
          dummy.scale.set(0.05, room.height * 0.94, 0.032);
          dummy.updateMatrix();
          trimsRef.current.setMatrixAt(tIdx++, dummy.matrix);
        }
      }
      trimsRef.current.instanceMatrix.needsUpdate = true;
      trimsRef.current.computeBoundingSphere();
    }

    if (unifiedLedsRef.current) {
      let lIdx = 0;
      for (let i = 0; i < rowCount; i++) {
        const row = rows[i];
        dummy.position.set(0, row.y + 0.002, row.z - stepHalfD - 0.014);
        dummy.scale.set(seating.stepLedWidth, 0.015, 0.014);
        dummy.updateMatrix();
        unifiedLedsRef.current.setMatrixAt(lIdx, dummy.matrix);
        unifiedLedsRef.current.setColorAt(lIdx++, ledFloorGold);

        for (let s = 0; s < aisleXs.length; s++) {
          dummy.position.set(aisleXs[s], row.y + 0.014, row.z);
          dummy.scale.set(0.02, 0.007, seating.stepDepth - 0.26);
          dummy.updateMatrix();
          unifiedLedsRef.current.setMatrixAt(lIdx, dummy.matrix);
          unifiedLedsRef.current.setColorAt(lIdx++, ledFloorGold);
        }
      }

      const trimX = room.width / 2 - 0.19;
      for (let i = 0; i < bayCentersZ.length; i++) {
        const zPos = bayCentersZ[i];
        for (const side of [-1, 1]) {
          dummy.position.set(side * (trimX - 0.024), room.height * 0.5, zPos + defaultBayLen / 2);
          dummy.scale.set(0.016, room.height * 0.92, 0.02);
          dummy.updateMatrix();
          unifiedLedsRef.current.setMatrixAt(lIdx, dummy.matrix);
          unifiedLedsRef.current.setColorAt(lIdx++, ledWallAmber);
        }
      }
      unifiedLedsRef.current.instanceMatrix.needsUpdate = true;
      if (unifiedLedsRef.current.instanceColor) {
        unifiedLedsRef.current.instanceColor.needsUpdate = true;
      }
      unifiedLedsRef.current.computeBoundingSphere();
    }

    invalidate();
  }, [
    rows,
    rowCount,
    seating.stepDepth,
    seating.stepWidth,
    seating.nosingWidth,
    seating.stepLedWidth,
    aisleXs,
    walkwayRows,
    bayCentersZ,
    defaultBayLen,
    room.width,
    room.height,
    frontFloorDepth,
    frontFloorCenterZ,
    invalidate,
  ]);

  useEffect(() => {
    invalidate();
  }, [isMovieMode, invalidate]);

  useFrame((_, delta) => {
    const dt = Math.min(delta, 0.05);
    const alpha = 1 - Math.exp(-3.8 * dt);
    const targetLed = isMovieMode ? 0.68 : 0.38;
    if (Math.abs(assets.ledMat.emissiveIntensity - targetLed) > 0.003) {
      assets.ledMat.emissiveIntensity = THREE.MathUtils.lerp(
        assets.ledMat.emissiveIntensity,
        targetLed,
        alpha
      );
      invalidate();
    } else if (assets.ledMat.emissiveIntensity !== targetLed) {
      assets.ledMat.emissiveIntensity = targetLed;
      invalidate();
    }
  });

  if (rowCount === 0) return null;

  return (
    <group>
      <instancedMesh
        key={`carpet-${carpetCount}`}
        ref={carpetStepsRef}
        frustumCulled={false}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
        args={[assets.unitBoxGeo, assets.stepCarpetMat, carpetCount]}
      />
      {trimCount > 0 && (
        <instancedMesh
          key={`trims-${trimCount}`}
          ref={trimsRef}
          frustumCulled={false}
          castShadow={false}
          receiveShadow={false}
          raycast={() => null}
          args={[assets.unitBoxGeo, assets.trimMat, trimCount]}
        />
      )}
      {ledCount > 0 && (
        <instancedMesh
          key={`leds-${ledCount}`}
          ref={unifiedLedsRef}
          frustumCulled={false}
          castShadow={false}
          receiveShadow={false}
          raycast={() => null}
          args={[assets.unitBoxGeo, assets.ledMat, ledCount]}
        />
      )}
    </group>
  );
});

const AcousticWallPanels = memo(function AcousticWallPanels({ room, walls, rows }) {
  const { invalidate } = useThree();
  const panelsRef = useRef(null);

  const bayCentersZ = walls.bayCentersZ || [];
  const sidePanelCount = bayCentersZ.length * 4;
  const backPanelCount = 6;
  const totalPanelCount = sidePanelCount + backPanelCount;
  const defaultBayLen = walls.bayLen || 1.72;

  const midSplit = room.height * 0.54;
  const lowerH = midSplit + 0.08;
  const lowerMidY = lowerH / 2 - 0.04;
  const upperH = Math.max(1.2, room.height - (midSplit + 0.04) + 0.08);
  const upperMidY = midSplit + 0.04 + upperH / 2;

  const assets = useMemo(() => {
    const { wainscotGeo, baseboardGeo } = createSlopedWainscotingAssets(room, walls, rows);
    const wainscotX = room.width / 2 - 0.22;
    const wainParts = [];
    for (const side of [-1, 1]) {
      const wClone = wainscotGeo.clone();
      wClone.translate(side * wainscotX, 0, 0);
      wainParts.push(wClone);

      const bClone = baseboardGeo.clone();
      bClone.translate(side * (wainscotX - 0.01), 0, 0);
      wainParts.push(bClone);
    }
    wainscotGeo.dispose();
    baseboardGeo.dispose();
    const mergedWainscotGeo = mergeStaticGeometries(wainParts);

    const unitBoxGeo = new THREE.BoxGeometry(1, 1, 1);

    const panelMat = new THREE.MeshStandardMaterial({
      color: '#ffffff',
      roughness: 0.9,
      metalness: 0.02,
    });
    const wainscotMat = new THREE.MeshStandardMaterial({
      color: '#1b1820',
      roughness: 0.88,
      metalness: 0.04,
    });

    return {
      unitBoxGeo,
      mergedWainscotGeo,
      panelMat,
      wainscotMat,
      dispose: () => {
        unitBoxGeo.dispose();
        mergedWainscotGeo.dispose();
        panelMat.dispose();
        wainscotMat.dispose();
      },
    };
  }, [room, walls, rows]);

  useEffect(() => () => assets.dispose(), [assets]);

  useLayoutEffect(() => {
    const mesh = panelsRef.current;
    if (!mesh || totalPanelCount === 0) return;

    const sconceSet = new Set(walls.sconcePositionsZ || []);
    const sconceColor = new THREE.Color('#2b2735');
    const regularColor = new THREE.Color('#201e29');
    const backColor = new THREE.Color('#201e29');

    const wallX = room.width / 2 - 0.16;
    const dummy = new THREE.Object3D();
    let idx = 0;

    for (let i = 0; i < bayCentersZ.length; i++) {
      const zPos = bayCentersZ[i];
      const color = sconceSet.has(zPos) ? sconceColor : regularColor;
      const inset = i % 2 === 0 ? 0.03 : 0;

      for (const side of [-1, 1]) {
        dummy.position.set(side * (wallX - inset), lowerMidY, zPos);
        dummy.scale.set(0.07, lowerH, defaultBayLen - 0.04);
        dummy.updateMatrix();
        mesh.setMatrixAt(idx, dummy.matrix);
        mesh.setColorAt(idx++, color);

        dummy.position.set(side * (wallX - inset), upperMidY, zPos);
        dummy.scale.set(0.07, upperH, defaultBayLen - 0.04);
        dummy.updateMatrix();
        mesh.setMatrixAt(idx, dummy.matrix);
        mesh.setColorAt(idx++, color);
      }
    }

    const spanW = room.width - 1.2;
    const stepW = spanW / backPanelCount;
    const backW = spanW / backPanelCount - 0.14;
    const backH = room.height * 0.76;
    for (let i = 0; i < backPanelCount; i++) {
      const bx = -spanW / 2 + stepW * (i + 0.5);
      dummy.position.set(bx, room.height * 0.5, room.backZ - 0.17);
      dummy.scale.set(backW, backH, 0.06);
      dummy.updateMatrix();
      mesh.setMatrixAt(idx, dummy.matrix);
      mesh.setColorAt(idx++, backColor);
    }

    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    mesh.computeBoundingSphere();
    invalidate();
  }, [
    totalPanelCount,
    bayCentersZ,
    walls.sconcePositionsZ,
    room.width,
    room.height,
    room.backZ,
    lowerH,
    lowerMidY,
    upperH,
    upperMidY,
    defaultBayLen,
    invalidate,
  ]);

  return (
    <group>
      {totalPanelCount > 0 && (
        <instancedMesh
          ref={panelsRef}
          frustumCulled={false}
          castShadow={false}
          receiveShadow={false}
          raycast={() => null}
          args={[assets.unitBoxGeo, assets.panelMat, totalPanelCount]}
        />
      )}
      <mesh
        geometry={assets.mergedWainscotGeo}
        material={assets.wainscotMat}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
      />
    </group>
  );
});

const SurroundSpeakers = memo(function SurroundSpeakers({ room, speakers }) {
  const { invalidate } = useThree();
  const speakersRef = useRef(null);

  const sideItems = speakers?.sideItems || [];
  const count = sideItems.length * 2;

  const assets = useMemo(() => {
    const bracketGeo = new THREE.BoxGeometry(0.14, 0.16, 0.12);
    bracketGeo.translate(0, 0.05, -0.14);

    const cabinetGeo = new THREE.BoxGeometry(0.38, 0.52, 0.28);
    cabinetGeo.rotateX(0.32);

    const speakerGeo = mergeStaticGeometries([bracketGeo, cabinetGeo]);
    const speakerMat = new THREE.MeshStandardMaterial({
      color: '#12121a',
      roughness: 0.85,
      metalness: 0.16,
    });

    return {
      speakerGeo,
      speakerMat,
      dispose: () => {
        speakerGeo.dispose();
        speakerMat.dispose();
      },
    };
  }, []);

  useEffect(() => () => assets.dispose(), [assets]);

  useLayoutEffect(() => {
    const mesh = speakersRef.current;
    if (!mesh || count === 0) return;
    const speakerX = room.width / 2 - 0.44;
    const dummy = new THREE.Object3D();
    let idx = 0;

    for (let i = 0; i < sideItems.length; i++) {
      const item = sideItems[i];
      for (const side of [-1, 1]) {
        dummy.position.set(side * speakerX, item.y, item.z);
        dummy.rotation.set(0, side === -1 ? Math.PI / 2 : -Math.PI / 2, 0);
        dummy.scale.set(1, 1, 1);
        dummy.updateMatrix();
        mesh.setMatrixAt(idx++, dummy.matrix);
      }
    }

    mesh.instanceMatrix.needsUpdate = true;
    mesh.computeBoundingSphere();
    invalidate();
  }, [count, sideItems, room.width, invalidate]);

  if (count === 0) return null;

  return (
    <instancedMesh
      ref={speakersRef}
      frustumCulled={false}
      castShadow={false}
      receiveShadow={false}
      raycast={() => null}
      args={[assets.speakerGeo, assets.speakerMat, count]}
    />
  );
});

const WallSconcesAndDoors = memo(function WallSconcesAndDoors({ lightingMode, room, walls }) {
  const { invalidate } = useThree();
  const isMovieMode = lightingMode === 'movie';
  const sconceBodyRef = useRef(null);
  const sconceGlowRef = useRef(null);

  const sconceItems = useMemo(() => walls.sconceItems || [], [walls.sconceItems]);
  const sconceCount = sconceItems.length * 2;

  const assets = useMemo(() => {
    const scallopTex = createDoubleConeScallopTexture();
    const bodyGeo = new THREE.CylinderGeometry(0.042, 0.042, 0.32, 10);
    const glowGeo = new THREE.PlaneGeometry(1.9, 2.75);

    const exitX = room.width / 2 - 0.22;
    const exitZ = room.frontZ + 1.4;
    const exitY = 1.32;

    const doorParts = [];
    for (const side of [-1, 1]) {
      const rotY = side === -1 ? Math.PI / 2 : -Math.PI / 2;
      const pushDoorPart = (w, h, d, lx, ly, lz) => {
        const g = new THREE.BoxGeometry(w, h, d);
        g.translate(lx, ly, lz);
        g.rotateY(rotY);
        g.translate(side * exitX, exitY, exitZ);
        doorParts.push(g);
      };
      pushDoorPart(1.06, 2.16, 0.12, 0, -0.25, -0.02);
      pushDoorPart(0.92, 2.02, 0.04, 0, -0.25, 0.03);
      pushDoorPart(0.68, 0.04, 0.03, 0, -0.22, 0.06);
      pushDoorPart(0.44, 0.2, 0.06, 0, 1.02, 0.02);
    }
    const doorsGeo = mergeStaticGeometries(doorParts);

    const bodyMat = new THREE.MeshStandardMaterial({
      color: '#1b1b24',
      roughness: 0.45,
      metalness: 0.65,
    });
    const glowMat = new THREE.MeshBasicMaterial({
      map: scallopTex,
      color: walls.sconceColor || '#ffe7c2',
      transparent: true,
      opacity: isMovieMode ? 0.22 : 0.78,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      polygonOffset: true,
      polygonOffsetFactor: -1,
    });
    const doorsMat = new THREE.MeshStandardMaterial({
      color: '#12131b',
      roughness: 0.85,
    });

    return {
      bodyGeo,
      glowGeo,
      doorsGeo,
      bodyMat,
      glowMat,
      doorsMat,
      dispose: () => {
        scallopTex.dispose();
        bodyGeo.dispose();
        glowGeo.dispose();
        doorsGeo.dispose();
        bodyMat.dispose();
        glowMat.dispose();
        doorsMat.dispose();
      },
    };
  }, [walls.sconceColor, room.width, room.frontZ]);

  useEffect(() => () => assets.dispose(), [assets]);

  useLayoutEffect(() => {
    if (sconceCount === 0) return;
    const sconceX = room.width / 2 - 0.26;
    const dummy = new THREE.Object3D();
    let idx = 0;

    for (let i = 0; i < sconceItems.length; i++) {
      const item = sconceItems[i];
      for (const side of [-1, 1]) {
        if (sconceBodyRef.current) {
          dummy.position.set(side * sconceX, item.y, item.z);
          dummy.rotation.set(0, 0, 0);
          dummy.updateMatrix();
          sconceBodyRef.current.setMatrixAt(idx, dummy.matrix);
        }
        if (sconceGlowRef.current) {
          dummy.position.set(side * sconceX - side * 0.025, item.y, item.z);
          dummy.rotation.set(0, side === -1 ? Math.PI / 2 : -Math.PI / 2, 0);
          dummy.updateMatrix();
          sconceGlowRef.current.setMatrixAt(idx, dummy.matrix);
        }
        idx++;
      }
    }

    [sconceBodyRef.current, sconceGlowRef.current].forEach((m) => {
      if (!m) return;
      m.instanceMatrix.needsUpdate = true;
      m.computeBoundingSphere();
    });
    invalidate();
  }, [sconceCount, sconceItems, room.width, invalidate]);

  useEffect(() => {
    invalidate();
  }, [isMovieMode, invalidate]);

  useFrame((_, delta) => {
    const dt = Math.min(delta, 0.05);
    const alpha = 1 - Math.exp(-3.8 * dt);
    const targetOpacity = isMovieMode ? 0.22 : 0.78;
    if (Math.abs(assets.glowMat.opacity - targetOpacity) > 0.003) {
      assets.glowMat.opacity = THREE.MathUtils.lerp(assets.glowMat.opacity, targetOpacity, alpha);
      invalidate();
    } else if (assets.glowMat.opacity !== targetOpacity) {
      assets.glowMat.opacity = targetOpacity;
      invalidate();
    }
  });

  return (
    <group>
      {sconceCount > 0 && (
        <>
          <instancedMesh
            ref={sconceBodyRef}
            frustumCulled={false}
            castShadow={false}
            receiveShadow={false}
            raycast={() => null}
            args={[assets.bodyGeo, assets.bodyMat, sconceCount]}
          />
          <instancedMesh
            ref={sconceGlowRef}
            frustumCulled={false}
            castShadow={false}
            receiveShadow={false}
            raycast={() => null}
            args={[assets.glowGeo, assets.glowMat, sconceCount]}
          />
        </>
      )}
      <mesh
        geometry={assets.doorsGeo}
        material={assets.doorsMat}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
      />
    </group>
  );
});

const ProjectorBoothAndBeam = memo(function ProjectorBoothAndBeam({
  screen,
  room,
  isMovieMode,
  hideCeiling,
}) {
  const { invalidate } = useThree();
  const boothY = Math.max(5.35, room.height * 0.68);
  const boothZ = room.backZ - 0.18;

  const assets = useMemo(() => {
    const frameGeo = new THREE.BoxGeometry(2.5, 0.96, 0.14);
    const glassGeo = new THREE.BoxGeometry(2.1, 0.68, 0.05);

    const projOrigin = new THREE.Vector3(0, boothY, boothZ - 0.08);
    const screenTarget = new THREE.Vector3(0, screen.centerY, screen.z + 0.25);
    const beamLen = projOrigin.distanceTo(screenTarget);
    const beamGeo = new THREE.CylinderGeometry(0.2, 3.3, beamLen, 12, 1, true);
    beamGeo.translate(0, -beamLen / 2, 0);
    const dir = new THREE.Vector3().subVectors(screenTarget, projOrigin).normalize();
    const beamQuat = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, -1, 0), dir);
    beamGeo.applyQuaternion(beamQuat);
    beamGeo.translate(projOrigin.x, projOrigin.y, projOrigin.z);

    const beamTex = createProjectorBeamTexture();
    const frameMat = new THREE.MeshStandardMaterial({
      color: '#14141E',
      roughness: 0.45,
      metalness: 0.45,
    });
    const glassMat = new THREE.MeshStandardMaterial({
      color: '#1F1F28',
      emissive: '#93c5fd',
      emissiveIntensity: isMovieMode ? 0.42 : 0.12,
      roughness: 0.3,
      metalness: 0.25,
    });
    const beamMat = new THREE.MeshBasicMaterial({
      map: beamTex,
      color: '#dbeafe',
      transparent: true,
      opacity: 0.042,
      blending: THREE.AdditiveBlending,
      depthWrite: false,
      side: THREE.DoubleSide,
    });

    return {
      frameGeo,
      glassGeo,
      beamGeo,
      frameMat,
      glassMat,
      beamMat,
      dispose: () => {
        frameGeo.dispose();
        glassGeo.dispose();
        beamGeo.dispose();
        beamTex.dispose();
        frameMat.dispose();
        glassMat.dispose();
        beamMat.dispose();
      },
    };
  }, [boothY, boothZ, screen.centerY, screen.z]);

  useEffect(() => () => assets.dispose(), [assets]);
  useEffect(() => {
    assets.glassMat.emissiveIntensity = isMovieMode ? 0.42 : 0.12;
    invalidate();
  }, [isMovieMode, hideCeiling, assets.glassMat, invalidate]);

  return (
    <group>
      <group position={[0, boothY, boothZ]}>
        <mesh
          geometry={assets.frameGeo}
          material={assets.frameMat}
          castShadow={false}
          receiveShadow={false}
          raycast={() => null}
        />
        <mesh
          position={[0, 0, -0.05]}
          geometry={assets.glassGeo}
          material={assets.glassMat}
          castShadow={false}
          receiveShadow={false}
          raycast={() => null}
        />
      </group>
      <mesh
        geometry={assets.beamGeo}
        material={assets.beamMat}
        visible={isMovieMode && !hideCeiling}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
      />
    </group>
  );
});

const ExitSigns = memo(function ExitSigns({ room }) {
  const { invalidate } = useThree();
  const meshRef = useRef(null);

  const assets = useMemo(() => {
    const exitTex = createExitSignTexture();
    const geo = new THREE.PlaneGeometry(0.4, 0.17);
    const mat = new THREE.MeshStandardMaterial({
      map: exitTex,
      emissiveMap: exitTex,
      emissive: '#10B981',
      emissiveIntensity: 0.85,
    });
    return {
      geo,
      mat,
      dispose: () => {
        exitTex.dispose();
        geo.dispose();
        mat.dispose();
      },
    };
  }, []);

  useEffect(() => () => assets.dispose(), [assets]);

  useLayoutEffect(() => {
    const mesh = meshRef.current;
    if (!mesh) return;
    const dummy = new THREE.Object3D();
    const exitX = room.width / 2 - 0.26;
    const exitZ = room.frontZ + 1.4;

    [-1, 1].forEach((side, idx) => {
      dummy.position.set(side * exitX, 2.34, exitZ);
      dummy.rotation.set(0, side === -1 ? Math.PI / 2 : -Math.PI / 2, 0);
      dummy.updateMatrix();
      mesh.setMatrixAt(idx, dummy.matrix);
    });
    mesh.instanceMatrix.needsUpdate = true;
    mesh.computeBoundingSphere();
    invalidate();
  }, [room.width, room.frontZ, invalidate]);

  return (
    <instancedMesh
      ref={meshRef}
      frustumCulled={false}
      castShadow={false}
      receiveShadow={false}
      raycast={() => null}
      args={[assets.geo, assets.mat, 2]}
    />
  );
});

const CinemaCeiling = memo(function CinemaCeiling({
  room,
  ceiling,
  centerZ,
  totalDepth,
  lightingMode,
}) {
  const { invalidate } = useThree();
  const isMovieMode = lightingMode === 'movie';
  const lensesRef = useRef(null);

  const beamZs = ceiling.beamZs || [];
  const downlightZs = ceiling.downlightZs || [];
  const downlightXs = ceiling.downlightXs || [];
  const downlightCount = downlightZs.length * downlightXs.length;
  const ceilingSpeakerCoords = useMemo(
    () => [
      [-3.4, -2.2],
      [3.4, -2.2],
      [-3.4, 2.4],
      [3.4, 2.4],
    ],
    []
  );

  const ceilingAssets = useMemo(() => {
    const parts = [
      makeBoxPart(room.width + 0.6, 0.3, totalDepth + 0.8, 0, room.height + 0.1, centerZ),
    ];
    for (const bz of beamZs) {
      parts.push(makeBoxPart(room.width - 0.4, 0.22, 0.36, 0, room.height - 0.14, bz));
    }
    for (const sz of downlightZs) {
      for (const sx of downlightXs) {
        const rim = new THREE.CylinderGeometry(0.14, 0.15, 0.025, 10);
        rim.translate(sx, room.height - 0.05, sz);
        parts.push(rim);
      }
    }
    for (const [sx, sz] of ceilingSpeakerCoords) {
      const sp = new THREE.BoxGeometry(0.42, 0.24, 0.34);
      sp.rotateX(0.25);
      sp.translate(sx, room.height - 0.24, sz);
      parts.push(sp);
    }

    const mergedGeo = mergeStaticGeometries(parts);
    const mergedMat = new THREE.MeshStandardMaterial({
      color: '#0d0d14',
      roughness: 0.94,
      metalness: 0.04,
      side: THREE.FrontSide,
    });

    return {
      mergedGeo,
      mergedMat,
      dispose: () => {
        mergedGeo.dispose();
        mergedMat.dispose();
      },
    };
  }, [
    room.width,
    room.height,
    totalDepth,
    centerZ,
    beamZs,
    downlightZs,
    downlightXs,
    ceilingSpeakerCoords,
  ]);

  useEffect(() => () => ceilingAssets.dispose(), [ceilingAssets]);

  const lensAssets = useMemo(() => {
    if (downlightCount === 0) return null;
    const lensGeo = new THREE.CylinderGeometry(0.095, 0.095, 0.026, 10);
    const lensMat = new THREE.MeshStandardMaterial({
      color: '#1f1c18',
      emissive: '#ffdf9e',
      emissiveIntensity: isMovieMode ? 0.03 : 1.5,
      roughness: 0.35,
    });
    return {
      lensGeo,
      lensMat,
      dispose: () => {
        lensGeo.dispose();
        lensMat.dispose();
      },
    };
  }, [downlightCount]);

  useEffect(() => () => lensAssets?.dispose(), [lensAssets]);

  useLayoutEffect(() => {
    if (!lensAssets || !lensesRef.current || downlightCount === 0) return;
    const dummy = new THREE.Object3D();
    let idx = 0;
    for (let zi = 0; zi < downlightZs.length; zi++) {
      for (let xi = 0; xi < downlightXs.length; xi++) {
        dummy.position.set(downlightXs[xi], room.height - 0.054, downlightZs[zi]);
        dummy.rotation.set(0, 0, 0);
        dummy.updateMatrix();
        lensesRef.current.setMatrixAt(idx++, dummy.matrix);
      }
    }
    lensesRef.current.instanceMatrix.needsUpdate = true;
    lensesRef.current.computeBoundingSphere();
    invalidate();
  }, [lensAssets, downlightZs, downlightXs, downlightCount, room.height, invalidate]);

  useEffect(() => {
    if (!lensAssets) return;
    invalidate();
  }, [isMovieMode, lensAssets, invalidate]);

  useFrame((_, delta) => {
    if (!lensAssets) return;
    const dt = Math.min(delta, 0.05);
    const alpha = 1 - Math.exp(-3.8 * dt);
    const target = isMovieMode ? 0.03 : 1.5;
    if (Math.abs(lensAssets.lensMat.emissiveIntensity - target) > 0.01) {
      lensAssets.lensMat.emissiveIntensity = THREE.MathUtils.lerp(
        lensAssets.lensMat.emissiveIntensity,
        target,
        alpha
      );
      invalidate();
    } else if (lensAssets.lensMat.emissiveIntensity !== target) {
      lensAssets.lensMat.emissiveIntensity = target;
      invalidate();
    }
  });

  return (
    <group>
      <mesh
        geometry={ceilingAssets.mergedGeo}
        material={ceilingAssets.mergedMat}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
      />
      {lensAssets && downlightCount > 0 && (
        <instancedMesh
          ref={lensesRef}
          frustumCulled={false}
          castShadow={false}
          receiveShadow={false}
          raycast={() => null}
          args={[lensAssets.lensGeo, lensAssets.lensMat, downlightCount]}
        />
      )}
    </group>
  );
});

const DefaultCinemaHall = memo(function DefaultCinemaHall({
  movieTitle,
  moviePoster = '',
  screenImageCandidates = [],
  cinemaName = '',
  roomName = '',
  showtimeText = '',
  showDate = '',
  formatLabel = '2D',
  format,
  formatLayout,
  hideCeiling = false,
  lightingMode = 'lights-on',
}) {
  const layout = formatLayout || getStandardAuditoriumLayout();
  const { config, rows } = layout;
  const { room, screen, seating, walls, speakers, ceiling } = config;
  const isMovieMode = lightingMode === 'movie';
  const { gl, invalidate } = useThree();

  const bannerH = useMemo(
    () => Math.max(360, Math.round(BANNER_CANVAS_W * (screen.height / Math.max(1, screen.width)))),
    [screen.height, screen.width]
  );

  const screenCanvasData = useMemo(() => {
    const canvas = document.createElement('canvas');
    canvas.width = BANNER_CANVAS_W;
    canvas.height = bannerH;
    const ctx = canvas.getContext('2d');
    drawCleanSplitBanner(ctx, BANNER_CANVAS_W, bannerH, {
      movieTitle,
      cinemaName,
      roomName,
      showtimeText,
      showDate,
      formatLabel: formatLabel || config.displayFormat || format,
      posterImg: null,
    });
    const texture = new THREE.CanvasTexture(canvas);
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = Math.min(4, gl.capabilities?.getMaxAnisotropy?.() || 4);
    texture.minFilter = THREE.LinearFilter;
    texture.magFilter = THREE.LinearFilter;
    texture.needsUpdate = true;
    return { canvas, ctx, texture };
  }, [
    bannerH,
    movieTitle,
    cinemaName,
    roomName,
    showtimeText,
    showDate,
    formatLabel,
    config.displayFormat,
    format,
    gl,
  ]);

  useEffect(() => () => screenCanvasData.texture.dispose(), [screenCanvasData]);

  const candidateKey = useMemo(
    () =>
      buildScreenLoadCandidates(
        screenImageCandidates.length > 0 ? screenImageCandidates : [moviePoster]
      ).join('|'),
    [screenImageCandidates, moviePoster]
  );

  useEffect(() => {
    invalidate();
    const urls = candidateKey ? candidateKey.split('|').filter(Boolean) : [];
    if (urls.length === 0) return undefined;

    let cancelled = false;
    let activeImg = null;

    const tryLoadAt = (idx) => {
      if (cancelled || idx >= urls.length) return;
      const img = new Image();
      activeImg = img;
      img.crossOrigin = 'anonymous';
      img.onload = () => {
        if (cancelled) return;
        drawCleanSplitBanner(screenCanvasData.ctx, BANNER_CANVAS_W, bannerH, {
          movieTitle,
          cinemaName,
          roomName,
          showtimeText,
          showDate,
          formatLabel: formatLabel || config.displayFormat || format,
          posterImg: img,
        });
        screenCanvasData.texture.needsUpdate = true;
        invalidate();
      };
      img.onerror = () => {
        if (!cancelled) tryLoadAt(idx + 1);
      };
      img.src = urls[idx];
    };

    tryLoadAt(0);

    return () => {
      cancelled = true;
      if (activeImg) {
        activeImg.onload = null;
        activeImg.onerror = null;
      }
    };
  }, [
    candidateKey,
    screenCanvasData,
    bannerH,
    movieTitle,
    cinemaName,
    roomName,
    showtimeText,
    showDate,
    formatLabel,
    config.displayFormat,
    format,
    invalidate,
  ]);

  const totalDepth = room.backZ - room.frontZ;
  const centerZ = (room.frontZ + room.backZ) / 2;
  const firstRowZ = config.seatBounds?.firstRowZ ?? -4.0;
  const frontFloorDepth = Math.max(4.0, firstRowZ - room.frontZ);
  const frontFloorCenterZ = (room.frontZ + firstRowZ) / 2 - 0.3;

  const shellAssets = useMemo(() => {
    const parts = [
      makeBoxPart(0.2, room.height + 0.4, totalDepth + 0.8, -(room.width / 2), room.height / 2, centerZ),
      makeBoxPart(0.2, room.height + 0.4, totalDepth + 0.8, room.width / 2, room.height / 2, centerZ),
      makeBoxPart(room.width + 0.6, room.height + 0.4, 0.3, 0, room.height / 2, room.frontZ),
      makeBoxPart(room.width + 0.6, room.height + 0.4, 0.3, 0, room.height / 2, room.backZ),
    ];
    const shellGeo = mergeStaticGeometries(parts);
    const shellMat = new THREE.MeshStandardMaterial({
      color: '#100f16',
      roughness: 0.96,
      metalness: 0,
    });
    return {
      shellGeo,
      shellMat,
      dispose: () => {
        shellGeo.dispose();
        shellMat.dispose();
      },
    };
  }, [room.width, room.height, room.frontZ, room.backZ, totalDepth, centerZ]);

  useEffect(() => () => shellAssets.dispose(), [shellAssets]);

  return (
    <group>
      <StepsAndLeds
        rows={rows}
        seating={seating}
        room={room}
        walls={walls}
        frontFloorDepth={frontFloorDepth}
        frontFloorCenterZ={frontFloorCenterZ}
        lightingMode={lightingMode}
      />

      <mesh
        geometry={shellAssets.shellGeo}
        material={shellAssets.shellMat}
        castShadow={false}
        receiveShadow={false}
        raycast={() => null}
      />

      <ExitSigns room={room} />

      <AcousticWallPanels room={room} walls={walls} rows={rows} />

      <SurroundSpeakers room={room} speakers={speakers} />

      <WallSconcesAndDoors lightingMode={lightingMode} room={room} walls={walls} />

      <ProjectorBoothAndBeam
        screen={screen}
        room={room}
        isMovieMode={isMovieMode}
        hideCeiling={hideCeiling}
      />

      {!hideCeiling && (
        <CinemaCeiling
          room={room}
          ceiling={ceiling}
          centerZ={centerZ}
          totalDepth={totalDepth}
          lightingMode={lightingMode}
        />
      )}

      <MovieScreen
        screenConfig={screen}
        roomConfig={room}
        lightingMode={lightingMode}
        activeMovieTex={screenCanvasData.texture}
      />
    </group>
  );
});

const CinemaRoom = memo(function CinemaRoom(props) {
  if (MODEL_3D_CONFIG.useCustomHallModel) {
    const layout = props.formatLayout || getStandardAuditoriumLayout();
    return (
      <>
        <CustomHallModel />
        <MovieScreen
          screenConfig={layout.config.screen}
          roomConfig={layout.config.room}
          lightingMode={props.lightingMode || 'lights-on'}
          activeMovieTex={null}
        />
      </>
    );
  }

  return (
    <Suspense fallback={null}>
      <DefaultCinemaHall {...props} />
    </Suspense>
  );
});

export default CinemaRoom;
