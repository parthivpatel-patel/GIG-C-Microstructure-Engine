/**
 * Shared Three.js institutional 3D primitives: crisp axis tick sprites,
 * vertex-colored financial terrain/surface geometry, and reusable GPU pools.
 */
import * as THREE from 'three';
import type {Tick} from './axisFormat';
import type {Terrain, Surface} from './research3d';

export type ThemePalette = {
  bg: string;
  floor: number;
  gridMajor: number;
  gridMinor: number;
  axis: number;
  text: string;
  title: string;
  bidLow: THREE.Color;
  bidHigh: THREE.Color;
  askLow: THREE.Color;
  askHigh: THREE.Color;
  volLow: THREE.Color;
  volMid: THREE.Color;
  volHigh: THREE.Color;
  neutral: THREE.Color;
};

export function scenePalette(light: boolean): ThemePalette {
  return light ? {
    bg: '#f2f5f9',
    floor: 0xe6ecf3,
    gridMajor: 0x9fb0c2,
    gridMinor: 0xc9d5e2,
    axis: 0x56697d,
    text: '#243647',
    title: '#0f2233',
    bidLow: new THREE.Color('#0f766e'),
    bidHigh: new THREE.Color('#10b981'),
    askLow: new THREE.Color('#be123c'),
    askHigh: new THREE.Color('#f43f5e'),
    volLow: new THREE.Color('#0284c7'),
    volMid: new THREE.Color('#7c3aed'),
    volHigh: new THREE.Color('#d97706'),
    neutral: new THREE.Color('#64748b'),
  } : {
    bg: '#080c12',
    floor: 0x0d131d,
    gridMajor: 0x263447,
    gridMinor: 0x16202e,
    axis: 0x475c75,
    text: '#a9bccf',
    title: '#e2ebf4',
    bidLow: new THREE.Color('#0b5d4e'),
    bidHigh: new THREE.Color('#2ee6b6'),
    askLow: new THREE.Color('#7f1d35'),
    askHigh: new THREE.Color('#ff6b81'),
    volLow: new THREE.Color('#22d3ee'),
    volMid: new THREE.Color('#8b5cf6'),
    volHigh: new THREE.Color('#f59e0b'),
    neutral: new THREE.Color('#475569'),
  };
}

/** Crisp CanvasTexture sprite for 3D numerical ticks and axis titles. */
export function makeTextSprite(text: string, color: string, bold = false): THREE.Sprite {
  const canvas = document.createElement('canvas');
  const fontSize = bold ? 30 : 25;
  const ctx = canvas.getContext('2d')!;
  const font = `${bold ? 600 : 500} ${fontSize}px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace`;
  ctx.font = font;
  const width = Math.ceil(ctx.measureText(text).width) + 24;
  const height = fontSize + 18;
  canvas.width = Math.max(64, width);
  canvas.height = Math.max(36, height);
  ctx.font = font;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = color;
  ctx.fillText(text, canvas.width / 2, canvas.height / 2);
  const texture = new THREE.CanvasTexture(canvas);
  texture.minFilter = THREE.LinearFilter;
  texture.generateMipmaps = false;
  const material = new THREE.SpriteMaterial({map: texture, transparent: true, depthTest: false});
  const sprite = new THREE.Sprite(material);
  const scale = bold ? 0.017 : 0.0145;
  sprite.scale.set(canvas.width * scale, canvas.height * scale, 1);
  return sprite;
}

export function disposeGroup(group: THREE.Group) {
  for (const child of [...group.children]) {
    const obj = child as THREE.Mesh & {material?: THREE.Material | THREE.Material[]};
    if (obj.geometry) obj.geometry.dispose();
    const mats = Array.isArray(obj.material) ? obj.material : obj.material ? [obj.material] : [];
    for (const m of mats) {
      const spriteMat = m as THREE.SpriteMaterial;
      if (spriteMat.map) spriteMat.map.dispose();
      m.dispose();
    }
    group.remove(child);
  }
}

