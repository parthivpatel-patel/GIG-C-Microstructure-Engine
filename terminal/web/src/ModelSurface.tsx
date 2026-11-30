import {FullscreenButton} from './FullscreenButton';
import { bindCameraMotion, OrbitButton, useOrbitPreference } from './OrbitMotion';
import type { CameraMotion } from './OrbitMotion';
import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { garchGrid } from './modelSurface';
export default function ModelSurface() {
    const orbit = useOrbitPreference();
    const [omega, setOmega] = useState('.000001'), [alpha, setAlpha] = useState('.08'), [beta, setBeta] = useState('.9'), [parameters, setParameters] = useState([.000001, .08, .9]), [error, setError] = useState(''), [fallback, setFallback] = useState(false), [retry, setRetry] = useState(0), [inspect, setInspect] = useState('Select the modeled surface for grid values.'), [paused, setPaused] = useState(false);
    const fullscreen = useRef<HTMLElement>(null);
    const host = useRef<HTMLDivElement>(null), runtime = useRef<{
        camera: THREE.PerspectiveCamera;
        controls: OrbitControls;
        motion: CameraMotion;
        draw: () => void;
    } | null>(null);
    const grid = garchGrid(...parameters as [
        number,
        number,
        number
    ]), points = grid.flat();
    useEffect(() => {
        if (fallback || !host.current)
            return;
        const el = host.current;
        let renderer: THREE.WebGLRenderer;
        try {
            renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'low-power' });
            renderer.setPixelRatio(Math.min(devicePixelRatio, 1.25));
        }
        catch {
            setFallback(true);
            return;
        }
        const scene = new THREE.Scene();
        scene.background = new THREE.Color('#101722');
        const camera = new THREE.PerspectiveCamera(45, 1, .1, 100);
        camera.position.set(12, 14, -15);
        const controls = new OrbitControls(camera, renderer.domElement);
        controls.target.set(0, 2, 0);
        controls.enableDamping = false;
        controls.listenToKeyEvents(renderer.domElement);
        const rows = garchGrid(...parameters as [
            number,
            number,
            number
        ]), all = rows.flat(), max = Math.max(...all.map(p => p.variance)) || 1;
        const geometry = new THREE.BufferGeometry(), indices: number[] = [];
        geometry.setAttribute('position', new THREE.Float32BufferAttribute(all.flatMap(p => [p.shock * 50, p.variance / max * 5, p.priorVariance * 250 - 5]), 3));
        for (let i = 0; i < 20; i++)
            for (let j = 0; j < 20; j++) {
                const a = i * 21 + j, b = a + 21;
                indices.push(a, b, a + 1, a + 1, b, b + 1);
            }
        geometry.setIndex(indices);
        geometry.computeVertexNormals();
        const material = new THREE.MeshStandardMaterial({ color: '#5b9ecf', side: THREE.DoubleSide, roughness: .7, metalness: .05 }), mesh = new THREE.Mesh(geometry, material);
        scene.add(mesh);
        const floor = new THREE.GridHelper(12, 12, '#637083', '#2b3746');
        scene.add(floor);
        scene.add(new THREE.HemisphereLight(0xffffff, 0x263443, 2));
        const lamp = new THREE.DirectionalLight(0xffffff, 2);
        lamp.position.set(5, 10, 5);
        scene.add(lamp);
        el.appendChild(renderer.domElement);
        renderer.domElement.tabIndex = 0;
        renderer.domElement.setAttribute('role', 'img');
        renderer.domElement.setAttribute('aria-label', 'Modeled GARCH one-step variance:shock return x,conditional variance y,prior variance z;not observed data');
        renderer.domElement.dataset.testid = 'research-model-surface';
        let lost = false;
        const draw = () => { if (!lost && document.visibilityState === 'visible') {
            renderer.render(scene, camera);
            renderer.domElement.dataset.camera = camera.position.toArray().join(',');
            renderer.domElement.dataset.renderCount = String(Number(renderer.domElement.dataset.renderCount || 0) + 1);
        } };
        const motion = bindCameraMotion(el, renderer.domElement, controls, draw, orbit.current.current);
        motion.set('empty', all.length === 0);
        runtime.current = { camera, controls, draw, motion };
        const changed = () => { if (!motion.stepping)
            draw(); };
        controls.addEventListener('change', changed);
        const theme = () => { scene.background = new THREE.Color(getComputedStyle(document.documentElement).getPropertyValue('--atlas-bg').trim() || '#101722'); draw(); };
        const themeObserver = new MutationObserver(theme);
        themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        theme();
        const resize = new ResizeObserver(() => { if (el.clientWidth && el.clientHeight) {
            renderer.setSize(el.clientWidth, el.clientHeight, false);
            camera.aspect = el.clientWidth / el.clientHeight;
            camera.updateProjectionMatrix();
            draw();
        } });
        resize.observe(el);
        const loss = (e: Event) => { e.preventDefault(); lost = true; setFallback(true); };
        renderer.domElement.addEventListener('webglcontextlost', loss);
        const pick = (e: PointerEvent) => { const b = el.getBoundingClientRect(), ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2((e.clientX - b.left) / b.width * 2 - 1, -(e.clientY - b.top) / b.height * 2 + 1), camera); const hit = ray.intersectObject(mesh)[0]; if (hit?.face) {
            const p = all[hit.face.a];
            setInspect(`Modeled grid vertex:shock ${p.shock};prior variance ${p.priorVariance};conditional variance ${p.variance}. Approximate binary64 calculation.`);
        } };
        renderer.domElement.addEventListener('pointerdown', pick);
        controls.update();
        draw();
        return () => { lost = true; motion.dispose(); themeObserver.disconnect(); runtime.current = null; resize.disconnect(); controls.dispose(); renderer.domElement.removeEventListener('pointerdown', pick); renderer.domElement.removeEventListener('webglcontextlost', loss); geometry.dispose(); material.dispose(); floor.geometry.dispose(); (floor.material as THREE.Material).dispose(); renderer.dispose(); renderer.forceContextLoss(); renderer.domElement.remove(); };
    }, [parameters, fallback, retry]);
    useEffect(() => { runtime.current?.motion.set('paused', orbit.paused); }, [orbit.paused]);
    const camera = (top: boolean) => { const r = runtime.current; if (!r)
        return; r.camera.position.set(...(top ? [0, 20, .01] : [12, 14, -15]) as [
        number,
        number,
        number
    ]); r.controls.update(); r.draw(); };
    return <section ref={fullscreen} className="panel research-surface gig-fullscreen-surface" aria-label="Research surface explorer"><header className="panel-header"><div><span className="eyebrow">MODELED / NOT OBSERVED OR CALIBRATED</span><h2>Conditional variance laboratory</h2></div></header><div className="panel-content"><p>Explore the one-step GARCH equation across a declared shock/variance grid. This is a mathematical response surface,not measured volatility,an option IV surface,or a forecast fitted to a company.</p><form className="inline-controls" onSubmit={e => { e.preventDefault(); try {
        if ([omega, alpha, beta].some(v => !v.trim()))
            throw Error('All declared parameters are required');
        garchGrid(Number(omega), Number(alpha), Number(beta));
        setError('');
        setParameters([Number(omega), Number(alpha), Number(beta)]);
    }
    catch (e) {
        setError((e as Error).message);
    } }}><label>ω / variance intercept<input aria-label="Model omega" value={omega} maxLength={20} onChange={e => setOmega(e.target.value)}/></label><label>α / shock weight<input aria-label="Model alpha" value={alpha} maxLength={20} onChange={e => setAlpha(e.target.value)}/></label><label>β / variance weight<input aria-label="Model beta" value={beta} maxLength={20} onChange={e => setBeta(e.target.value)}/></label><button disabled={paused}>Apply declared model</button></form>{error && <p role="alert">{error}</p>}<div className="inline-controls"><OrbitButton paused={orbit.paused} onToggle={orbit.toggle} disabled={fallback}/><button onClick={() => setPaused(!paused)}>{paused ? 'Resume model edits' : 'Pause model edits'}</button><button disabled={fallback} onClick={() => camera(false)}>Reset model camera</button><button disabled={fallback} onClick={() => camera(true)}>Top model camera</button><FullscreenButton target={fullscreen} label="Fullscreen model" disabled={fallback} onUnavailable={()=>setInspect('Fullscreen unavailable. The embedded view is available.')} /></div>{fallback ? <div><p role="status">WebGL unavailable. Exact declared grid remains available below.</p><button onClick={() => { setFallback(false); setRetry(n => n + 1); }}>Retry model 3D</button></div> : <div ref={host} className="atlas-analysis-canvas"/>}<p role="status">{inspect}</p><p>Axes:x shock −0.10→0.10;z prior variance0→0.04;y conditional variance0→{Math.max(...points.map(p => p.variance))}. Geometry is linearly normalized for display. Triangle mesh interpolates the declared model grid for display;no observed-source attribution.</p><details><summary>Model formula,grid and 2D alternative</summary><p>v(next)=ω+α·shock²+β·v(prior). Units are squared fractional returns per declared step. Nonnegative parameters and α+β&lt;1 are required for this stationary toy profile. No parameter estimation,annualization,measurement timestamp or confidence claim.</p><div className="atlas-table-scroll" tabIndex={0}><table><caption>Declared modeled variance grid · 441 vertices</caption><thead><tr><th>Shock</th><th>Prior variance</th><th>Conditional variance</th></tr></thead><tbody>{points.map((p, i) => <tr key={i}><td>{p.shock}</td><td>{p.priorVariance}</td><td>{p.variance}</td></tr>)}</tbody></table></div></details></div></section>;
}
