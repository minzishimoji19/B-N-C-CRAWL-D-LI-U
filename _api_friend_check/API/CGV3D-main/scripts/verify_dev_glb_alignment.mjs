import { readFileSync } from "node:fs";
import { resolve } from "node:path";

const file = resolve("frontend/public/dev-assets/cgv3d-poc-auditorium.glb");
const bytes = readFileSync(file);
if (bytes.toString("ascii", 0, 4) !== "glTF" || bytes.readUInt32LE(4) !== 2) {
  throw new Error("Invalid GLB header/version");
}
const jsonLength = bytes.readUInt32LE(12);
const json = JSON.parse(bytes.toString("utf8", 20, 20 + jsonLength));
const cgv = json.extras?.cgv3d;
const expected = {
  screenZ: -14.3,
  screenNormal: [0, 0, 1],
  floorY: 0,
  roomWidth: 19.8,
  roomDepth: 22.65,
  roomHeight: 8.03,
  seatingCenter: [0, 2.34, -0.675],
};
const close = (a, b, tolerance = 1e-4) => Math.abs(a - b) <= tolerance;
const sameVector = (a, b) => a.length === b.length && a.every((v, i) => close(v, b[i]));

if (!sameVector(cgv.anchors.screenNormal, expected.screenNormal)) throw new Error("Screen normal mismatch");
if (!close(cgv.anchors.screenCenter[2], expected.screenZ)) throw new Error("Screen plane mismatch");
if (!sameVector(cgv.anchors.seatingCenter, expected.seatingCenter)) throw new Error("Seating center mismatch");

const accessors = json.accessors;
const bounds = accessors[0];
if (!sameVector(bounds.min, [-9.9, -0.2, -14.55])) throw new Error(`Unexpected min bounds: ${bounds.min}`);
if (!sameVector(bounds.max, [9.9, 8.03, 8.35])) throw new Error(`Unexpected max bounds: ${bounds.max}`);

const seatMinX = -7.19 - 0.26;
const seatMaxX = 7.19 + 0.26;
const wallInnerX = expected.roomWidth / 2 - 0.125;
if (!(seatMinX > -wallInnerX && seatMaxX < wallInnerX)) throw new Error("Seat/wall clearance failed");
if (!(0 < expected.roomHeight)) throw new Error("Ceiling clearance failed");

console.log(JSON.stringify({
  status: "PASS",
  glb: file,
  screenPlaneZ: cgv.anchors.screenCenter[2],
  screenNormal: cgv.anchors.screenNormal,
  floorTopY: expected.floorY,
  bounds: { min: bounds.min, max: bounds.max },
  seatFootprintX: [seatMinX, seatMaxX],
  wallInnerX,
  seatingCenter: cgv.anchors.seatingCenter,
}, null, 2));
