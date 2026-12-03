import {FullscreenButton} from './FullscreenButton';
import {bindCameraMotion, OrbitButton} from './OrbitMotion';
import type {CameraMotion} from './OrbitMotion';
import {useEffect, useRef, useState} from 'react';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import type {Plot, Mark} from './research3d';
import {buildGradientSurface, buildPriceAreaWall, buildTerrainMesh, disposeGroup, populateAxes, scenePalette} from './scene3d';

const POOL_CAPACITY = 1024;

type Runtime = {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  surfaces: THREE.Group;
  axes: THREE.Group;
  floor: THREE.Mesh;
  grid: THREE.GridHelper;
  barsPool: THREE.InstancedMesh;
  voxelsPool: THREE.InstancedMesh;
  pointsPool: THREE.InstancedMesh;
  activePool: THREE.InstancedMesh | null;
  draw: () => void;
  motion: CameraMotion;
  marks: Mark[];
};

/**
 * Institutional WebGL 3D financial renderer.
 * Reuses pre-allocated InstancedMesh GPU pools across live updates;
 * automatic camera orbit is disabled by default; camera motion never alters data.
 */
export default function ResearchScene({
  plot,
  voxels,
  logScale = false,
  onFailure,
  orbitPaused,
  onOrbitToggle,
}: {
  plot: Plot;
  voxels: boolean;
  logScale?: boolean;
  onFailure: () => void;
  orbitPaused: boolean;
  onOrbitToggle: () => void;
}) {
  const pausedRef = useRef(orbitPaused);
  pausedRef.current = orbitPaused;
  const fittedRef = useRef(false);
  const lastStyleRef = useRef<string>('');
  const orbit = {paused: orbitPaused, current: pausedRef, toggle: onOrbitToggle};
  const fullscreen = useRef<HTMLElement>(null);
  const host = useRef<HTMLDivElement>(null);
  const runtime = useRef<Runtime | null>(null);
  const [inspection, setInspection] = useState('Hover or click geometry to inspect exact values.');
  const [themeTick, setThemeTick] = useState(0);

  useEffect(() => {
    if (!host.current) return;
    const el = host.current;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({antialias: true, powerPreference: 'low-power'});
      renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5));
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
      renderer.toneMappingExposure = 1.05;
    } catch {
      onFailure();
      return;
    }

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 140);
    camera.position.set(13.5, 9.5, 15.5);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.target.set(0, 1.8, 0);
    controls.minDistance = 4;
    controls.maxDistance = 44;
    controls.maxPolarAngle = Math.PI * 0.495;
    controls.enableDamping = false;
    controls.listenToKeyEvents(renderer.domElement);
    controls.update();

    const surfaces = new THREE.Group();
    const axes = new THREE.Group();
    scene.add(surfaces);
    scene.add(axes);

    const light = document.documentElement.dataset.theme === 'light';
    const pal = scenePalette(light);

    // Subtle grounded architectural floor & precision grid
    const floorGeo = new THREE.PlaneGeometry(15, 10.5);
    floorGeo.rotateX(-Math.PI / 2);
    const floorMat = new THREE.MeshStandardMaterial({color: pal.floor, roughness: 0.92, metalness: 0.05});
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.position.y = -0.04;
    scene.add(floor);

    const grid = new THREE.GridHelper(15, 15, pal.gridMajor, pal.gridMinor);
    grid.position.y = -0.02;
    scene.add(grid);

    // Balanced studio lighting for scientific financial terrain
    scene.add(new THREE.HemisphereLight(0xf8fafc, 0x1e293b, 1.65));
    const keyLight = new THREE.DirectionalLight(0xffffff, 1.9);
    keyLight.position.set(10, 18, 11);
    scene.add(keyLight);
    const rimLight = new THREE.DirectionalLight(0x93c5fd, 0.65);
    rimLight.position.set(-12, 8, -9);
    scene.add(rimLight);

    // Reusable pre-allocated GPU InstancedMesh pools (zero per-frame geometry churn!)
    const barGeo = new THREE.BoxGeometry(1, 1, 1);
    barGeo.translate(0, 0.5, 0); // Anchor base cleanly at y = 0
    const barMat = new THREE.MeshStandardMaterial({roughness: 0.38, metalness: 0.14});
    const barsPool = new THREE.InstancedMesh(barGeo, barMat, POOL_CAPACITY);
    barsPool.count = 0;
    barsPool.frustumCulled = false;

    const voxelGeo = new THREE.BoxGeometry(0.24, 0.24, 0.24);
    const voxelMat = new THREE.MeshStandardMaterial({roughness: 0.42, metalness: 0.12});
    const voxelsPool = new THREE.InstancedMesh(voxelGeo, voxelMat, POOL_CAPACITY);
    voxelsPool.count = 0;
    voxelsPool.frustumCulled = false;

    const pointGeo = new THREE.SphereGeometry(0.085, 10, 8);
    const pointMat = new THREE.MeshStandardMaterial({roughness: 0.35, metalness: 0.1});
    const pointsPool = new THREE.InstancedMesh(pointGeo, pointMat, POOL_CAPACITY);
    pointsPool.count = 0;
    pointsPool.frustumCulled = false;

    scene.add(barsPool, voxelsPool, pointsPool);

    let alive = true;
    let motion: CameraMotion | null = null;
    const draw = () => {
      if (!alive || document.visibilityState !== 'visible') return;
      const t = performance.now();
      renderer.render(scene, camera);
      const c = renderer.domElement;
      c.dataset.renderCount = String(Number(c.dataset.renderCount || 0) + 1);
      c.dataset.renderMs = (performance.now() - t).toFixed(2);
      c.dataset.drawCalls = String(renderer.info.render.calls);
      c.dataset.geometries = String(renderer.info.memory.geometries);
      c.dataset.camera = camera.position.toArray().map(n => n.toFixed(3)).join(',');
    };

    motion = bindCameraMotion(el, renderer.domElement, controls, draw, orbit.current.current);
    const changed = () => { if (!motion?.stepping) draw(); };
    controls.addEventListener('change', changed);

    const applyTheme = () => {
      const isLight = document.documentElement.dataset.theme === 'light';
      const p = scenePalette(isLight);
      scene.background = new THREE.Color(p.bg);
      floorMat.color.setHex(p.floor);
      setThemeTick(v => v + 1);
      draw();
    };
    const observer = new MutationObserver(applyTheme);
    observer.observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});
    applyTheme();

    const c = renderer.domElement;
    c.tabIndex = 0;
    c.setAttribute('role', 'img');
    c.setAttribute('aria-label', '3D quantitative visualization. Drag to rotate, wheel to zoom, right-drag to pan. Exact values in table.');
    c.dataset.testid = 'advanced-research-canvas';
    el.append(c);

    const resized = new ResizeObserver(() => {
      if (el.clientWidth && el.clientHeight) {
        renderer.setSize(el.clientWidth, el.clientHeight, false);
        camera.aspect = el.clientWidth / el.clientHeight;
        camera.updateProjectionMatrix();
        draw();
      }
    });
    resized.observe(el);

    const loss = (e: Event) => { e.preventDefault(); onFailure(); };
    c.addEventListener('webglcontextlost', loss);

    const ray = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const pick = (e: PointerEvent) => {
      const r = runtime.current;
      if (!r?.activePool || r.activePool.count === 0) return;
      const rect = c.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      pointer.set((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1);
      ray.setFromCamera(pointer, camera);
      const hit = ray.intersectObject(r.activePool)[0];
      if (hit?.instanceId !== undefined && r.marks[hit.instanceId]) {
        setInspection(r.marks[hit.instanceId].label);
      }
    };
    c.addEventListener('pointerup', pick);
    c.addEventListener('pointermove', pick);

    runtime.current = {
      renderer, scene, camera, controls, surfaces, axes, floor, grid,
      barsPool, voxelsPool, pointsPool, activePool: null, draw, motion, marks: [],
    };
    draw();

    return () => {
      alive = false;
      runtime.current = null;
      motion?.dispose();
      resized.disconnect();
      observer.disconnect();
      controls.dispose();
      c.removeEventListener('pointerup', pick);
      c.removeEventListener('pointermove', pick);
      c.removeEventListener('webglcontextlost', loss);
      disposeGroup(surfaces);
      disposeGroup(axes);
      floorGeo.dispose();
      floorMat.dispose();
      grid.geometry.dispose();
      (grid.material as THREE.Material).dispose();
      barGeo.dispose(); barMat.dispose();
      voxelGeo.dispose(); voxelMat.dispose();
      pointGeo.dispose(); pointMat.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      c.remove();
    };
  }, [onFailure]);

  useEffect(() => { runtime.current?.motion.set('paused', orbit.paused); }, [orbit.paused]);

  useEffect(() => {
    const r = runtime.current;
    if (!r) return;
    const isLight = document.documentElement.dataset.theme === 'light';
    const pal = scenePalette(isLight);

    disposeGroup(r.surfaces);
    r.barsPool.count = 0;
    r.voxelsPool.count = 0;
    r.pointsPool.count = 0;
    r.activePool = null;
    r.marks = plot.marks.slice(0, POOL_CAPACITY);

    const style = plot.style || 'points';
    const mapY = (rawY: number) => logScale ? Math.log1p(Math.max(0, rawY) * 2.5) / Math.log1p(5 * 2.5) * 5 : rawY;

    // 1. Purpose-built surface / terrain / price-area geometry
    let triangleCount = 0;
    if (style === 'terrain' && plot.terrain) {
      const built = buildTerrainMesh(plot.terrain, pal, 1);
      if (built) {
        r.surfaces.add(built.mesh, built.contours);
        triangleCount += (built.mesh.geometry.index?.count || 0) / 3;
      }
    } else if (style === 'curtain') {
      const wallBuilt = buildPriceAreaWall(r.marks, mapY, pal);
      if (wallBuilt) {
        r.surfaces.add(wallBuilt.wall, wallBuilt.crest, wallBuilt.baseline);
        triangleCount += (wallBuilt.wall.geometry.index?.count || 0) / 3;
      }
    } else {
      for (const surface of plot.surfaces) {
        const mesh = buildGradientSurface(surface, style, pal, 1);
        r.surfaces.add(mesh);
        triangleCount += surface.indices.length / 3;
      }
    }

    // 2. Crisp trajectory / contour rails (skip vertical drop-sticks on bar charts and raw curtain zig-zags)
    const segments = new Map<string, number[]>();
    if (style !== 'curtain') {
      for (const path of plot.lines) {
        if (style === 'bars' && path.points.length === 2 && path.points[0][0] === path.points[1][0] && path.points[0][2] === path.points[1][2]) {
          continue;
        }
        const pts = segments.get(path.color) || [];
        for (let i = 1; i < path.points.length; i++) {
          const a = path.points[i - 1], b = path.points[i];
          pts.push(a[0], mapY(a[1]), a[2], b[0], mapY(b[1]), b[2]);
        }
        segments.set(path.color, pts);
      }
    }
    for (const [col, positions] of segments) {
      if (!positions.length) continue;
      const g = new THREE.BufferGeometry();
      g.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
      r.surfaces.add(new THREE.LineSegments(g, new THREE.LineBasicMaterial({color: col, transparent: true, opacity: 0.85})));
    }

    // 3. Populate reusable GPU InstancedMesh pool (bars / signed return fins / voxels / inspection nodes)
    const count = r.marks.length;
    if (count > 0) {
      const dummy = new THREE.Object3D();
      const color = new THREE.Color();
      const isCurtain = style === 'curtain';
      const useBars = isCurtain || style === 'bars' || (style === 'terrain' && !plot.terrain);
      const targetPool = useBars ? r.barsPool : (voxels && style === 'points') ? r.voxelsPool : r.pointsPool;
      const barWidth = Math.max(0.11, Math.min(0.36, 9 / Math.max(12, count)));

      for (let i = 0; i < count; i++) {
        const m = r.marks[i];
        const y = mapY(m.y);
        if (isCurtain) {
          // Grounded 3D signed return fin bar extending from z=0 toward +Z (emerald) or -Z (crimson)
          const retMag = Math.abs(m.z);
          const finDepth = Math.max(0.14, retMag);
          const finHeight = Math.max(0.14, y);
          dummy.position.set(m.x, 0, m.z / 2);
          dummy.scale.set(barWidth * 0.78, finHeight, finDepth);
          const intensity = Math.min(1, retMag / 2.6);
          if (m.z >= 0) color.copy(pal.bidLow).lerp(pal.bidHigh, 0.35 + 0.65 * intensity);
          else color.copy(pal.askLow).lerp(pal.askHigh, 0.35 + 0.65 * intensity);
        } else if (useBars) {
          dummy.position.set(m.x, 0, m.z);
          dummy.scale.set(barWidth, Math.max(0.06, y), barWidth);
          color.set(m.color);
        } else {
          dummy.position.set(m.x, y, m.z);
          const s = style === 'terrain' ? 0.65 : 1;
          dummy.scale.set(s, s, s);
          color.set(m.color);
        }
        dummy.updateMatrix();
        targetPool.setMatrixAt(i, dummy.matrix);
        targetPool.setColorAt(i, color);
      }
      targetPool.count = count;
      targetPool.instanceMatrix.needsUpdate = true;
      if (targetPool.instanceColor) targetPool.instanceColor.needsUpdate = true;
      targetPool.computeBoundingSphere();
      r.activePool = targetPool;
    }

    // 4. Crisp 3D numerical axis labels & tick sprites
    populateAxes(r.axes, plot.ticks, plot.titles, pal);

    r.motion.set('empty', count + plot.lines.length + plot.surfaces.length === 0);
    r.renderer.domElement.dataset.samples = String(count);
    r.renderer.domElement.dataset.triangles = String(Math.round(triangleCount));

    // Auto-fit camera cleanly on first data load or model style switch
    if (count > 0 && (!fittedRef.current || lastStyleRef.current !== style)) {
      r.controls.target.set(0, 1.8, 0);
      r.camera.position.set(13.2, 9.2, 15.2);
      r.controls.update();
      fittedRef.current = true;
      lastStyleRef.current = style;
    }
    r.draw();
  }, [plot, voxels, logScale, themeTick]);

  const setCamera = (preset: 'perspective' | 'top' | 'front' | 'side') => {
    const r = runtime.current;
    if (!r) return;
    r.controls.target.set(0, 1.8, 0);
    if (preset === 'top') r.camera.position.set(0, 22, 0.01);
    else if (preset === 'front') r.camera.position.set(0, 3.6, 19.5);
    else if (preset === 'side') r.camera.position.set(19.5, 4.2, 0);
    else r.camera.position.set(13.2, 9.2, 15.2);
    r.controls.update();
    r.draw();
  };

  return (
    <section ref={fullscreen} className="gig-fullscreen-surface scene3d-stage" aria-label="3D quantitative scene">
      <div className="scene3d-hud" role="toolbar" aria-label="Camera controls">
        <button type="button" onClick={() => setCamera('perspective')} title="Reset 3D perspective">Fit</button>
        <button type="button" onClick={() => setCamera('top')} title="Top-down view">Top</button>
        <button type="button" onClick={() => setCamera('front')} title="Front elevation">Front</button>
        <button type="button" onClick={() => setCamera('side')} title="Side elevation">Side</button>
        <OrbitButton paused={orbit.paused} onToggle={orbit.toggle} />
        <FullscreenButton target={fullscreen} label="Fullscreen" onUnavailable={() => setInspection('Fullscreen unavailable.')} />
      </div>
      <div ref={host} className="advanced-research-canvas" />
      <div className="scene3d-inspect" role="status">{inspection}</div>
    </section>
  );
}
