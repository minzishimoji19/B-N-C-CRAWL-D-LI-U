import * as THREE from 'three';
import { getMockSeatLayout } from '../data/mockSeatLayouts.js';
import { computeFittedCamera } from '../components/cinema3d/cameraFit.js';

// ============================================================================
// ENGINE KIẾN TRÚC PHÒNG CHIẾU 3D CHUẨN STANDARD (2D) — TỰ CO GIÃN THEO API GHẾ
// Không hardcode số hàng/cột hay ép cứng hàng Sweetbox trong code 3D.
// ============================================================================

export const STANDARD_ROOM_SPEC = {
  id: 'standard',
  label: 'Standard',
  displayFormat: '2D',
  seatSpacingX: 0.69,
  aisleWidth: 0.95,
  rowSpacingZ: 1.28,
  rowStepY: 0.36,
  baseY: 0.18,
  frontDistanceFromScreen: 5.45,
  sideMargin: 3.4,
  minRoomWidth: 15.0,
  screenWidthRatio: 0.89,
  screenAspect: 2.42,
  screenCurveRatio: 0.027,
  screenBottomY: 0.62,
  screenFrameThickness: 0.14,
  panelColorSconce: '#ffffff',
  panelColorRegular: '#ede9f2',
  sconceColor: '#ffe7c2',
  wainscotHeight: 1.03,
  povFov: 58,
};

// Tính tọa độ X từng cột (1..cols) từ danh sách lối đi & khoảng cách ghế
function computeColumnCenters(cols, aisleCols, seatSpacingX, aisleWidth) {
  const aisleSet = new Set(aisleCols || []);
  const widths = [];
  let totalWidth = 0;

  for (let c = 1; c <= cols; c++) {
    const w = aisleSet.has(c) ? aisleWidth : seatSpacingX;
    widths.push(w);
    totalWidth += w;
  }

  const centers = {};
  let cursor = -totalWidth / 2;
  for (let c = 1; c <= cols; c++) {
    const w = widths[c - 1];
    centers[c] = Number((cursor + w / 2).toFixed(3));
    cursor += w;
  }

  const internalAisleXs = (aisleCols || [])
    .map((c) => centers[c])
    .filter((x) => x !== undefined);
  return { colCenters: centers, aisleSet, internalAisleXs };
}

function computeZoneBounds(rowSlice, stepDepth) {
  let minX = Infinity;
  let maxX = -Infinity;
  let minY = Infinity;
  let maxY = -Infinity;
  let minZ = Infinity;
  let maxZ = -Infinity;

  rowSlice.forEach((rowObj) => {
    minZ = Math.min(minZ, rowObj.z - stepDepth / 2);
    maxZ = Math.max(maxZ, rowObj.z + stepDepth / 2);
    minY = Math.min(minY, rowObj.y);
    maxY = Math.max(maxY, rowObj.y + 1.25);

    rowObj.seats.forEach((seat) => {
      const halfW = seat.type === 'sweetbox' ? 0.72 : 0.37;
      minX = Math.min(minX, seat.x - halfW);
      maxX = Math.max(maxX, seat.x + halfW);
    });
  });

  return {
    minX: Number(minX.toFixed(2)),
    maxX: Number(maxX.toFixed(2)),
    minY: Number(minY.toFixed(2)),
    maxY: Number(maxY.toFixed(2)),
    minZ: Number(minZ.toFixed(2)),
    maxZ: Number(maxZ.toFixed(2)),
  };
}

