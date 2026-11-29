import {FullscreenButton} from './FullscreenButton';
import { bindCameraMotion, OrbitButton, useOrbitPreference } from './OrbitMotion';
import type { CameraMotion } from './OrbitMotion';
import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { captureOffset } from './marketPlot';
import { researchPoints, researchBounds } from './marketGeometry';
import type { GeometryMode } from './marketGeometry';
import type { Observation } from './LiveMarket';
export default function QuoteCloud({ rows, symbols: subscribedSymbols, initialMode = 'quotes' }: {
    rows: Observation[];
    symbols: string[];
    initialMode?: GeometryMode;
}) {
    const orbit = useOrbitPreference();
    const fullscreen = useRef<HTMLElement>(null);
    const host = useRef<HTMLDivElement>(null), rt = useRef<{
        renderer: THREE.WebGLRenderer;
        scene: THREE.Scene;
        camera: THREE.PerspectiveCamera;
        controls: OrbitControls;
        mesh: THREE.InstancedMesh;
        motion: CameraMotion;
        render: () => void;
    } | null>(null), [frozen, setFrozen] = useState<{
        rows: Observation[];
        symbols: string[];
    } | null>(null), [palette, setPalette] = useState('standard'), [failed, setFailed] = useState(false), [inspect, setInspect] = useState('Select a point for its actual source observation.'), geometryKey = useRef(''), lookup = useRef<{
        row: Observation;
        side: string;
        price: string;
        size: string;
    }[]>([]);
    const [mode, setMode] = useState<GeometryMode>(initialMode), [heightScale, setHeightScale] = useState(1);
    const displayed = frozen?.rows || rows, symbols = frozen?.symbols || subscribedSymbols;
    const points = researchPoints(displayed, symbols, mode), range = points.length ? [Math.min(...points.map(p => p.value)), Math.max(...points.map(p => p.value))] : null;
    useEffect(() => {
        if (failed || !host.current)
            return;
        const el = host.current;
        let renderer: THREE.WebGLRenderer;
        try {
            renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'low-power' });
            renderer.setPixelRatio(Math.min(devicePixelRatio, 1.25));
        }
        catch {
            setFailed(true);
            return;
        }
        const scene = new THREE.Scene();
        scene.background = new THREE.Color('#101722');
        const camera = new THREE.PerspectiveCamera(45, 1, .1, 100);
        camera.position.set(13, 11, 18);
        const controls = new OrbitControls(camera, renderer.domElement);
        controls.enableDamping = false;
        controls.listenToKeyEvents(renderer.domElement);
        controls.target.set(0, 2, 0);
        controls.minDistance = 6;
        controls.maxDistance = 40;
        controls.update();
        const mesh = new THREE.InstancedMesh(new THREE.SphereGeometry(.09, 8, 6), new THREE.MeshStandardMaterial({ roughness: .65, metalness: .05 }), 512);
        mesh.count = 0;
        mesh.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
        scene.add(mesh);
        scene.add(new THREE.HemisphereLight(0xffffff, 0x263243, 2));
        const light = new THREE.DirectionalLight(0xffffff, 2);
        light.position.set(6, 12, 8);
        scene.add(light);
        const grid = new THREE.GridHelper(20, 20, '#475569', '#243041');
        scene.add(grid);
        el.appendChild(renderer.domElement);
        renderer.domElement.setAttribute('aria-label', 'Retained Level 1 observations:horizontal capture order,vertical normalized price,separate symbol lanes');
        renderer.domElement.tabIndex = 0;
        renderer.domElement.setAttribute('role', 'img');
        let lost = false;
        const contextLost = (event: Event) => { event.preventDefault(); lost = true; setFailed(true); };
        renderer.domElement.addEventListener('webglcontextlost', contextLost);
        const render = () => { if (lost || document.visibilityState !== 'visible')
            return; const started = performance.now(); renderer.render(scene, camera); renderer.domElement.dataset.renderCount = String(Number(renderer.domElement.dataset.renderCount || 0) + 1); renderer.domElement.dataset.camera = camera.position.toArray().join(','); renderer.domElement.dataset.renderMilliseconds = String(performance.now() - started); renderer.domElement.dataset.geometries = String(renderer.info.memory.geometries); renderer.domElement.dataset.drawCalls = String(renderer.info.render.calls); };
        const motion = bindCameraMotion(el, renderer.domElement, controls, render, orbit.current.current);
        const changed = () => { if (!motion.stepping)
            render(); };
        controls.addEventListener('change', changed);
        const resize = new ResizeObserver(() => { const w = el.clientWidth, h = el.clientHeight; if (w && h) {
            renderer.setSize(w, h, false);
            camera.aspect = w / h;
            camera.updateProjectionMatrix();
            render();
        } });
        resize.observe(el);
        const click = (e: PointerEvent) => { const b = el.getBoundingClientRect(), ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2((e.clientX - b.left) / b.width * 2 - 1, -(e.clientY - b.top) / b.height * 2 + 1), camera); const hit = ray.intersectObject(mesh)[0], v = hit?.instanceId !== undefined ? lookup.current[hit.instanceId] : null; setInspect(v ? `${v.row.symbol} ${v.side} ${v.price} × ${v.size} · ${v.row.timestamp} · ${v.row.state} · receipt ${v.row.receipt_index}` : 'No source observation selected'); };
        renderer.domElement.addEventListener('pointerdown', click);
        const theme = () => { scene.background = new THREE.Color(getComputedStyle(document.documentElement).getPropertyValue('--atlas-bg').trim() || '#101722'); render(); };
        const themeObserver = new MutationObserver(theme);
        themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        theme();
        rt.current = { renderer, scene, camera, controls, mesh, render, motion };
        render();
        return () => { lost = true; rt.current = null; geometryKey.current = ''; motion.dispose(); themeObserver.disconnect(); resize.disconnect(); controls.dispose(); renderer.domElement.removeEventListener('pointerdown', click); renderer.domElement.removeEventListener('webglcontextlost', contextLost); mesh.geometry.dispose(); (mesh.material as THREE.Material).dispose(); grid.geometry.dispose(); (grid.material as THREE.Material).dispose(); renderer.dispose(); renderer.forceContextLoss(); renderer.domElement.remove(); };
    }, [failed]);
    useEffect(() => { rt.current?.motion.set('paused', orbit.paused); }, [orbit.paused]);
    useEffect(() => {
        const r = rt.current;
        if (!r)
            return;
        lookup.current = [];
        const points = researchPoints(displayed, symbols, mode), key = JSON.stringify([symbols, palette, mode, heightScale, points.map(p => [p.row.receipt_index, p.row.generation, p.value])]), changed = geometryKey.current !== key;
        geometryKey.current = key;
        const dummy = new THREE.Object3D(), color = new THREE.Color();
        const bounds = researchBounds(points, mode === 'quotes');
        let n = 0;
        for (const point of points) {
            if (n >= 512)
                break;
            const [lo, hi] = bounds.get(mode === 'quotes' ? point.lane : -1)!;
            const vertical = hi === lo ? 2.5 : (point.value - lo) / (hi - lo) * 5;
            dummy.position.set(captureOffset(point.row.receipt_index, displayed[0].receipt_index, displayed.at(-1)!.receipt_index) * 16 - 8, vertical * heightScale + .2, point.lane * 4 - 6);
            dummy.updateMatrix();
            if (changed)
                r.mesh.setMatrixAt(n, dummy.matrix);
            color.set(point.side === 'bid' ? '#35cdb0' : point.side === 'ask' ? (palette === 'accessible' ? '#ffb454' : '#f27b89') : ['#6daaff', '#e6b86a', '#b69cff', '#35cdb0'][point.lane]);
            if (changed)
                r.mesh.setColorAt(n, color);
            lookup.current.push({ ...point, side: `${point.side} · ${point.measure}=${point.value}` });
            n++;
        }
        r.motion.set('empty', n === 0);
        if (changed) {
            r.mesh.count = n;
            r.mesh.instanceMatrix.needsUpdate = true;
            if (r.mesh.instanceColor)
                r.mesh.instanceColor.needsUpdate = true;
            r.mesh.computeBoundingSphere();
            r.renderer.domElement.dataset.geometryUpdates = String(Number(r.renderer.domElement.dataset.geometryUpdates || 0) + 1);
            r.renderer.domElement.setAttribute('aria-label', `Retained Level 1 ${mode}:capture order x,${mode === 'quotes' ? 'per-symbol source price' : 'shared derived measure'} y,symbol lanes z;discrete retained observations`);
            r.render();
        }
    }, [displayed, symbols, palette, mode, heightScale, failed]);
    const camera = (preset: string) => { const r = rt.current; if (!r)
        return; r.camera.position.set(...(preset === 'top' ? [0, 24, .01] : preset === 'front' ? [0, 5, 24] : [13, 11, 18]) as [
        number,
        number,
        number
    ]); r.controls.target.set(0, 2, 0); r.controls.update(); r.render(); };
    return <section ref={fullscreen} className="quote-cloud gig-fullscreen-surface" aria-label={`Level 1 observation cloud ${symbols.join(', ')}`}><h3>{symbols.join(', ')} · Level 1 observation cloud · no depth inference</h3><div className="inline-controls"><OrbitButton paused={orbit.paused} onToggle={orbit.toggle} disabled={failed}/><label>Research geometry<select aria-label={`Research geometry ${symbols.join(", ")}`} value={mode} onChange={e => setMode(e.target.value as GeometryMode)}><option value="quotes">Quote evolution / source prices</option><option value="comparison">Coordinated midprice change / basis points</option><option value="volatility">Rolling 8-return variation / not annualized</option><option value="trades">Trade activity / log source size</option></select></label><label>Vertical scale<select value={heightScale} onChange={e => setHeightScale(Number(e.target.value))}><option value={1}>1×</option><option value={1.5}>1.5×</option><option value={2}>2×</option></select></label><button onClick={() => setFrozen(frozen ? null : { rows: rows.map(r => ({ ...r, state: 'PAUSED' })), symbols: [...subscribedSymbols] })}>{frozen ? 'Resume this chart' : 'Pause this chart'}</button><label>Quote palette<select value={palette} onChange={e => setPalette(e.target.value)}><option value="standard">Standard</option><option value="accessible">Teal / amber</option></select></label>{['overview', 'top', 'front'].map(p => <button key={p} disabled={failed} onClick={() => camera(p)}>{p} camera</button>)}<FullscreenButton target={fullscreen} label="Fullscreen quote cloud" disabled={failed} onUnavailable={()=>setInspect('Fullscreen unavailable. The embedded view is available.')} /></div>{failed ? <div><p role="status">WebGL unavailable;the accessible quote cards and 2D traces remain available.</p><button onClick={() => setFailed(false)}>Retry Level 1 3D</button></div> : <div ref={host} className="atlas-analysis-canvas"/>}<p role="status">{inspect}</p>{frozen && <p>Paused panel retains its original symbol scope and source window;current subscriptions may differ.</p>}<p>Capture order · {mode === 'quotes' ? 'per-symbol normalized source price' : 'shared vertical scale across symbols'} · {points.length} discrete points · {range ? `${range[0].toPrecision(5)} → ${range[1].toPrecision(5)}` : 'insufficient eligible observations'} · no depth inference.</p><p className="panel-note">{mode === 'volatility' ? 'Requires 9 retained ordered positive midquotes per symbol. Event-sampled eight-return log variation,not clock-time or annualized risk;arrival rates differ.' : mode === 'comparison' ? 'Shared basis-point change from each stock’s first retained valid midpoint. Baselines may have different source times;not a synchronized investment return.' : mode === 'trades' ? 'Vertical axis is log(1+source trade size),not price. Unreconciled source prints do not form a corrected complete tape.' : 'Bid/ask are separate observed quotes;their prices are independently scaled by symbol.'} No interpolation or extrapolation between discrete observations. Values outside finite display range are omitted;source observations and exact backend metrics remain available.</p><details><summary>Axes,source and camera details</summary><p>Symbol lanes:{symbols.join(' → ')}. Horizontal=shared global capture order;vertical=selected source/derived measure;quote prices use per-symbol ranges,comparison/variation/trades use a shared range;lane=symbol. Equal point sizes;size shown on selection. Bid teal,ask coral (amber in alternate palette),trade blue. Drag/pinch camera;bounded camera orbit,no synthetic tick interpolation. Independent camera and palette per symbol;no fabricated depth. Reduced-motion preferences disable automatic camera orbit.</p></details></section>;
}