/** Build the architectural reference cage (floor grid + back walls + axis ticks/titles). */
export function populateAxes(
  group: THREE.Group,
  ticks: {x: Tick[]; y: Tick[]; z: Tick[]} | undefined,
  titles: [string, string, string] | undefined,
  palette: ThemePalette,
  bounds: {xMin: number; xMax: number; yMax: number; zMin: number; zMax: number} = {xMin: -6.5, xMax: 6.5, yMax: 5.2, zMin: -4.4, zMax: 4.4},
) {
  disposeGroup(group);
  const {xMin, xMax, yMax, zMin, zMax} = bounds;
  const linePos: number[] = [];
  // Floor perimeter & axis edges
  linePos.push(xMin, 0, zMax, xMax, 0, zMax); // X front
  linePos.push(xMax, 0, zMin, xMax, 0, zMax); // Z right
  linePos.push(xMin, 0, zMin, xMin, yMax, zMin); // Y back-left
  linePos.push(xMin, 0, zMin, xMax, 0, zMin); // X back
  linePos.push(xMin, 0, zMin, xMin, 0, zMax); // Z left
  // Subtle horizontal elevation rings on back wall
  for (const t of ticks?.y || []) {
    if (t.at <= 0.05) continue;
    linePos.push(xMin, t.at, zMin, xMax, t.at, zMin);
    linePos.push(xMin, t.at, zMin, xMin, t.at, zMax);
  }
  const cageGeo = new THREE.BufferGeometry();
  cageGeo.setAttribute('position', new THREE.Float32BufferAttribute(linePos, 3));
  group.add(new THREE.LineSegments(cageGeo, new THREE.LineBasicMaterial({color: palette.axis, transparent: true, opacity: 0.45})));

  if (ticks) {
    for (const t of ticks.x) {
      const s = makeTextSprite(t.label, palette.text);
      s.position.set(t.at, -0.35, zMax + 0.55);
      group.add(s);
    }
    for (const t of ticks.y) {
      const s = makeTextSprite(t.label, palette.text);
      s.position.set(xMin - 0.85, t.at, zMin);
      group.add(s);
    }
    for (const t of ticks.z) {
      const s = makeTextSprite(t.label, palette.text);
      s.position.set(xMax + 0.9, -0.25, t.at);
      group.add(s);
    }
  }
  if (titles) {
    const tx = makeTextSprite(titles[0].toUpperCase(), palette.title, true);
    tx.position.set((xMin + xMax) / 2, -0.65, zMax + 1.6);
    group.add(tx);
    const ty = makeTextSprite(titles[1].toUpperCase(), palette.title, true);
    ty.position.set(xMin - 0.9, yMax + 0.75, zMin);
    group.add(ty);
    const tz = makeTextSprite(titles[2].toUpperCase(), palette.title, true);
    tz.position.set(xMax + 2.05, -0.45, (zMin + zMax) / 2);
    group.add(tz);
  }
}