function buildQuickZonesFromRows(spec, rows) {
  if (rows.length === 0) return [];
  const total = rows.length;
  const stepDepth = spec.rowSpacingZ;
  const frontEndIdx = Math.min(total - 1, total >= 10 ? 2 : 1);
  const hasSweetboxRow = rows.some((r) => r.zoneId === 'sweetbox');
  const singleRowsCount = hasSweetboxRow ? total - 1 : total;
  const highStartIdx = Math.max(frontEndIdx + 1, singleRowsCount - (total >= 9 ? 2 : 1));

  const pickCenterSeat = (rowObj) => {
    if (!rowObj || rowObj.seats.length === 0) return '';
    const midIdx = Math.floor((rowObj.seats.length - 1) / 2);
    return rowObj.seats[midIdx].id;
  };

  const frontRows = rows.slice(0, frontEndIdx + 1);
  const zones = [
    {
      id: 'front',
      shortLabel:
        frontRows.length > 1
          ? `Hàng ${frontRows[0].row}–${frontRows[frontRows.length - 1].row}`
          : `Hàng ${frontRows[0].row}`,
      rowLabels: frontRows.map((r) => r.row),
      bounds: computeZoneBounds(frontRows, stepDepth),
      title: `Hàng gần (${rows[0].row} – ${rows[frontEndIdx].row})`,
      subtitle: 'Trải nghiệm màn hình lớn sát mắt',
      seatType: 'standard',
      sampleSeatId: pickCenterSeat(rows[0]),
      badge: 'Giá tiết kiệm',
      tip: 'Màn hình phủ kín tầm nhìn, phù hợp nếu bạn thích cảm giác đắm chìm sát màn chiếu.',
    },
  ];

  const vipRows = rows.slice(frontEndIdx + 1, highStartIdx);
  const vipMidIdx = Math.floor((frontEndIdx + 1 + highStartIdx - 1) / 2);
  if (vipRows.length > 0) {
    zones.push({
      id: 'vip',
      shortLabel:
        vipRows.length > 1
          ? `Hàng ${vipRows[0].row}–${vipRows[vipRows.length - 1].row}`
          : `Hàng ${vipRows[0].row}`,
      rowLabels: vipRows.map((r) => r.row),
      bounds: computeZoneBounds(vipRows, stepDepth),
      title: `Hàng giữa VIP (${vipRows[0].row} – ${vipRows[vipRows.length - 1].row})`,
      subtitle: 'Tầm nhìn chuẩn rạp • Âm thanh cân bằng',
      seatType: 'vip',
      sampleSeatId: pickCenterSeat(rows[vipMidIdx]),
      badge: 'Khuyên chọn',
      tip: 'Vị trí "điểm ngọt" của rạp: nhìn thẳng tâm màn hình không cần ngước cổ, âm thanh vòm chuẩn nhất.',
    });
  }

  const highEndIdx = singleRowsCount - 1;
  const highRows = rows.slice(highStartIdx, highEndIdx + 1);
  if (highRows.length > 0) {
    const highLabel =
      highRows.length === 1
        ? highRows[0].row
        : `${highRows[0].row} – ${highRows[highRows.length - 1].row}`;
    zones.push({
      id: 'high',
      shortLabel:
        highRows.length > 1
          ? `Hàng ${highRows[0].row}–${highRows[highRows.length - 1].row}`
          : `Hàng ${highRows[0].row}`,
      rowLabels: highRows.map((r) => r.row),
      bounds: computeZoneBounds(highRows, stepDepth),
      title: `Hàng cao (${highLabel})`,
      subtitle: 'Bao quát toàn bộ khung hình',
      seatType: 'vip',
      sampleSeatId: pickCenterSeat(rows[highStartIdx]),
      badge: 'Thoáng mắt',
      tip: 'Góc nhìn hơi chếch nhẹ từ trên xuống, rất thoải mái khi xem phim phụ đề dài.',
    });
  }

  if (hasSweetboxRow) {
    const sbRow = rows.find((r) => r.zoneId === 'sweetbox');
    zones.push({
      id: 'sweetbox',
      shortLabel: `Sweetbox ${sbRow.row}`,
      rowLabels: [sbRow.row],
      bounds: computeZoneBounds([sbRow], stepDepth),
      title: `Ghế đôi Sweetbox (${sbRow.row})`,
      subtitle: 'Riêng tư cho 2 người • Có vách ngăn',
      seatType: 'sweetbox',
      sampleSeatId: pickCenterSeat(sbRow),
      badge: 'Cặp đôi',
      tip: 'Hàng ghế cuối riêng tư có vách ngăn 2 bên, tầm nhìn bao trọn toàn bộ phòng chiếu.',
    });
  }

  return zones;
}

const SHORT_TYPE_TO_SEAT_TYPE = {
  S: 'standard',
  V: 'vip',
  B: 'sweetbox',
  G: 'vip',
  L: 'vip',
  F: 'vip',
  standard: 'standard',
  vip: 'vip',
  'sweet box': 'sweetbox',
  sweetbox: 'sweetbox',
  'gold class': 'vip',
  "l'amour": 'vip',
  'cine & foret': 'vip',
};

function mapRawSeatType(rawType = '') {
  const key = String(rawType || '').trim();
  if (!key) return '';
  return SHORT_TYPE_TO_SEAT_TYPE[key] || SHORT_TYPE_TO_SEAT_TYPE[key.toLowerCase()] || '';
}

let realRoomLayoutsCache = null;
let realRoomLayoutsPromise = null;

/**
 * Tải /data/real_room_layouts.json (~8MB) bằng fetch theo cơ chế singleton Promise,
 * tuyệt đối không import tĩnh vào bundle JS.
 */
export async function loadRealRoomLayouts() {
  if (realRoomLayoutsCache) return realRoomLayoutsCache;
  if (typeof fetch !== 'function') return null;

  if (!realRoomLayoutsPromise) {
    realRoomLayoutsPromise = fetch('/data/real_room_layouts.json')
      .then((res) => (res.ok ? res.json() : null))
      .then((json) => {
        if (!json || typeof json !== 'object') {
          realRoomLayoutsPromise = null;
          return null;
        }
        const map = json.cinemas && typeof json.cinemas === 'object' ? json.cinemas : json;
        realRoomLayoutsCache = map;
        return realRoomLayoutsCache;
      })
      .catch(() => {
        realRoomLayoutsPromise = null;
        return null;
      });
  }

  return realRoomLayoutsPromise;
}

