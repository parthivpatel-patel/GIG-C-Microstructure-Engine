import {bindCameraMotion, OrbitButton, useOrbitPreference} from './OrbitMotion';
import type {CameraMotion} from './OrbitMotion';
import {useEffect, useRef, useState} from 'react';
import * as THREE from 'three';
import {OrbitControls} from 'three/examples/jsm/controls/OrbitControls.js';
import type {TerminalState} from './contracts';
import {chartRatio, price} from './format';
import {formatPrice, formatQuantity, linearTicks, sampleTimeTicks} from './axisFormat';
import {disposeGroup, populateAxes, scenePalette} from './scene3d';
import {DepthChart} from './DepthChart';

const BAR_POOL_CAPACITY = 1024;

type Inspection = {
  side: string;
  price_ticks: string;
  quantity: string;
  position: number;
  time: string;
  scale: string;
  quantity_scale: string;
};

export function Landscape({history, fallback = false}: {history: TerminalState[]; fallback?: boolean}) {
  const orbit = useOrbitPreference();
  const host = useRef<HTMLDivElement>(null);
  const runtime = useRef<{
    renderer: THREE.WebGLRenderer;
    scene: THREE.Scene;
    camera: THREE.PerspectiveCamera;
    controls: OrbitControls;
    axes: THREE.Group;
    barsPool: THREE.InstancedMesh;
    render: () => void;
    motion: CameraMotion;
    lookup: Inspection[];
  } | null>(null);
  const [unavailable, setUnavailable] = useState(false);
  const [twoD, setTwoD] = useState(fallback);
  const [windowSize, setWindowSize] = useState(24);
  const [depth, setDepth] = useState(10);
  const [hover, setHover] = useState<Inspection | null>(null);
  const [themeTick, setThemeTick] = useState(0);

  const frames = history.slice(-windowSize);
  const last = frames.at(-1);

  useEffect(() => { setTwoD(fallback); }, [fallback]);

  useEffect(() => {
    if (twoD || unavailable || !host.current) return;
    const container = host.current;
    let renderer: THREE.WebGLRenderer;
    try {
      renderer = new THREE.WebGLRenderer({antialias: true, powerPreference: 'low-power'});
      renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5));
      renderer.toneMapping = THREE.ACESFilmicToneMapping;
    } catch {
      setUnavailable(true);
      return;
    }

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(38, 1, 0.1, 120);
    camera.position.set(12.5, 8.8, 14.2);

    const controls = new OrbitControls(camera, renderer.domElement);
    controls.listenToKeyEvents(renderer.domElement);
    renderer.domElement.tabIndex = 0;
    controls.target.set(0, 1.6, 0);
    controls.enableDamping = false;
    controls.minDistance = 5;
    controls.maxDistance = 38;
    controls.maxPolarAngle = Math.PI * 0.495;
    controls.update();

    const isLight = document.documentElement.dataset.theme === 'light';
    const pal = scenePalette(isLight);
    scene.background = new THREE.Color(pal.bg);

    const floorGeo = new THREE.PlaneGeometry(15, 10.5);
    floorGeo.rotateX(-Math.PI / 2);
    const floorMat = new THREE.MeshStandardMaterial({color: pal.floor, roughness: 0.92, metalness: 0.05});
    const floor = new THREE.Mesh(floorGeo, floorMat);
    floor.position.y = -0.04;
    scene.add(floor);

    const grid = new THREE.GridHelper(15, 15, pal.gridMajor, pal.gridMinor);
    grid.position.y = -0.02;
    scene.add(grid);

    scene.add(new THREE.HemisphereLight(0xf8fafc, 0x1e293b, 1.65));
    const key = new THREE.DirectionalLight(0xffffff, 1.85);
    key.position.set(9, 16, 10);
    scene.add(key);

    const axes = new THREE.Group();
    scene.add(axes);

    const barGeo = new THREE.BoxGeometry(1, 1, 1);
    barGeo.translate(0, 0.5, 0);
    const barMat = new THREE.MeshStandardMaterial({roughness: 0.36, metalness: 0.14});
    const barsPool = new THREE.InstancedMesh(barGeo, barMat, BAR_POOL_CAPACITY);
    barsPool.count = 0;
    barsPool.frustumCulled = false;
    scene.add(barsPool);

    let alive = true;
    let motion: CameraMotion | null = null;
    const render = () => {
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
    motion = bindCameraMotion(container, renderer.domElement, controls, render, orbit.current.current);
    const onControlChange = () => { if (!motion?.stepping) render(); };
    controls.addEventListener('change', onControlChange);

    const onTheme = () => {
      const p = scenePalette(document.documentElement.dataset.theme === 'light');
      scene.background = new THREE.Color(p.bg);
      floorMat.color.setHex(p.floor);
      setThemeTick(v => v + 1);
      render();
    };
    const obs = new MutationObserver(onTheme);
    obs.observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});

    renderer.domElement.dataset.testid = 'landscape-canvas';
    renderer.domElement.setAttribute('aria-label', '3D Order Book Liquidity Landscape');
    container.appendChild(renderer.domElement);

    const resized = new ResizeObserver(() => {
      if (container.clientWidth && container.clientHeight) {
        renderer.setSize(container.clientWidth, container.clientHeight, false);
        camera.aspect = container.clientWidth / container.clientHeight;
        camera.updateProjectionMatrix();
        render();
      }
    });
    resized.observe(container);

    const loss = (e: Event) => { e.preventDefault(); setUnavailable(true); };
    renderer.domElement.addEventListener('webglcontextlost', loss);

    const ray = new THREE.Raycaster();
    const pointer = new THREE.Vector2();
    const pick = (e: PointerEvent) => {
      const rt = runtime.current;
      if (!rt || rt.barsPool.count === 0) return;
      const rect = renderer.domElement.getBoundingClientRect();
      pointer.set((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1);
      ray.setFromCamera(pointer, camera);
      const hit = ray.intersectObject(rt.barsPool)[0];
      if (hit?.instanceId !== undefined && rt.lookup[hit.instanceId]) {
        setHover(rt.lookup[hit.instanceId]);
      }
    };
    renderer.domElement.addEventListener('pointermove', pick);
    renderer.domElement.addEventListener('pointerup', pick);

    runtime.current = {renderer, scene, camera, controls, axes, barsPool, render, motion, lookup: []};
    render();

    return () => {
      alive = false;
      runtime.current = null;
      motion?.dispose();
      resized.disconnect();
      obs.disconnect();
      controls.dispose();
      renderer.domElement.removeEventListener('pointermove', pick);
      renderer.domElement.removeEventListener('pointerup', pick);
      renderer.domElement.removeEventListener('webglcontextlost', loss);
      disposeGroup(axes);
      floorGeo.dispose(); floorMat.dispose();
      grid.geometry.dispose(); (grid.material as THREE.Material).dispose();
      barGeo.dispose(); barMat.dispose();
      renderer.dispose();
      renderer.forceContextLoss();
      renderer.domElement.remove();
    };
  }, [twoD, unavailable]);

  useEffect(() => { runtime.current?.motion.set('paused', orbit.paused); }, [orbit.paused]);

  useEffect(() => {
    const rt = runtime.current;
    if (!rt) return;
    const pal = scenePalette(document.documentElement.dataset.theme === 'light');
    const levels = frames.flatMap(f => [...f.book.bids.slice(0, depth), ...f.book.asks.slice(0, depth)]);
    if (!levels.length) {
      rt.barsPool.count = 0;
      rt.lookup = [];
      rt.motion.set('empty', true);
      rt.render();
      return;
    }

    const allPrices = levels.map(l => BigInt(l.price_ticks));
    const minP = allPrices.reduce((a, b) => a < b ? a : b);
    const maxP = allPrices.reduce((a, b) => a > b ? a : b);
    const spanP = maxP - minP || 1n;
    const maxQ = levels.reduce((m, l) => BigInt(l.quantity) > m ? BigInt(l.quantity) : m, 1n);

    const dummy = new THREE.Object3D();
    const col = new THREE.Color();
    const lookup: Inspection[] = [];
    const barW = Math.max(0.14, Math.min(0.45, 9 / Math.max(12, depth * 2)));
    const barD = Math.max(0.16, Math.min(0.42, 7.2 / Math.max(4, frames.length)));

    let idx = 0;
    frames.forEach((f, fi) => {
      const z = frames.length === 1 ? 0 : (fi / (frames.length - 1)) * 7.6 - 3.8;
      for (const [sideName, rows] of [['bid', f.book.bids.slice(0, depth)], ['ask', f.book.asks.slice(0, depth)]] as const) {
        for (const lvl of rows) {
          if (idx >= BAR_POOL_CAPACITY) break;
          const x = chartRatio(BigInt(lvl.price_ticks) - minP, spanP) * 12 - 6;
          const hNorm = chartRatio(BigInt(lvl.quantity), maxQ);
          const h = Math.max(0.08, hNorm * 4.8);
          dummy.position.set(x, 0, z);
          dummy.scale.set(barW, h, barD);
          dummy.updateMatrix();
          rt.barsPool.setMatrixAt(idx, dummy.matrix);
          if (sideName === 'bid') col.copy(pal.bidLow).lerp(pal.bidHigh, 0.25 + 0.75 * hNorm);
          else col.copy(pal.askLow).lerp(pal.askHigh, 0.25 + 0.75 * hNorm);
          rt.barsPool.setColorAt(idx, col);
          lookup.push({
            side: sideName,
            price_ticks: lvl.price_ticks,
            quantity: lvl.quantity,
            position: f.position,
            time: f.source_timestamp_ns || f.replay_time_ns || 'UNAVAILABLE',
            scale: f.price_scale,
            quantity_scale: String(f.quantity_scale || '1'),
          });
          idx++;
        }
      }
    });

    rt.barsPool.count = idx;
    rt.barsPool.instanceMatrix.needsUpdate = true;
    if (rt.barsPool.instanceColor) rt.barsPool.instanceColor.needsUpdate = true;
    rt.barsPool.computeBoundingSphere();
    rt.lookup = lookup;

    const pScale = Number(last?.price_scale || '1') || 1;
    const qScale = Number(last?.quantity_scale || '1') || 1;
    const loNum = Number(minP) / pScale, hiNum = Number(maxP) / pScale, spNum = hiNum - loNum || 1;
    const maxQNum = Number(maxQ) / qScale;
    const timeSamples = frames.map((f, i) => ({ordinal: i, time: f.source_timestamp_ns || f.replay_time_ns || 'UNAVAILABLE'}));
    populateAxes(rt.axes, {
      x: linearTicks(loNum, hiNum, v => (v - loNum) / spNum * 12 - 6, (v, step) => formatPrice(v, step), 5),
      y: linearTicks(0, maxQNum, v => v / (maxQNum || 1) * 4.8, v => formatQuantity(v), 4),
      z: sampleTimeTicks(timeSamples, o => frames.length === 1 ? 0 : (o / (frames.length - 1)) * 7.6 - 3.8, 4),
    }, ['Price', 'Liquidity', 'Time'], pal);

    rt.motion.set('empty', false);
    rt.renderer.domElement.dataset.samples = String(idx);
    rt.render();
  }, [frames, depth, last, themeTick]);

  const setCamera = (preset: 'fit' | 'top' | 'front') => {
    const rt = runtime.current;
    if (!rt) return;
    rt.controls.target.set(0, 1.6, 0);
    if (preset === 'top') rt.camera.position.set(0, 21, 0.01);
    else if (preset === 'front') rt.camera.position.set(0, 3.4, 18.5);
    else rt.camera.position.set(12.5, 8.8, 14.2);
    rt.controls.update();
    rt.render();
  };

  if (twoD || unavailable) {
    return (
      <section className="panel landscape-panel" aria-label="Liquidity landscape">
        <header className="panel-header">
          <h2>Liquidity landscape <span className="tag">2D</span></h2>
          {!unavailable && <button type="button" onClick={() => setTwoD(false)}>3D Terrain</button>}
        </header>
        <div className="fallback-view" data-testid="landscape-fallback"><DepthChart state={last} /></div>
      </section>
    );
  }

  return (
    <section className="panel landscape-panel" aria-label="3D liquidity landscape">
      <header className="panel-header lab-header">
        <div className="lab-title-group">
          <h2>Liquidity Terrain</h2>
          <span className="lab-pill symbol">{last?.instrument || 'BOOK'}</span>
          <span className="lab-pill muted">{frames.length} frames</span>
        </div>
        <div className="tool-group">
          <label className="tool-select compact">
            <span>Window</span>
            <select value={windowSize} onChange={e => setWindowSize(Number(e.target.value))}>
              {[12, 24, 48].map(n => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <label className="tool-select compact">
            <span>Depth</span>
            <select value={depth} onChange={e => setDepth(Number(e.target.value))}>
              {[5, 10, 20].map(n => <option key={n} value={n}>Top {n}</option>)}
            </select>
          </label>
          <button type="button" onClick={() => setTwoD(true)}>2D</button>
        </div>
      </header>
      <div className="panel-content">
        <div className="scene3d-stage">
          <div className="scene3d-hud" role="toolbar" aria-label="Terrain camera">
            <button type="button" onClick={() => setCamera('fit')}>Fit</button>
            <button type="button" onClick={() => setCamera('top')}>Top</button>
            <button type="button" onClick={() => setCamera('front')}>Front</button>
            <OrbitButton paused={orbit.paused} onToggle={orbit.toggle} />
          </div>
          <div ref={host} className="advanced-research-canvas" />
          <div className="scene3d-inspect" role="status">
            {hover
              ? `${hover.side.toUpperCase()} · Price ${price(hover.price_ticks, hover.scale)} · Size ${price(hover.quantity, hover.quantity_scale)} · Frame #${hover.position}`
              : 'Hover or click any liquidity bar to inspect exact price & size.'}
          </div>
        </div>
      </div>
    </section>
  );
}