/** Vertex-colored heightfield terrain mesh + contour edges for order-book liquidity. */
export function buildTerrainMesh(terrain: Terrain, palette: ThemePalette, yScale = 1): {mesh: THREE.Mesh; contours: THREE.LineSegments} | null {
  const {rows, cols, x, z, y, side} = terrain;
  if (rows < 1 || cols < 2) return null;
  const positions: number[] = [];
  const colors: number[] = [];
  const indices: number[] = [];
  const contourPos: number[] = [];
  const tmp = new THREE.Color();

  const colorAt = (heightNorm: number, s: number) => {
    const t = Math.min(1, Math.max(0, heightNorm));
    if (s < 0) return tmp.copy(palette.bidLow).lerp(palette.bidHigh, 0.25 + 0.75 * t);
    if (s > 0) return tmp.copy(palette.askLow).lerp(palette.askHigh, 0.25 + 0.75 * t);
    return tmp.copy(palette.neutral);
  };

  if (rows === 1) {
    // Single snapshot: build an extruded ribbon wall so it looks solid and institutional even at 1 frame!
    const z0 = z[0] - 0.45, z1 = z[0] + 0.45;
    for (let c = 0; c < cols; c++) {
      const h = Number.isNaN(y[c]) ? 0 : y[c] * yScale;
      const col = colorAt(h / 5, side[c]);
      positions.push(x[c], h, z0, x[c], h, z1, x[c], 0, z0, x[c], 0, z1);
      for (let k = 0; k < 4; k++) colors.push(col.r, col.g, col.b);
      if (c > 0 && !Number.isNaN(y[c - 1]) && !Number.isNaN(y[c])) {
        const b = (c - 1) * 4, n = c * 4;
        // Top cap + front wall + back wall
        indices.push(b, n, b + 1, n, n + 1, b + 1);
        indices.push(b + 1, n + 1, b + 3, n + 1, n + 3, b + 3);
        indices.push(b, b + 2, n, n, b + 2, n + 2);
        contourPos.push(x[c - 1], y[c - 1] * yScale + 0.02, z1, x[c], h + 0.02, z1);
      }
    }
  } else {
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const idx = r * cols + c;
        const h = Number.isNaN(y[idx]) ? 0 : y[idx] * yScale;
        positions.push(x[c], h, z[r]);
        const col = colorAt(h / 5, side[idx]);
        colors.push(col.r, col.g, col.b);
      }
    }
    for (let r = 1; r < rows; r++) {
      for (let c = 1; c < cols; c++) {
        const a = (r - 1) * cols + (c - 1);
        const b = (r - 1) * cols + c;
        const d = r * cols + (c - 1);
        const e = r * cols + c;
        if (Number.isNaN(y[a]) || Number.isNaN(y[b]) || Number.isNaN(y[d]) || Number.isNaN(y[e])) continue;
        // Do not bridge across the bid/ask spread canyon with a fake cliff
        const hasBid = side[a] < 0 || side[b] < 0 || side[d] < 0 || side[e] < 0;
        const hasAsk = side[a] > 0 || side[b] > 0 || side[d] > 0 || side[e] > 0;
        if (hasBid && hasAsk) continue;
        indices.push(a, b, d, b, e, d);
        contourPos.push(x[c - 1], y[d] * yScale + 0.015, z[r], x[c], y[e] * yScale + 0.015, z[r]);
      }
    }
    // Front-edge drop-skirt (latest snapshot r = rows - 1) down to y = 0 for solid volumetric grounding
    const lastRow = rows - 1;
    for (let c = 1; c < cols; c++) {
      const i0 = lastRow * cols + (c - 1), i1 = lastRow * cols + c;
      if (Number.isNaN(y[i0]) || Number.isNaN(y[i1])) continue;
      if ((side[i0] < 0 && side[i1] > 0) || (side[i0] > 0 && side[i1] < 0)) continue;
      if (y[i0] <= 0.01 && y[i1] <= 0.01) continue;
      const base = positions.length / 3;
      const col0 = colorAt(y[i0] / 5, side[i0]);
      const col1 = colorAt(y[i1] / 5, side[i1]);
      positions.push(
        x[c - 1], y[i0] * yScale, z[lastRow],
        x[c], y[i1] * yScale, z[lastRow],
        x[c - 1], 0, z[lastRow],
        x[c], 0, z[lastRow],
      );
      colors.push(
        col0.r, col0.g, col0.b,
        col1.r, col1.g, col1.b,
        col0.r * 0.45, col0.g * 0.45, col0.b * 0.45,
        col1.r * 0.45, col1.g * 0.45, col1.b * 0.45,
      );
      indices.push(base, base + 1, base + 2, base + 1, base + 3, base + 2);
    }
  }

  if (!indices.length) return null;
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  geo.setIndex(indices);
  geo.computeVertexNormals();
  const mat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    side: THREE.DoubleSide,
    roughness: 0.42,
    metalness: 0.12,
    transparent: true,
    opacity: 0.88,
  });
  const mesh = new THREE.Mesh(geo, mat);

  const cGeo = new THREE.BufferGeometry();
  cGeo.setAttribute('position', new THREE.Float32BufferAttribute(contourPos, 3));
  const contours = new THREE.LineSegments(cGeo, new THREE.LineBasicMaterial({color: 0xffffff, transparent: true, opacity: 0.22}));
  return {mesh, contours};
}