export function normalizeCinemaId(id) {
  const raw = String(id ?? '').trim();
  if (!raw) return '';
  return /^\d+$/.test(raw) ? raw.padStart(3, '0') : raw;
}

export function normalizeRoomName(name = '') {
  return String(name ?? '').trim().replace(/\s+/g, ' ').toLowerCase();
}

function normalizeLooseText(str = '') {
  return String(str ?? '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/đ/g, 'd')
    .replace(/Đ/g, 'D')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function extractRoomSignature(name = '') {
  const norm = normalizeLooseText(name);
  if (!norm) return null;
  const numMatch = norm.match(/(\d+)\s*$/);
  if (!numMatch) return null;
  const num = String(Number(numMatch[1]));
  const prefix = norm.slice(0, numMatch.index).trim();
  const family =
    !prefix || /^(cinema|rap|phong|room|hall|screen)$/i.test(prefix) ? 'cinema' : prefix;
  return `${family}#${num}`;
}

export function findRealRoomEntry(layoutsMap, { cinemaId, cinemaName, roomName } = {}) {
  if (!layoutsMap || typeof layoutsMap !== 'object' || !roomName) return null;

  const normalizedId = normalizeCinemaId(cinemaId);
  let matchedCinemaId = normalizedId;
  let cinemaEntry = normalizedId ? layoutsMap[normalizedId] : null;

  if (!cinemaEntry && cinemaName) {
    const targetName = normalizeLooseText(cinemaName).replace(/^cgv\s+/, '');
    for (const [cid, entry] of Object.entries(layoutsMap)) {
      const entryName = normalizeLooseText(entry?.cinema_name || '').replace(/^cgv\s+/, '');
      if (
        entryName &&
        targetName &&
        (entryName === targetName || entryName.includes(targetName) || targetName.includes(entryName))
      ) {
        matchedCinemaId = cid;
        cinemaEntry = entry;
        break;
      }
    }
  }

  if (!cinemaEntry?.rooms || typeof cinemaEntry.rooms !== 'object') return null;

  const rawRoomKey = String(roomName).trim();
  let matchedRoomName = rawRoomKey;
  let rawRoom = cinemaEntry.rooms[rawRoomKey] || cinemaEntry.rooms[roomName];

  if (!rawRoom) {
    const targetNorm = normalizeRoomName(rawRoomKey);
    const targetCompact = normalizeLooseText(rawRoomKey).replace(/\s+/g, '');
    const targetSig = extractRoomSignature(rawRoomKey);

    for (const [rName, rVal] of Object.entries(cinemaEntry.rooms)) {
      if (normalizeRoomName(rName) === targetNorm) {
        matchedRoomName = rName;
        rawRoom = rVal;
        break;
      }
    }

    if (!rawRoom && targetCompact) {
      for (const [rName, rVal] of Object.entries(cinemaEntry.rooms)) {
        if (normalizeLooseText(rName).replace(/\s+/g, '') === targetCompact) {
          matchedRoomName = rName;
          rawRoom = rVal;
          break;
        }
      }
    }

    if (!rawRoom && targetSig) {
      for (const [rName, rVal] of Object.entries(cinemaEntry.rooms)) {
        if (extractRoomSignature(rName) === targetSig) {
          matchedRoomName = rName;
          rawRoom = rVal;
          break;
        }
      }
    }
  }

  if (!rawRoom) return null;

  return {
    cinemaId: matchedCinemaId,
    cinemaName: cinemaEntry.cinema_name || cinemaName || '',
    roomName: matchedRoomName,
    rawRoom,
  };
}

export async function resolveRealSeatLayout({ cinemaId, cinemaName, roomName } = {}) {
  if (!roomName) return null;
  const layoutsMap = await loadRealRoomLayouts();
  const found = layoutsMap ? findRealRoomEntry(layoutsMap, { cinemaId, cinemaName, roomName }) : null;

  if (!found) {
    if (import.meta.env?.DEV) {
      console.warn(
        '[cinemaFormats] Chưa có sơ đồ thật trong real_room_layouts.json, fallback sang mẫu mặc định:',
        [normalizeCinemaId(cinemaId), cinemaName || '', roomName || '']
      );
    }
    return null;
  }

  return convertRealRoomToSeatLayout(found.rawRoom, {
    cinemaId: found.cinemaId,
    cinemaName: found.cinemaName,
    roomName: found.roomName,
  });
}

/**
 * Chuyển đổi 1 phòng thật từ real_room_layouts.json sang chuẩn seatLayout của phòng 3D.
 * Hỗ trợ đầy đủ cả schema mới ({ id, row, type, pair_id, r, c }) lẫn schema cũ.
 */
export function convertRealRoomToSeatLayout(rawRoom, meta = {}) {
  if (!rawRoom || !Array.isArray(rawRoom.seats) || rawRoom.seats.length === 0) {
    return null;
  }

  const parsedSeats = rawRoom.seats.map((entry) => {
    const isArr = Array.isArray(entry);
    const seatId = String(isArr ? entry[5] || '' : entry.id ?? entry.areacode ?? '').trim();
    const rowLabel = String(
      isArr ? entry[0] : typeof entry.row === 'string' ? entry.row : entry.label || ''
    ).trim();
    const rowIdx = Number(
      isArr ? entry[1] : entry.r ?? (typeof entry.row === 'number' ? entry.row : 0)
    );
    const col0 = Number(isArr ? entry[2] : entry.c ?? entry.col ?? 0);
    const rawType = isArr ? entry[3] : entry.type ?? entry.seat_type_name;
    const coupleCode = String(
      isArr ? entry[4] : entry.pair_id ?? entry.couple_code ?? ''
    ).trim();

    return {
      label: rowLabel,
      rowIdx,
      col: col0 + 1,
      rawType: mapRawSeatType(rawType),
      coupleCode,
      areacode: seatId,
    };
  });

  const maxCol = Math.max(
    Number(rawRoom.cols || rawRoom.col_count || 0),
    ...parsedSeats.map((s) => s.col)
  );
  const occupiedCols = new Set(parsedSeats.map((s) => s.col));
  const aisleCols = [];
  for (let c = 1; c <= maxCol; c++) {
    if (!occupiedCols.has(c)) aisleCols.push(c);
  }

  // Nhóm theo rowIdx để giữ đúng thứ tự hàng từ trước ra sau
  const rowsMap = new Map();
  parsedSeats.forEach((s) => {
    if (!rowsMap.has(s.rowIdx)) rowsMap.set(s.rowIdx, []);
    rowsMap.get(s.rowIdx).push(s);
  });

  const sortedRowIndices = Array.from(rowsMap.keys()).sort((a, b) => a - b);
  const totalRows = sortedRowIndices.length;

  // Bước suy luận loại ghế theo hàng (lớp 1: cùng hàng, lớp 2: lân cận / vị trí hàng)
  const rowDominantType = new Map();
  sortedRowIndices.forEach((rIdx) => {
    const list = rowsMap.get(rIdx);
    const counts = { standard: 0, vip: 0, sweetbox: 0 };
    list.forEach((s) => {
      if (s.rawType && counts[s.rawType] !== undefined) counts[s.rawType] += 1;
    });
    let best = '';
    let bestCnt = 0;
    Object.entries(counts).forEach(([k, v]) => {
      if (v > bestCnt) {
        best = k;
        bestCnt = v;
      }
    });
    if (best) rowDominantType.set(rIdx, best);
  });

  const frontFallbackLimit = Math.max(1, Math.floor(totalRows * 0.28));
  sortedRowIndices.forEach((rIdx, posIdx) => {
    if (rowDominantType.has(rIdx)) return;
    // Nếu có hàng phía sau (gần cuối hơn) là standard -> hàng hiện tại chắc chắn là standard
    const hasLaterStandard = sortedRowIndices
      .slice(posIdx + 1)
      .some((laterIdx) => rowDominantType.get(laterIdx) === 'standard');
    if (hasLaterStandard || posIdx <= frontFallbackLimit) {
      rowDominantType.set(rIdx, 'standard');
    } else {
      rowDominantType.set(rIdx, 'vip');
    }
  });

  const rowLabels = [];
  const walkwayBeforeRowLabels = [];
  const finalSeats = [];

  sortedRowIndices.forEach((rIdx, rowIndex) => {
    const rowSeats = rowsMap
      .get(rIdx)
      .slice()
      .sort((a, b) => a.col - b.col);
    const rowLabel =
      rowSeats.find((s) => s.label)?.label ||
      (Array.isArray(rawRoom.rows) && rawRoom.rows[rowIndex]) ||
      String.fromCharCode(65 + rowIndex);
    rowLabels.push(rowLabel);
    if (rowIndex > 0 && rIdx - sortedRowIndices[rowIndex - 1] > 1) {
      walkwayBeforeRowLabels.push(rowLabel);
    }

    const fallbackType = rowDominantType.get(rIdx) || 'vip';
    const typedSeats = rowSeats.map((s) => ({
      ...s,
      type: s.rawType || fallbackType,
    }));

    // Tách ghế sweetbox để gom cặp span: 2 (ưu tiên couple_code, sau đó cặp liền kề col + 1)
    const usedIds = new Set();
    const rowOutput = [];

    const sweetboxSeats = typedSeats.filter((s) => s.type === 'sweetbox');
    if (sweetboxSeats.length > 0) {
      const byCouple = new Map();
      const ungrouped = [];
      sweetboxSeats.forEach((s) => {
        if (s.coupleCode) {
          if (!byCouple.has(s.coupleCode)) byCouple.set(s.coupleCode, []);
          byCouple.get(s.coupleCode).push(s);
        } else {
          ungrouped.push(s);
        }
      });

      byCouple.forEach((pair) => {
        pair.sort((a, b) => a.col - b.col);
        for (let i = 0; i < pair.length; i += 2) {
          const left = pair[i];
          const right = pair[i + 1];
          if (right && right.col === left.col + 1) {
            const code = `${left.areacode}-${right.areacode}`;
            usedIds.add(left.areacode || `${left.col}`);
            usedIds.add(right.areacode || `${right.col}`);
            rowOutput.push({
              id: code,
              row: rowLabel,
              rowIndex,
              col: left.col,
              code,
              type: 'sweetbox',
              span: 2,
              status: 'available',
            });
          } else {
            const code = left.areacode || `${rowLabel}${left.col}`;
            usedIds.add(left.areacode || `${left.col}`);
            rowOutput.push({
              id: code,
              row: rowLabel,
              rowIndex,
              col: left.col,
              code,
              type: 'sweetbox',
              span: 1,
              status: 'available',
            });
          }
        }
      });

      ungrouped.sort((a, b) => a.col - b.col);
      for (let i = 0; i < ungrouped.length; i++) {
        const left = ungrouped[i];
        const right = ungrouped[i + 1];
        if (right && right.col === left.col + 1) {
          const code = `${left.areacode}-${right.areacode}`;
          usedIds.add(left.areacode || `${left.col}`);
          usedIds.add(right.areacode || `${right.col}`);
          rowOutput.push({
            id: code,
            row: rowLabel,
            rowIndex,
            col: left.col,
            code,
            type: 'sweetbox',
            span: 2,
            status: 'available',
          });
          i += 1;
        } else {
          const code = left.areacode || `${rowLabel}${left.col}`;
          usedIds.add(left.areacode || `${left.col}`);
          rowOutput.push({
            id: code,
            row: rowLabel,
            rowIndex,
            col: left.col,
            code,
            type: 'sweetbox',
            span: 1,
            status: 'available',
          });
        }
      }
    }

    typedSeats.forEach((s) => {
      if (s.type === 'sweetbox' && usedIds.has(s.areacode || `${s.col}`)) return;
      const code = s.areacode || `${rowLabel}${s.col}`;
      rowOutput.push({
        id: code,
        row: rowLabel,
        rowIndex,
        col: s.col,
        code,
        type: s.type,
        span: 1,
        status: 'available',
      });
    });

    rowOutput.sort((a, b) => a.col - b.col);
    finalSeats.push(...rowOutput);
  });

  // Chọn defaultSeatCode ở hàng giữa, ghế gần trung tâm nhất
  const midRowIdx = Math.floor(totalRows / 2);
  const midRowSeats = finalSeats.filter((s) => s.rowIndex === midRowIdx);
  const centerCol = (maxCol + 1) / 2;
  const bestDefault =
    midRowSeats
      .slice()
      .sort((a, b) => Math.abs(a.col - centerCol) - Math.abs(b.col - centerCol))[0] ||
    finalSeats[0];

  return {
    formatId: 'standard',
    isRealLayout: true,
    cinemaId: meta.cinemaId || null,
    cinemaName: meta.cinemaName || null,
    roomName: meta.roomName || null,
    rows: rowLabels.length,
    cols: maxCol,
    aisleCols,
    rowLabels,
    walkwayBeforeRowLabels,
    defaultSeatCode: bestDefault?.code || 'E5',
    seats: finalSeats,
  };
}

// Dựng trọn bộ cấu hình phòng chiếu Standard tự co giãn từ seatLayout đầu vào
export function buildStandardAuditoriumLayout(seatLayoutInput = null) {
  const spec = STANDARD_ROOM_SPEC;
  const seatLayout = seatLayoutInput || getMockSeatLayout();
  const { colCenters, aisleSet, internalAisleXs } = computeColumnCenters(
    seatLayout.cols,
    seatLayout.aisleCols,
    spec.seatSpacingX,
    spec.aisleWidth
  );

  const totalRows = seatLayout.rowLabels.length;
  const firstRowZ = -4.0;

  // Nhóm ghế theo hàng
  const seatsByRow = new Map();
  seatLayout.rowLabels.forEach((label) => seatsByRow.set(label, []));
  seatLayout.seats.forEach((rawSeat) => {
    if (!seatsByRow.has(rawSeat.row)) seatsByRow.set(rawSeat.row, []);
    seatsByRow.get(rawSeat.row).push(rawSeat);
  });

  const rows = [];
  let minX = Infinity;
  let maxX = -Infinity;

  seatLayout.rowLabels.forEach((rowLabel, rowIndex) => {
    const rawRowSeats = (seatsByRow.get(rowLabel) || []).slice().sort((a, b) => a.col - b.col);
    const z = Number((firstRowZ + rowIndex * spec.rowSpacingZ).toFixed(2));
    const y = Number((spec.baseY + rowIndex * spec.rowStepY).toFixed(2));

    const isContinuousSweetboxRow =
      rawRowSeats.length > 0 &&
      rawRowSeats.every((s) => s.type === 'sweetbox' && s.span === 2) &&
      rawRowSeats.every((s, idx) => idx === 0 || s.col === rawRowSeats[idx - 1].col + 2);

    let sweetboxRowAnchorX = 0;
    if (isContinuousSweetboxRow) {
      const firstS = rawRowSeats[0];
      const lastS = rawRowSeats[rawRowSeats.length - 1];
      const firstX =
        colCenters[firstS.col + 1] !== undefined
          ? (colCenters[firstS.col] + colCenters[firstS.col + 1]) / 2
          : colCenters[firstS.col] ?? 0;
      const lastX =
        colCenters[lastS.col + 1] !== undefined
          ? (colCenters[lastS.col] + colCenters[lastS.col + 1]) / 2
          : colCenters[lastS.col] ?? 0;
      sweetboxRowAnchorX = (firstX + lastX) / 2;
    }

    const seats = [];
    rawRowSeats.forEach((rawSeat, sIdx) => {
      // Chỉ dựng khoang Sweetbox cho những ghế có type === 'sweetbox' trong seatLayout
      const isSweetbox = rawSeat.type === 'sweetbox';
      const effectiveSpan = isSweetbox && rawSeat.span === 2 ? 2 : 1;

      let x = 0;
      if (isContinuousSweetboxRow) {
        const pitch = 1.42;
        const centerIdx = (rawRowSeats.length - 1) / 2;
        x = Number((sweetboxRowAnchorX + (sIdx - centerIdx) * pitch).toFixed(2));
      } else if (effectiveSpan === 2 && colCenters[rawSeat.col + 1] !== undefined) {
        x = Number(((colCenters[rawSeat.col] + colCenters[rawSeat.col + 1]) / 2).toFixed(2));
      } else {
        x = Number((colCenters[rawSeat.col] ?? 0).toFixed(2));
      }

      const halfFootprint = isSweetbox ? 0.71 : 0.36;
      minX = Math.min(minX, x - halfFootprint);
      maxX = Math.max(maxX, x + halfFootprint);

      const frontLimit = totalRows >= 10 ? 2 : 1;
      const highStart = totalRows >= 10 ? totalRows - 3 : totalRows - 2;
      const zoneId = isSweetbox
        ? 'sweetbox'
        : rowIndex <= frontLimit
          ? 'front'
          : rowIndex >= highStart
            ? 'high'
            : rawSeat.type === 'vip'
              ? 'vip'
              : 'standard';

      const zoneName = isSweetbox
        ? 'Hàng cuối • Ghế đôi Sweetbox'
        : zoneId === 'front'
          ? 'Hàng gần (Màn hình choán tầm mắt)'
          : zoneId === 'high'
            ? 'Hàng cao bao quát toàn màn hình'
            : rawSeat.type === 'vip'
              ? 'Hàng giữa VIP (Tầm nhìn vàng)'
              : 'Hàng giữa • Cánh rạp';

      seats.push({
        id: rawSeat.id,
        row: rowLabel,
        rowIndex,
        col: rawSeat.col,
        code: rawSeat.code,
        label: rawSeat.code,
        type: rawSeat.type,
        span: effectiveSpan,
        status: rawSeat.status || 'available',
        originalPrice: rawSeat.originalPrice,
        kteaPrice: rawSeat.kteaPrice,
        hasAisleBefore: aisleSet.has(rawSeat.col - 1),
        zoneId,
        zoneName,
        x,
        y,
        z,
      });
    });

    const rowHasSweetbox = seats.some((s) => s.type === 'sweetbox');
    const frontLimit = totalRows >= 10 ? 2 : 1;
    const highStart = totalRows >= 10 ? totalRows - 3 : totalRows - 2;
    const rowZoneId = rowHasSweetbox
      ? 'sweetbox'
      : rowIndex <= frontLimit
        ? 'front'
        : rowIndex >= highStart
          ? 'high'
          : 'vip';

    const walkwaySet = new Set(seatLayout.walkwayBeforeRowLabels || []);
    rows.push({
      row: rowLabel,
      y,
      z,
      hasWalkwayBefore: walkwaySet.has(rowLabel),
      zoneId: rowZoneId,
      zoneLabel:
        rowZoneId === 'sweetbox'
          ? 'Ghế đôi Sweetbox'
          : rowZoneId === 'front'
            ? 'Hàng gần'
            : rowZoneId === 'high'
              ? 'Hàng cao toàn cảnh'
              : 'Khu trung tâm VIP',
      seats,
    });
  });

  if (!Number.isFinite(minX)) {
    minX = -3.4;
    maxX = 3.4;
  }

  const firstRow = rows[0] || { y: spec.baseY, z: firstRowZ };
  const lastRow = rows[rows.length - 1] || firstRow;

  const seatBounds = {
    minX,
    maxX,
    width: Number((maxX - minX).toFixed(2)),
    halfWidth: Number(Math.max(Math.abs(minX), Math.abs(maxX)).toFixed(2)),
    firstRowZ: firstRow.z,
    lastRowZ: lastRow.z,
    firstRowY: firstRow.y,
    lastRowY: lastRow.y,
    minZ: Number((firstRow.z - spec.rowSpacingZ / 2).toFixed(2)),
    maxZ: Number((lastRow.z + spec.rowSpacingZ / 2).toFixed(2)),
    minY: firstRow.y,
    maxY: Number((lastRow.y + 1.25).toFixed(2)),
  };

  // Tính kích thước vỏ phòng, màn hình, trần & sân khấu từ seatBounds
  const roomWidth = Number(
    Math.max(spec.minRoomWidth, seatBounds.width + spec.sideMargin * 2).toFixed(2)
  );
  const screenZ = Number((seatBounds.firstRowZ - spec.frontDistanceFromScreen).toFixed(2));
  const frontZ = Number((screenZ - 0.4).toFixed(2));
  const screenWidth = Number(
    Math.min(roomWidth - 1.2, roomWidth * spec.screenWidthRatio).toFixed(2)
  );
  const screenHeight = Number((screenWidth / spec.screenAspect).toFixed(2));
  const screenCurveDepth = Number((screenWidth * spec.screenCurveRatio).toFixed(2));
  const screenCenterY = Number((spec.screenBottomY + screenHeight / 2).toFixed(2));
  const roomHeight = Number(
    Math.max(seatBounds.maxY + 3.4, spec.screenBottomY + screenHeight + 1.05).toFixed(2)
  );

  const rearOffset = Math.max(2.1, Math.min(3.2, seatBounds.width * 0.22));
  const backZ = Number((seatBounds.lastRowZ + rearOffset + 0.85).toFixed(2));

  const screen = {
    width: screenWidth,
    height: screenHeight,
    curveDepth: screenCurveDepth,
    centerY: screenCenterY,
    z: screenZ,
    frameThickness: spec.screenFrameThickness,
  };

  const room = {
    width: roomWidth,
    height: roomHeight,
    frontZ,
    backZ,
    stageWidth: Number((roomWidth - 0.6).toFixed(2)),
    stageHeight: 0.22,
    stageDepth: 1.0,
    stageY: 0.16,
    stageZ: Number((screenZ + 0.56).toFixed(2)),
  };

  const cameras = {
    ceiling: computeFittedCamera({
      targetBox: seatBounds,
      viewType: 'ceiling',
      aspect: 1.85,
      room,
      screen,
      isZoomedZone: false,
    }),
    fromScreen: computeFittedCamera({
      targetBox: seatBounds,
      viewType: 'from-screen',
      aspect: 1.85,
      room,
      screen,
      isZoomedZone: false,
    }),
    povFov: spec.povFov,
  };

  // Nội suy cao độ sàn bậc thang tại bất kỳ tọa độ Z nào để đặt đèn & loa bám chuẩn độ dốc
  const slopeStartZ = seatBounds.firstRowZ - spec.rowSpacingZ / 2;
  const slopeEndZ = seatBounds.lastRowZ + spec.rowSpacingZ / 2;
  const getFloorYAtZ = (z) => {
    const t = THREE.MathUtils.clamp(
      (z - slopeStartZ) / Math.max(0.5, slopeEndZ - slopeStartZ),
      0,
      1
    );
    return t * seatBounds.lastRowY;
  };

  // Sinh các khoang tường, đèn hắt 2 chiều & đèn rọi tường bám chuẩn độ dốc
  const baySpanStart = frontZ + 2.2;
  const baySpanEnd = backZ - 0.6;
  const bayCount = Math.max(7, Math.round((baySpanEnd - baySpanStart) / 2.0));
  const bayStep = (baySpanEnd - baySpanStart) / bayCount;
  const bayCentersZ = [];
  for (let i = 0; i < bayCount; i++) {
    bayCentersZ.push(Number((baySpanStart + (i + 0.5) * bayStep).toFixed(2)));
  }

  const sconceIndices =
    bayCount >= 9 ? [1, 3, 5, 7] : bayCount >= 7 ? [1, 3, 5] : [1, bayCount - 2];
  const sconcePositionsZ = sconceIndices
    .map((idx) => bayCentersZ[idx])
    .filter((v) => v !== undefined);
  const sconceItems = sconcePositionsZ.map((z) => ({
    z,
    y: Number(
      Math.min(room.height - 1.75, Math.max(2.6, getFloorYAtZ(z) + spec.wainscotHeight + 1.55)).toFixed(2)
    ),
  }));

  const wallLightZs = [
    Number((frontZ + 5.8).toFixed(2)),
    Number((backZ - 3.6).toFixed(2)),
  ];
  const wallLightItems = wallLightZs.map((z) => ({
    z,
    y: Number(
      Math.min(room.height - 1.7, Math.max(2.7, getFloorYAtZ(z) + spec.wainscotHeight + 1.65)).toFixed(2)
    ),
  }));

  // Loa surround tường bám dốc
  const speakerCount = Math.max(4, Math.round((seatBounds.lastRowZ - screenZ) / 3.2));
  const sideSpeakerItems = [];
  for (let i = 0; i < speakerCount; i++) {
    const z = Number(
      (screenZ + 4.4 + ((seatBounds.lastRowZ - (screenZ + 4.0)) * i) / Math.max(1, speakerCount - 1)).toFixed(2)
    );
    const y = Number(
      Math.min(room.height - 1.15, getFloorYAtZ(z) + spec.wainscotHeight + 2.85).toFixed(2)
    );
    sideSpeakerItems.push({ z, y });
  }

  // Dầm trần & hốc chao đèn âm trần
  const beamCount = Math.max(4, Math.round((backZ - frontZ) / 4.2));
  const beamZs = [];
  const downlightZs = [];
  for (let i = 0; i < beamCount; i++) {
    const z = Number(
      (frontZ + 3.2 + ((backZ - frontZ - 5.2) * i) / Math.max(1, beamCount - 1)).toFixed(2)
    );
    beamZs.push(z);
    downlightZs.push(Number((z + 1.1).toFixed(2)));
  }
  const dlHalf = Number(Math.min(room.width * 0.34, seatBounds.halfWidth + 0.6).toFixed(2));
  const downlightXs =
    room.width >= 20 ? [-dlHalf, -dlHalf * 0.34, dlHalf * 0.34, dlHalf] : [-dlHalf, 0, dlHalf];

  // Lối đi LED: gồm lối đi biên ngoài khối ghế + lối đi nội bộ (nếu seatLayout có aisleCols)
  const outerAisleX = Number((seatBounds.halfWidth + 0.95).toFixed(2));
  const aisleLedXs = [-outerAisleX, ...internalAisleXs, outerAisleX];

  const config = {
    id: spec.id,
    label: spec.label,
    displayFormat: spec.displayFormat,
    seatBounds,
    room,
    screen,
    seating: {
      stepDepth: Number(spec.rowSpacingZ.toFixed(2)),
      stepWidth: Number((room.width - 0.4).toFixed(2)),
      nosingWidth: Number(Math.min(room.width - 1.2, seatBounds.width + 3.2).toFixed(2)),
      stepLedWidth: Number(Math.min(room.width - 1.4, Math.max(6.0, seatBounds.width + 1.8)).toFixed(2)),
      aisleLedXs,
      defaultSeatId:
        seatLayout.defaultSeatCode ||
        seatsByRow.get(seatLayout.rowLabels[Math.floor(totalRows / 2)])?.[0]?.id ||
        'E5',
    },
    walls: {
      panelColorSconce: spec.panelColorSconce,
      panelColorRegular: spec.panelColorRegular,
      sconceColor: spec.sconceColor,
      sconcePositionsZ,
      sconceItems,
      wallLightItems,
      bayCentersZ,
      bayLen: Number((bayStep - 0.04).toFixed(2)),
      wainscotHeight: spec.wainscotHeight,
      wainscotStartZ: Number((frontZ + 1.6).toFixed(2)),
      wainscotSlopeStartZ: Number((seatBounds.firstRowZ - spec.rowSpacingZ * 0.5).toFixed(2)),
      wainscotSlopeEndZ: Number((seatBounds.lastRowZ - spec.rowSpacingZ * 0.4).toFixed(2)),
    },
    speakers: {
      sideItems: sideSpeakerItems,
    },
    ceiling: {
      beamZs,
      downlightZs,
      downlightXs,
    },
    cameras,
  };

  const allSeats = rows.flatMap((r) => r.seats);
  const quickZones = buildQuickZonesFromRows(spec, rows);
  const defaultSeat =
    allSeats.find((s) => s.id === config.seating.defaultSeatId) ||
    allSeats[Math.floor(allSeats.length / 2)] ||
    allSeats[0];

  return {
    config,
    rows,
    allSeats,
    quickZones,
    defaultSeat,
    hasSweetbox: allSeats.some((s) => s.type === 'sweetbox'),
  };
}

let cachedDefaultLayout = null;

export function getStandardAuditoriumLayout(customSeatLayout = null) {
  if (!customSeatLayout) {
    if (!cachedDefaultLayout) {
      cachedDefaultLayout = buildStandardAuditoriumLayout();
    }
    return cachedDefaultLayout;
  }
  return buildStandardAuditoriumLayout(customSeatLayout);
}
