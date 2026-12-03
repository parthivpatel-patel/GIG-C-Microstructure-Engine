import {FullscreenButton} from './FullscreenButton';
import { bindCameraMotion, OrbitButton } from './OrbitMotion';
import type { CameraMotion } from './OrbitMotion';
import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import type { Plot, Mark } from './research3d';
function dispose(group: THREE.Group) { for (const o of [...group.children]) {
    const m = o as THREE.Mesh;
    m.geometry?.dispose();
    if (Array.isArray(m.material))
        m.material.forEach(v => v.dispose());
    else
        m.material?.dispose();
    group.remove(o);
} }
/** One bounded renderer per open laboratory;bounded camera-only motion;no provider side effects. */
export default function ResearchScene({ plot, voxels, onFailure, orbitPaused, onOrbitToggle }: {
    plot: Plot;
    voxels: boolean;
    onFailure: () => void;
    orbitPaused: boolean;
    onOrbitToggle: () => void;
}) {
    const pausedRef = useRef(orbitPaused);
    pausedRef.current = orbitPaused;
    const fittedRef = useRef(false);
    const orbit = {paused:orbitPaused,current:pausedRef,toggle:onOrbitToggle};
    const fullscreen = useRef<HTMLElement>(null);
    const host = useRef<HTMLDivElement>(null), runtime = useRef<{
        renderer: THREE.WebGLRenderer;
        scene: THREE.Scene;
        camera: THREE.PerspectiveCamera;
        controls: OrbitControls;
        data: THREE.Group;
        draw: () => void;
        motion: CameraMotion;
        marks: Mark[];
        mesh: THREE.InstancedMesh | null;
    } | null>(null), [inspection, setInspection] = useState('Hover or click a sample to inspect exact values.');
    useEffect(() => {
        if (!host.current)
            return;
        const el = host.current;
        let renderer: THREE.WebGLRenderer;
        try {
            renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'low-power' });
            renderer.setPixelRatio(Math.min(devicePixelRatio, 1.25));
        }
        catch {
            onFailure();
            return;
        }
        const scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera(42, 1, .1, 100);
        camera.position.set(13, 10, 16);
        const controls = new OrbitControls(camera, renderer.domElement);
        controls.target.set(0, 2, 0);
        controls.minDistance = 5;
        controls.maxDistance = 40;
        controls.enableDamping = false;
        controls.listenToKeyEvents(renderer.domElement);
        controls.update();
        const data = new THREE.Group();
        scene.add(data);
        const grid = new THREE.GridHelper(16, 16, 0x566781, 0x2c3b50);
        grid.position.y = -.1;
        scene.add(grid);
        scene.add(new THREE.HemisphereLight(0xffffff, 0x35445e, 2.2));
        const light = new THREE.DirectionalLight(0xffffff, 2.3);
        light.position.set(8, 14, 6);
        scene.add(light);
        const axes = new THREE.AxesHelper(3);
        axes.position.set(-7, 0, -5);
        scene.add(axes);
        let alive = true;
        let motion: CameraMotion | null = null;
        const draw = () => { if (!alive || document.visibilityState !== 'visible')
            return; const t = performance.now(); renderer.render(scene, camera); const c = renderer.domElement; c.dataset.renderCount = String(Number(c.dataset.renderCount || 0) + 1); c.dataset.renderMs = String(performance.now() - t); c.dataset.drawCalls = String(renderer.info.render.calls); c.dataset.geometries = String(renderer.info.memory.geometries); c.dataset.camera = camera.position.toArray().join(','); };
        motion = bindCameraMotion(el, renderer.domElement, controls, draw, orbit.current.current);
        const changed = () => { if (!motion?.stepping)
            draw(); };
        controls.addEventListener('change', changed);
        const theme = () => { scene.background = new THREE.Color(document.documentElement.dataset.theme === 'light' ? '#e9f0f7' : '#0e1622'); draw(); }, observer = new MutationObserver(theme);
        observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] });
        theme();
        const c = renderer.domElement;
        c.tabIndex = 0;
        c.setAttribute('role', 'img');
        c.setAttribute('aria-label', 'Advanced research geometry. Drag to rotate,pinch or wheel to zoom,right-drag to pan;arrow keys pan. Exact values in table.');
        c.dataset.testid = 'advanced-research-canvas';
        el.append(c);
        const resized = new ResizeObserver(() => { if (el.clientWidth && el.clientHeight) {
            renderer.setSize(el.clientWidth, el.clientHeight, false);
            camera.aspect = el.clientWidth / el.clientHeight;
            camera.updateProjectionMatrix();
            draw();
        } });
        resized.observe(el);
        const loss = (e: Event) => { e.preventDefault(); onFailure(); };
        c.addEventListener('webglcontextlost', loss);
        const pick = (e: PointerEvent) => { const r = runtime.current; if (!r?.mesh)
            return; const rect = c.getBoundingClientRect(), ray = new THREE.Raycaster(); ray.setFromCamera(new THREE.Vector2((e.clientX - rect.left) / rect.width * 2 - 1, -(e.clientY - rect.top) / rect.height * 2 + 1), camera); const hit = ray.intersectObject(r.mesh)[0]; if (hit?.instanceId !== undefined)
            setInspection(r.marks[hit.instanceId]?.label || 'Sample unavailable'); };
        c.addEventListener('pointerup', pick);
        c.addEventListener('pointermove', pick);
        runtime.current = { renderer, scene, camera, controls, data, draw, motion, marks: [], mesh: null };
        draw();
        return () => { alive = false; runtime.current = null; motion?.dispose(); resized.disconnect(); observer.disconnect(); controls.dispose(); c.removeEventListener('pointerup', pick); c.removeEventListener('pointermove', pick); c.removeEventListener('webglcontextlost', loss); dispose(data); grid.geometry.dispose(); (grid.material as THREE.Material).dispose(); axes.geometry.dispose(); (axes.material as THREE.Material).dispose(); renderer.dispose(); renderer.forceContextLoss(); c.remove(); };
    }, [onFailure]);
    useEffect(() => { runtime.current?.motion.set('paused', orbit.paused); }, [orbit.paused]);
    useEffect(() => {
        const r = runtime.current;
        if (!r)
            return;
        dispose(r.data);
        setInspection('Select a sample or use the accessible data table for exact values.');
        r.marks = plot.marks;
        if (plot.marks.length) {
            const mesh = new THREE.InstancedMesh(voxels ? new THREE.BoxGeometry(.18, .18, .18) : new THREE.SphereGeometry(.075, 8, 6), new THREE.MeshStandardMaterial({ roughness: .65, metalness: .08 }), plot.marks.length), dummy = new THREE.Object3D(), color = new THREE.Color();
            for (const [i, m] of plot.marks.entries()) {
                dummy.position.set(m.x, m.y, m.z);
                dummy.updateMatrix();
                mesh.setMatrixAt(i, dummy.matrix);
                mesh.setColorAt(i, color.set(m.color));
            }
            mesh.instanceMatrix.needsUpdate = true;
            mesh.computeBoundingSphere();
            r.mesh = mesh;
            r.data.add(mesh);
        }
        else
            r.mesh = null;
        const segments = new Map<string, number[]>();
        for (const path of plot.lines) {
            const points = segments.get(path.color) || [];
            for (let i = 1; i < path.points.length; i++)
                points.push(...path.points[i - 1], ...path.points[i]);
            segments.set(path.color, points);
        }
        for (const [color, positions] of segments) {
            const g = new THREE.BufferGeometry();
            g.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
            r.data.add(new THREE.LineSegments(g, new THREE.LineBasicMaterial({ color, transparent: true, opacity: .7 })));
        }
        for (const surface of plot.surfaces) {
            const g = new THREE.BufferGeometry();
            g.setAttribute('position', new THREE.Float32BufferAttribute(surface.vertices, 3));
            g.setIndex(surface.indices);
            g.computeVertexNormals();
            r.data.add(new THREE.Mesh(g, new THREE.MeshStandardMaterial({ color: surface.color, side: THREE.DoubleSide, transparent: true, opacity: .48, roughness: .65, depthWrite: false })));
        }
        r.motion.set('empty', plot.marks.length + plot.lines.length + plot.surfaces.length === 0);
        r.renderer.domElement.dataset.samples = String(plot.marks.length);
        r.renderer.domElement.dataset.triangles = String(plot.surfaces.reduce((n, s) => n + s.indices.length / 3, 0));
        if (plot.marks.length > 0 && !fittedRef.current) {
            const box = new THREE.Box3().setFromObject(r.data);
            if (!box.isEmpty()) {
                const center = box.getCenter(new THREE.Vector3());
                const size = box.getSize(new THREE.Vector3());
                const radius = Math.max(4, size.length() * 0.65);
                r.controls.target.copy(center);
                r.camera.position.set(center.x + radius * 1.15, center.y + radius * 0.85, center.z + radius * 1.35);
                r.controls.update();
                fittedRef.current = true;
            }
        }
        r.draw();
    }, [plot, voxels]);
    const camera = (preset: string) => {
        const r = runtime.current;
        if (!r) return;
        const box = new THREE.Box3().setFromObject(r.data);
        const center = box.isEmpty() ? new THREE.Vector3(0, 2, 0) : box.getCenter(new THREE.Vector3());
        const size = box.isEmpty() ? new THREE.Vector3(10, 5, 10) : box.getSize(new THREE.Vector3());
        const radius = Math.max(5, size.length() * 0.7);
        if (preset === 'top') r.camera.position.set(center.x, center.y + radius * 2.1, center.z + 0.01);
        else if (preset === 'front') r.camera.position.set(center.x, center.y + radius * 0.35, center.z + radius * 2.1);
        else r.camera.position.set(center.x + radius * 1.15, center.y + radius * 0.85, center.z + radius * 1.35);
        r.controls.target.copy(center);
        r.controls.update();
        r.draw();
    };
    return <section ref={fullscreen} className="gig-fullscreen-surface" aria-label="Research camera and scene"><div className="research-camera-controls"><OrbitButton paused={orbit.paused} onToggle={orbit.toggle}/><button onClick={() => camera('perspective')}>Fit view</button><button onClick={() => camera('top')}>Top</button><button onClick={() => camera('front')}>Front</button><FullscreenButton target={fullscreen} label="Fullscreen" onUnavailable={()=>setInspection('Fullscreen unavailable.')} /></div><div ref={host} className="advanced-research-canvas"/><p className="research-inspection" role="status">{inspection}</p></section>;
}