/** Vertex-colored smooth elevation surface for volatility / ribbon / curtain models. */
export function buildGradientSurface(surface: Surface, style: string, palette: ThemePalette, yScale = 1): THREE.Mesh {
  const verts = new Float32Array(surface.vertices.length);
  const colors = new Float32Array(surface.vertices.length);
  const baseColor = new THREE.Color(surface.color);
  const tmp = new THREE.Color();
  for (let i = 0; i < surface.vertices.length; i += 3) {
    const x = surface.vertices[i], y = surface.vertices[i + 1] * yScale, z = surface.vertices[i + 2];
    verts[i] = x; verts[i + 1] = y; verts[i + 2] = z;
    if (style === 'surface') {
      const t = Math.min(1, Math.max(0, y / (5 * yScale || 1)));
      if (t < 0.5) tmp.copy(palette.volLow).lerp(palette.volMid, t * 2);
      else tmp.copy(palette.volMid).lerp(palette.volHigh, (t - 0.5) * 2);
    } else if (style === 'curtain') {
      tmp.copy(z >= 0 ? palette.bidHigh : palette.askHigh);
    } else if (style === 'ribbon') {
      tmp.copy(z < 0 ? palette.bidHigh : palette.askHigh);
    } else {
      const t = Math.min(1, Math.max(0, y / (5 * yScale || 1)));
      tmp.copy(baseColor).multiplyScalar(0.55 + 0.65 * t);
    }
    colors[i] = tmp.r; colors[i + 1] = tmp.g; colors[i + 2] = tmp.b;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(verts, 3));
  geo.setAttribute('color', new THREE.BufferAttribute(colors, 3));
  geo.setIndex(surface.indices);
  geo.computeVertexNormals();
  const mat = new THREE.MeshStandardMaterial({
    vertexColors: true,
    side: THREE.DoubleSide,
    roughness: 0.45,
    metalness: 0.1,
    transparent: true,
    opacity: style === 'ribbon' || style === 'curtain' ? 0.65 : 0.84,
  });
  return new THREE.Mesh(geo, mat);
}

/**
 * Grounded vertical price elevation wall along z = 0 plus crisp price crest line
 * and zero-return reference rail for the Price & Return 3D visualization.
 */
export function buildPriceAreaWall(
  marks: {x: number; y: number; z: number}[],
  mapY: (rawY: number) => number,
  palette: ThemePalette,
): {wall: THREE.Mesh; crest: THREE.Line; baseline: THREE.Line} | null {
  if (marks.length < 2) return null;
  const positions: number[] = [];
  const colors: number[] = [];
  const indices: number[] = [];
  const crestPts: number[] = [];

  const topCol = palette.volLow.clone();
  const botCol = palette.volLow.clone().multiplyScalar(0.24);

  for (let i = 0; i < marks.length; i++) {
    const x = marks[i].x;
    const y = Math.max(0.04, mapY(marks[i].y));
    positions.push(x, 0, 0, x, y, 0);
    colors.push(botCol.r, botCol.g, botCol.b, topCol.r, topCol.g, topCol.b);
    crestPts.push(x, y + 0.03, 0);
    if (i > 0) {
      const a = (i - 1) * 2, b = i * 2;
      indices.push(a, b, a + 1, b, b + 1, a + 1);
    }
  }

  const wallGeo = new THREE.BufferGeometry();
  wallGeo.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  wallGeo.setAttribute('color', new THREE.Float32BufferAttribute(colors, 3));
  wallGeo.setIndex(indices);
  wallGeo.computeVertexNormals();
  const wall = new THREE.Mesh(
    wallGeo,
    new THREE.MeshStandardMaterial({
      vertexColors: true,
      side: THREE.DoubleSide,
      roughness: 0.5,
      metalness: 0.08,
      transparent: true,
      opacity: 0.42,
      depthWrite: false,
    }),
  );

  const crestGeo = new THREE.BufferGeometry();
  crestGeo.setAttribute('position', new THREE.Float32BufferAttribute(crestPts, 3));
  const crest = new THREE.Line(crestGeo, new THREE.LineBasicMaterial({color: topCol, transparent: true, opacity: 0.95}));

  const baseGeo = new THREE.BufferGeometry();
  baseGeo.setAttribute('position', new THREE.Float32BufferAttribute([marks[0].x, 0.01, 0, marks.at(-1)!.x, 0.01, 0], 3));
  const baseline = new THREE.Line(baseGeo, new THREE.LineBasicMaterial({color: palette.axis, transparent: true, opacity: 0.65}));

  return {wall, crest, baseline};
}
