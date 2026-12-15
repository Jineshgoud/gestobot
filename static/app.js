/* ── GestoBot V2 — app.js ────────────────────────────────────────────────── */
/* Plan #2 (Astra): upright STL assembly + procedural hand + proper framing.  */
/* Measured CAD bounds (2026-11-23): assembly is 55×57×191 mm with the long   */
/* axis on Z (base at -Z, arm tip at +Z). rotateX(-π/2) stands it upright.    */
'use strict';

// ── Boot sequence (real events drive the OKs; tap or 5s failsafe dismisses) ──
const bootDone = new Set();
function hideBoot() {
    const ov = document.getElementById('boot-overlay');
    if (!ov || ov.classList.contains('boot-done')) return;
    ov.classList.add('boot-done');
    setTimeout(() => { ov.style.display = 'none'; }, 700);
}
function bootStep(n, ok = true) {
    const el = document.getElementById(`boot-l${n}`);
    if (el) { el.textContent = ok ? 'OK' : 'ERR'; el.classList.add(ok ? 'ok' : 'err'); }
    bootDone.add(n);
    // Let the user actually SEE all four OKs before the overlay fades.
    if (bootDone.size >= 4) setTimeout(hideBoot, 900);
}
window.__bootStep = bootStep;
setTimeout(hideBoot, 5000); // failsafe: never trap the user behind the overlay
document.getElementById('boot-overlay')?.addEventListener('click', hideBoot);

// ── Fullscreen 3D (presentation moment) ──────────────────────────────────────
window.__toggleFullscreen = () => {
    const el = document.getElementById('tab-render');
    if (!el) return;
    if (!document.fullscreenElement) {
        (el.requestFullscreen || el.webkitRequestFullscreen)?.call(el);
    } else {
        document.exitFullscreen?.();
    }
};

// ── Clock ─────────────────────────────────────────────────────────────────────
const clockEl = document.getElementById('clock');
const uptimeEl = document.getElementById('uptime');
setInterval(() => { if (clockEl) clockEl.textContent = new Date().toTimeString().slice(0, 8); }, 1000);
if (clockEl) clockEl.textContent = new Date().toTimeString().slice(0, 8);

// ── DOM helpers ────────────────────────────────────────────────────────────────
function setText(id, v) { const e = document.getElementById(id); if (e) e.innerHTML = v; }
function setBar(id, p) { const e = document.getElementById(id); if (e) e.style.width = `${Math.min(100, Math.max(0, p))}%`; }

const seen = new Set();
function appendLogs(lines) {
    const termEl = document.getElementById('terminal-logs');
    if (!termEl) return;
    for (const l of lines) {
        if (seen.has(l)) continue; seen.add(l);
        const s = document.createElement('span');
        s.innerHTML = `<span style="color:#0de050">&gt;</span> ${l}<br>`;
        termEl.appendChild(s);
    }
    while (termEl.children.length > 90) termEl.removeChild(termEl.firstChild);
    termEl.scrollTop = termEl.scrollHeight;
}
function logLine(msg) { appendLogs([msg]); }
window.__termLog = logLine; // camera.js logs to the terminal through this

// ── Init Three.js after DOM layout ────────────────────────────────────────────
window.addEventListener('DOMContentLoaded', () => setTimeout(initThree, 200));

function initThree() {
    const container = document.getElementById('3d-container');
    if (!container) return;

    // The 3D tab + container measured ~800px wide inside a ~1390px panel
    // (root cause never isolated — the HTML/CSS check out clean). Force them
    // to the center panel's full width so the canvas can't end up narrow.
    // Re-applied on every resize.
    function forceFullWidth() {
        const panel = document.querySelector('.center-panel');
        const tabEl = document.getElementById('tab-render');
        if (!panel || !tabEl) return;
        const pw = panel.clientWidth;
        if (pw > 0) {
            tabEl.style.width = pw + 'px';
            container.style.width = pw + 'px';
        }
    }
    forceFullWidth();

    const W = container.offsetWidth || 800;
    const H = container.offsetHeight || 500;
    logLine(`Canvas: ${W}×${H}px`);

    // ── Renderer (Astra #2: sRGB + ACES, no more washout) ─────────────────────
    const renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 1.5)); // tablet perf
    renderer.setSize(W, H);
    renderer.setClearColor(0x05090d, 1);
    renderer.outputEncoding = THREE.sRGBEncoding;          // r134 API
    renderer.toneMapping = THREE.ACESFilmicToneMapping;
    renderer.toneMappingExposure = 1.0;
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(38, W / H, 0.5, 3000);
    camera.position.set(150, 200, 400);

    const controls = new THREE.OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.dampingFactor = 0.06;
    controls.target.set(0, 80, 0);

    // Reset View restores the post-load camera (set once STLs + hand are framed).
    let defaultView = null;
    window.__resetView = () => {
        if (!defaultView) return;
        camera.position.copy(defaultView.pos);
        controls.target.copy(defaultView.tgt);
        controls.update();
    };

    // ── Lights (Astra #2: restrained, warm key + cool rim) ────────────────────
    scene.add(new THREE.AmbientLight(0xffffff, 0.45));
    const keyL = new THREE.DirectionalLight(0xfff2df, 1.5);
    keyL.position.set(200, 350, 300); scene.add(keyL);
    const rimL = new THREE.PointLight(0x72bdff, 0.65, 2500);
    rimL.position.set(-200, 180, -150); scene.add(rimL);
    const fillL = new THREE.PointLight(0xd5ffe8, 0.35, 2500);
    fillL.position.set(120, 60, 220); scene.add(fillL);

    // ── Grid + ground plane (Astra #2: dim grid, arm is the subject) ──────────
    const grid = new THREE.GridHelper(600, 24, 0x173029, 0x0b1915);
    grid.material.transparent = true;
    grid.material.opacity = 0.28;
    grid.material.depthWrite = false;
    scene.add(grid);
    const ground = new THREE.Mesh(
        new THREE.CircleGeometry(350, 48),
        // Unlit: lights can't wash it out — it stays exactly this dark.
        new THREE.MeshBasicMaterial({ color: 0x04080a })
    );
    ground.rotation.x = -Math.PI / 2;
    ground.position.y = -0.5;
    scene.add(ground);

    // Glow ring marking the arm's stage — subtle, unlit
    const stageRing = new THREE.Mesh(
        new THREE.RingGeometry(40, 44, 48),
        new THREE.MeshBasicMaterial({ color: 0x22ff88, transparent: true, opacity: 0.25, side: THREE.DoubleSide })
    );
    stageRing.rotation.x = -Math.PI / 2;
    stageRing.position.y = 0.1;
    scene.add(stageRing);

    // ── Material factory (Astra #2: matte, low emissive) ──────────────────────
    function armMat(c) {
        return new THREE.MeshStandardMaterial({
            color: c, metalness: 0.25, roughness: 0.58,
            emissive: 0x06351b, emissiveIntensity: 0.10,
        });
    }

    // ═══════════════════════════════════════════════════════════════════════════
    // ── PIVOT GROUP — all STLs in one group, pivot at center ─────────────────
    // CAD long axis is Z (base at -Z, arm tip at +Z); rotateX(-π/2) stands
    // the assembly upright so +Z becomes +Y. Applied to EVERY geometry —
    // the axis is a property of the assembly, not of any single part.
    // ═══════════════════════════════════════════════════════════════════════════
    const armGroup = new THREE.Group();
    scene.add(armGroup);

    // Only the arm rod is loaded as an STL now. The STL base parts (cage
    // pedestal, wheel, finger, pin, motor mount) read as clutter at demo
    // scale, and the wheel hung below the pedestal through the floor. They
    // are replaced by a clean procedural pedestal (see buildArmSegments).
    const PARTS = [
        { file: 'arm.stl', mat: armMat(0x28a865) },
    ];

    // ── Servo state (declared before the loader: the load callback needs it) ──
    const servoTarget = { base: 90, shoulder: 90, elbow: 90, wrist: 90, gripper: 90 };
    const servoCurrent = { ...servoTarget };
    const LERP = 0.15;
    let baseYPos = 0;

    // ── Per-finger curl from the tablet camera (build 5) ─────────────────────
    // camera.js pushes live curls through window.__setFingerCurl; when the
    // camera is off or the data goes stale (>1s), updateHand falls back to
    // the gripper value for every finger (DEMO mode keeps working).
    const fingerCurlTarget = [0, 0, 0, 0, 0];  // [thumb, index, middle, ring, pinky]
    const fingerCurlCurrent = [0, 0, 0, 0, 0];
    const FINGER_LERP = 0.3;
    let lastFingerUpdate = 0;
    let handRootRef = null;

    // ── Procedural hand v2 (bigger, 3-segment fingers, natural curl) ─────────
    // v1 read as a fork: thin parallel bars, flat-on to the camera. v2 is
    // chunkier, fingers have fingertips, the open pose keeps a natural curl,
    // and the whole hand is angled so the palm never faces the camera flat.
    const fingerJoints = [];   // [{ knuckle, distal, tip }] × 4
    const thumbJoints = { root: null, distal: null };
    let palmIndicator = null;

    function buildHand(parent, localTopY) {
        const handRoot = new THREE.Group();
        handRoot.position.set(0, localTopY - 2, 0);
        // Angle the hand: palm 20° off flat-on, fingertips leaning to camera.
        handRoot.rotation.y = -0.35;
        handRoot.rotation.x = 0.08;
        parent.add(handRoot);

        const palmMat = new THREE.MeshStandardMaterial({ color: 0x526475, metalness: 0.35, roughness: 0.5 });
        const fingerMat = new THREE.MeshStandardMaterial({ color: 0xc2d3dc, metalness: 0.2, roughness: 0.55 });

        // Wrist: cylinder r7 h12, center (0,6,0)
        const wrist = new THREE.Mesh(new THREE.CylinderGeometry(7, 7, 12, 8), palmMat);
        wrist.position.set(0, 6, 0);
        handRoot.add(wrist);

        // Palm: box 36×28×12, center (0,24,0)
        const palm = new THREE.Mesh(new THREE.BoxGeometry(36, 28, 12), palmMat);
        palm.position.set(0, 24, 0);
        handRoot.add(palm);

        // Knuckle bar across the finger roots — breaks up the plain-box palm.
        const knuckleBar = new THREE.Mesh(new THREE.BoxGeometry(36, 6, 13), palmMat);
        knuckleBar.position.set(0, 38, 0);
        handRoot.add(knuckleBar);

        // Palm indicator: green when open, orange when closed
        palmIndicator = new THREE.Mesh(
            new THREE.BoxGeometry(7, 5, 2),
            new THREE.MeshStandardMaterial({ color: 0x22ff88, emissive: 0x22ff88, emissiveIntensity: 0.8 })
        );
        palmIndicator.position.set(0, 24, 6.5);
        handRoot.add(palmIndicator);

        // Four fingers: roots x = [-13.5, -4.5, 4.5, 13.5], y = 38.
        // Three segments each (20 + 16 + 12), chunky 9×10 — fingertips and
        // thickness are what make fingers read as fingers, not fork tines.
        const proxGeo = new THREE.BoxGeometry(9, 20, 10);
        const distGeo = new THREE.BoxGeometry(9, 16, 10);
        const tipGeo = new THREE.BoxGeometry(8, 12, 9);
        [-13.5, -4.5, 4.5, 13.5].forEach(x => {
            const knuckle = new THREE.Group();
            knuckle.position.set(x, 38, 0);
            const prox = new THREE.Mesh(proxGeo, fingerMat);
            prox.position.y = 10;
            knuckle.add(prox);
            const distal = new THREE.Group();
            distal.position.y = 20;
            const dist = new THREE.Mesh(distGeo, fingerMat);
            dist.position.y = 8;
            distal.add(dist);
            const tip = new THREE.Group();
            tip.position.y = 16;
            const tipMesh = new THREE.Mesh(tipGeo, fingerMat);
            tipMesh.position.y = 6;
            tip.add(tipMesh);
            distal.add(tip);
            knuckle.add(distal);
            handRoot.add(knuckle);
            fingerJoints.push({ knuckle, distal, tip });
        });

        // Thumb: rooted (-20, 16, 2), two segments 8×16×8 and 7×13×7
        const thumbRoot = new THREE.Group();
        thumbRoot.position.set(-20, 16, 2);
        const tProx = new THREE.Mesh(new THREE.BoxGeometry(8, 16, 8), fingerMat);
        tProx.position.y = 8;
        thumbRoot.add(tProx);
        const tDist = new THREE.Group();
        tDist.position.y = 16;
        const tDistMesh = new THREE.Mesh(new THREE.BoxGeometry(7, 13, 7), fingerMat);
        tDistMesh.position.y = 6.5;
        tDist.add(tDistMesh);
        thumbRoot.add(tDist);
        handRoot.add(thumbRoot);
        thumbJoints.root = thumbRoot;
        thumbJoints.distal = tDist;

        return handRoot;
    }

    // ── Procedural pedestal + arm segments + articulating elbow ─────────────
    // Only arm.stl is loaded now — the STL base parts read as clutter at
    // demo scale, and the wheel hung below the pedestal through the floor.
    // They are replaced by a clean procedural pedestal: plate + tapered
    // column + shoulder housing. The elbow is a real pivot: forearm + hand
    // hang from elbowGroup and bend with the elbow servo. (Local coords: the
    // rod's center is the origin; the rod spans -rodTop..+rodTop.)
    const ELBOW_Y = 30;
    let elbowGroup = null;
    function buildArmSegments(rodTop) {
        const jointMat = new THREE.MeshStandardMaterial({ color: 0x475569, metalness: 0.35, roughness: 0.5 });
        const segMat = new THREE.MeshStandardMaterial({ color: 0x28a865, metalness: 0.25, roughness: 0.58 });
        const rodBottom = -rodTop;

        // Pedestal base plate: cylinder r30→32, h8, center (0, rodBottom-33.5, 0)
        const plate = new THREE.Mesh(new THREE.CylinderGeometry(30, 32, 8, 24), jointMat);
        plate.position.set(0, rodBottom - 33.5, 0);
        armGroup.add(plate);

        // Pedestal column: tapered r16→r20, h30, center (0, rodBottom-15, 0)
        const column = new THREE.Mesh(new THREE.CylinderGeometry(16, 20, 30, 24), jointMat);
        column.position.set(0, rodBottom - 15, 0);
        armGroup.add(column);

        // Accent ring hugging the column top — emissive green, low key
        const ring = new THREE.Mesh(
            new THREE.TorusGeometry(16.5, 1, 8, 32),
            new THREE.MeshStandardMaterial({ color: 0x22ff88, emissive: 0x22ff88, emissiveIntensity: 0.7 })
        );
        ring.rotation.x = Math.PI / 2;
        ring.position.set(0, rodBottom - 2, 0);
        armGroup.add(ring);

        // Shoulder housing: sphere r14 at (0, rodBottom+1.5, 0)
        const shoulder = new THREE.Mesh(new THREE.SphereGeometry(14, 16, 12), jointMat);
        shoulder.position.set(0, rodBottom + 1.5, 0);
        armGroup.add(shoulder);

        // Upper arm sleeve: cylinder r8.5, h(2*rodTop-5), center (0,0,0) —
        // swallows the thin STL rod so the arm reads as an arm
        const upper = new THREE.Mesh(new THREE.CylinderGeometry(8.5, 9.5, 2 * rodTop - 5, 12), segMat);
        armGroup.add(upper);

        // Elbow pivot group at (0, ELBOW_Y, 0) — forearm + hand hang from it.
        elbowGroup = new THREE.Group();
        elbowGroup.position.set(0, ELBOW_Y, 0);
        armGroup.add(elbowGroup);

        // Elbow joint: sphere r10 at the pivot
        const elbow = new THREE.Mesh(new THREE.SphereGeometry(10, 16, 12), jointMat);
        elbowGroup.add(elbow);

        // Forearm: cylinder r7 h26, center (0,12,0) rel. pivot
        const fore = new THREE.Mesh(new THREE.CylinderGeometry(7, 8, 26, 12), segMat);
        fore.position.set(0, 12, 0);
        elbowGroup.add(fore);
    }

    // Gripper mapping v2: 90° = open hand with a natural curl, 0° = fist.
    // The closed curl is deliberately partial (73°/72°/60°) — fingers folded
    // fully flat disappear into the palm and the fist reads as a plain block.
    function updateHand(gripperAngle) {
        if (!fingerJoints.length) return;
        const u = THREE.MathUtils.clamp(gripperAngle / 90, 0, 1); // 1 = open
        const c = 1 - u;                                           // 1 = closed
        // Per-finger curls when the camera is live; otherwise every finger
        // follows the gripper (DEMO mode / camera off).
        const live = performance.now() - lastFingerUpdate < 1000;
        const curls = live ? fingerCurlCurrent : [c, c, c, c, c];
        const spread = [8, 3, -3, -8];
        fingerJoints.forEach((j, i) => {
            const ci = curls[i + 1];  // index..pinky
            const ui = 1 - ci;
            j.knuckle.rotation.x = THREE.MathUtils.degToRad(18 + 55 * ci);
            j.distal.rotation.x = THREE.MathUtils.degToRad(12 + 60 * ci);
            j.tip.rotation.x = THREE.MathUtils.degToRad(10 + 50 * ci);
            j.knuckle.rotation.z = THREE.MathUtils.degToRad(spread[i] * ui);
        });
        const ct = curls[0];  // thumb
        thumbJoints.root.rotation.z = THREE.MathUtils.degToRad(-45 + 65 * ct);
        thumbJoints.root.rotation.x = THREE.MathUtils.degToRad(10 + 45 * ct);
        thumbJoints.distal.rotation.x = THREE.MathUtils.degToRad(10 + 65 * ct);
        if (palmIndicator) {
            const closed = gripperAngle < 45;
            palmIndicator.material.color.setHex(closed ? 0xff8833 : 0x22ff88);
            palmIndicator.material.emissive.setHex(closed ? 0xff8833 : 0x22ff88);
        }
    }

    // ── Camera fit (Astra #2 §4): fit the whole arm + hand to the panel ──────
    let modelReady = false;
    let lastFitAspect = 0;
    function fitArmView() {
        if (!modelReady) return;
        // Fit in the open-hand pose, then restore the real servo pose.
        updateHand(90);
        armGroup.updateWorldMatrix(true, true);
        const box = new THREE.Box3().setFromObject(armGroup);
        const target = box.getCenter(new THREE.Vector3());
        const dir = new THREE.Vector3(0.45, 0.12, 1).normalize(); // camera side (+Z = palm front)
        const forward = dir.clone().negate();
        const right = new THREE.Vector3().crossVectors(forward, new THREE.Vector3(0, 1, 0)).normalize();
        const upCam = new THREE.Vector3().crossVectors(right, forward).normalize();
        let halfW = 0, halfH = 0, halfDepth = 0;
        const corners = [
            new THREE.Vector3(box.min.x, box.min.y, box.min.z),
            new THREE.Vector3(box.min.x, box.min.y, box.max.z),
            new THREE.Vector3(box.min.x, box.max.y, box.min.z),
            new THREE.Vector3(box.min.x, box.max.y, box.max.z),
            new THREE.Vector3(box.max.x, box.min.y, box.min.z),
            new THREE.Vector3(box.max.x, box.min.y, box.max.z),
            new THREE.Vector3(box.max.x, box.max.y, box.min.z),
            new THREE.Vector3(box.max.x, box.max.y, box.max.z),
        ];
        corners.forEach(p => {
            const d = p.clone().sub(target);
            halfW = Math.max(halfW, Math.abs(d.dot(right)));
            halfH = Math.max(halfH, Math.abs(d.dot(upCam)));
            halfDepth = Math.max(halfDepth, Math.abs(d.dot(dir)));
        });
        const tanV = Math.tan(THREE.MathUtils.degToRad(38) / 2);
        const aspect = camera.aspect;
        const distance = 1.18 * Math.max(halfH / tanV, halfW / (tanV * aspect)) + halfDepth;
        camera.position.copy(target).addScaledVector(dir, distance);
        controls.target.copy(target);
        controls.minDistance = distance * 0.55;
        controls.maxDistance = distance * 2.5;
        controls.update();
        lastFitAspect = aspect;
        defaultView = { pos: camera.position.clone(), tgt: controls.target.clone() };
        updateHand(servoCurrent.gripper); // restore real pose
    }

    const stlLoader = new THREE.STLLoader();
    let loaded = 0;

    PARTS.forEach(cfg => {
        stlLoader.load(`/static/models/${cfg.file}`, geo => {
            // Stand the assembly upright: CAD long axis is Z, scene is Y-up.
            geo.rotateX(-Math.PI / 2);
            geo.computeVertexNormals();

            const mesh = new THREE.Mesh(geo, cfg.mat);
            armGroup.add(mesh);

            // Subtle edge lines (Astra #2: nearly invisible, not a glow frame)
            const edges = new THREE.EdgesGeometry(geo, 20);
            const wire = new THREE.LineSegments(edges,
                new THREE.LineBasicMaterial({ color: 0x163329, transparent: true, opacity: 0.12 }));
            armGroup.add(wire);

            loaded++;
            logLine(`STL: ${cfg.file} [${loaded}/${PARTS.length}]`);

            if (loaded === PARTS.length) {
                // ── Arm STL loaded: recenter pivot ────────────────────────────
                const box = new THREE.Box3().setFromObject(armGroup);
                const center = box.getCenter(new THREE.Vector3());
                const size = box.getSize(new THREE.Vector3());

                // Shift all children so that the group's origin is at the
                // rod's center — this makes rotation look natural
                armGroup.children.forEach(child => {
                    child.position.sub(center);
                });
                // Keep the group at the origin while building; the pedestal
                // and hand are placed relative to the rod, then the whole
                // assembly is grounded by its full bounds below.
                armGroup.position.set(0, 0, 0);

                logLine(`Arm STL OK — ${size.x.toFixed(0)}×${size.y.toFixed(0)}×${size.z.toFixed(0)} mm`);
                bootStep(1);

                // Procedural pedestal + arm segments + hand (hand hangs from
                // the elbow pivot, so it bends with the forearm)
                buildArmSegments(size.y / 2);
                handRootRef = buildHand(elbowGroup, size.y / 2 + 20 - ELBOW_Y);

                // Ground the full assembly: lowest point sits at y = 0
                const fullBox = new THREE.Box3().setFromObject(armGroup);
                baseYPos = -fullBox.min.y;
                armGroup.position.y = baseYPos;

                modelReady = true;
                bootStep(2);
                logLine('3D arm + pedestal + hand ready');

                // Frame the completed model
                fitArmView();
            }
        }, undefined, () => { logLine(`ERR loading: ${cfg.file}`); bootStep(1, false); });
    });

    function applyServos() {
        for (const k of Object.keys(servoCurrent))
            servoCurrent[k] += (servoTarget[k] - servoCurrent[k]) * LERP;

        // BASE → Y rotation (turntable swivel) — the main visible motion
        armGroup.rotation.y = (servoCurrent.base - 90) * Math.PI / 180;

        // SHOULDER → vertical bob (up/down), NOT tilting.
        // Clamped to never sink below the ground plane (the STL finger part
        // used to poke through the floor at full down-bob).
        const shoulderBob = (servoCurrent.shoulder - 90) * 0.15;
        armGroup.position.y = Math.max(baseYPos, baseYPos + shoulderBob);

        // ELBOW → forearm + hand bend at the elbow pivot. Clamped so the
        // forearm can never swing through the upper arm.
        if (elbowGroup) {
            const bend = THREE.MathUtils.clamp((90 - servoCurrent.elbow) * 1.5, -25, 45);
            elbowGroup.rotation.x = THREE.MathUtils.degToRad(bend);
        }

        // No X or Z rotation on the group — prevents ugly whole-model tilting

        // Fingers: ease toward the camera's per-finger curl targets.
        for (let i = 0; i < 5; i++)
            fingerCurlCurrent[i] += (fingerCurlTarget[i] - fingerCurlCurrent[i]) * FINGER_LERP;

        // WRIST → hand twist around the forearm axis (build 5: was fixed at 90).
        if (handRootRef)
            handRootRef.rotation.y = -0.35 + THREE.MathUtils.degToRad((servoCurrent.wrist - 90) * 0.9);

        // GRIPPER → procedural hand opens/closes (Astra #2 §3)
        updateHand(servoCurrent.gripper);
    }

    // ── Particles ─────────────────────────────────────────────────────────────
    const N = 200;
    const pArr = new Float32Array(N * 3);
    for (let i = 0; i < N; i++) {
        pArr[i * 3] = (Math.random() - 0.5) * 1000;
        pArr[i * 3 + 1] = Math.random() * 600;
        pArr[i * 3 + 2] = (Math.random() - 0.5) * 1000;
    }
    const pGeo = new THREE.BufferGeometry();
    pGeo.setAttribute('position', new THREE.BufferAttribute(pArr, 3));
    scene.add(new THREE.Points(pGeo, new THREE.PointsMaterial({
        color: 0x00ff77, size: 2.2, transparent: true, opacity: 0.4
    })));

    // ── Resize ────────────────────────────────────────────────────────────────
    function onResize() {
        forceFullWidth();
        const w = container.offsetWidth, h = container.offsetHeight;
        if (!w || !h) return;
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        renderer.setSize(w, h);
        // Refit only when the aspect genuinely changed (e.g. tab switch or
        // tablet rotation) — never fight the user's manual orbit.
        if (modelReady && Math.abs(camera.aspect - lastFitAspect) > 0.08) {
            fitArmView();
        }
    }
    window.addEventListener('resize', onResize);
    new ResizeObserver(() => setTimeout(onResize, 50)).observe(container);
    // Layout can settle after init (fonts, window sizing) — re-measure once
    // the page is fully loaded and again shortly after.
    window.addEventListener('load', () => { onResize(); setTimeout(onResize, 800); });

    // ── Render loop ───────────────────────────────────────────────────────────
    let frameCount = 0;
    function animate() {
        requestAnimationFrame(animate);
        controls.update();
        applyServos();

        // Bulletproof resize: if the container's size ever drifts from the
        // renderer's (late layout, window resize the observer missed), fix it.
        // Compare in CSS pixels (buffer px = CSS px × pixelRatio).
        if ((frameCount++ & 31) === 0) {
            const cw = container.clientWidth, ch = container.clientHeight;
            const rw = renderer.domElement.width / renderer.getPixelRatio();
            const rh = renderer.domElement.height / renderer.getPixelRatio();
            if (cw && ch && (Math.abs(cw - rw) > 1 || Math.abs(ch - rh) > 1)) {
                onResize();
            }
        }

        // Particles drift up
        const pa = pGeo.attributes.position.array;
        for (let i = 0; i < N; i++) {
            pa[i * 3 + 1] += 0.12;
            if (pa[i * 3 + 1] > 600) pa[i * 3 + 1] = 0;
        }
        pGeo.attributes.position.needsUpdate = true;
        renderer.render(scene, camera);
    }
    animate();
    logLine('Render loop active — servo data drives arm rotation');

    // ── WebSocket (wss on https, auto-reconnect) ──────────────────────────────
    const wsProto = location.protocol === 'https:' ? 'wss:' : 'ws:';
    let ws = null;
    let wsRetry = 0;
    // Camera module pushes its servo solution up through this hook.
    window.__sendWs = (obj) => {
        if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify(obj));
    };
    // Camera module pushes per-finger curls through this hook (build 5).
    window.__setFingerCurl = (curls) => {
        if (!curls || curls.length !== 5) return;
        for (let i = 0; i < 5; i++)
            fingerCurlTarget[i] = THREE.MathUtils.clamp(curls[i], 0, 1);
        lastFingerUpdate = performance.now();
    };
    function setWsBadge(live) {
        const badge = document.getElementById('ws-badge');
        if (badge) {
            badge.textContent = live ? '⬤ LIVE' : '⬤ RECONNECTING…';
            badge.style.color = live ? 'var(--text)' : 'var(--accent2)';
        }
    }
    // Stale telemetry: socket open but no data for 3s → NO DATA badge.
    let lastTelemetry = 0;
    setInterval(() => {
        if (ws && ws.readyState === WebSocket.OPEN && lastTelemetry
            && Date.now() - lastTelemetry > 3000) {
            const badge = document.getElementById('ws-badge');
            if (badge) {
                badge.textContent = '⬤ NO DATA';
                badge.style.color = 'var(--accent2)';
            }
        }
    }, 1000);
    function connectWs() {
        ws = new WebSocket(`${wsProto}//${location.host}/ws/telemetry`);
        ws.onopen = () => { wsRetry = 0; logLine('WS CONNECTED'); setWsBadge(true); bootStep(3); };
        ws.onclose = () => {
            logLine('WS CLOSED — retrying…'); setWsBadge(false);
            wsRetry = Math.min(wsRetry + 1, 10);
            setTimeout(connectWs, Math.min(1000 * wsRetry, 5000));
        };
        ws.onerror = () => logLine('WS ERROR');
        ws.onmessage = ({ data }) => {
        const d = JSON.parse(data);
        lastTelemetry = Date.now();
        if (!bootDone.has(4)) bootStep(4); // first telemetry = gesture engine live

        if (d.uptime && uptimeEl) uptimeEl.textContent = d.uptime;

        if (d.mpu6050) {
            setText('pitch-val', `${d.mpu6050.pitch.toFixed(1)}°`);
            setText('roll-val', `${d.mpu6050.roll.toFixed(1)}°`);
            setText('yaw-val', `${d.mpu6050.yaw.toFixed(1)}°`);
        }

        // ★ SERVO DATA DIRECTLY DRIVES THE 3D ARM ★
        if (d.servos) {
            servoTarget.base = d.servos.base;
            servoTarget.shoulder = d.servos.shoulder;
            servoTarget.elbow = d.servos.elbow;
            servoTarget.wrist = d.servos.wrist;
            servoTarget.gripper = d.servos.gripper;

            const s = d.servos;
            setText('servo-vals', `&lt;${s.base},${s.shoulder},${s.elbow},${s.wrist},${s.gripper}&gt;`);
            setText('pos-target', `[ ${s.base}, ${s.shoulder}, ${s.elbow} ]`);
        }

        if (d.system) {
            setBar('cpu-bar', Math.round(d.system.cpu));
            setText('cpu-val', `${Math.round(d.system.cpu)}%`);
            setBar('ram-bar', Math.round(d.system.ram / 16 * 100));
            setText('ram-val', `${d.system.ram.toFixed(1)}GB`);
            setText('ping-val', `${d.system.ping}ms`);
        }

        if (d.logs) appendLogs(d.logs);
        if (typeof window.updateTabsFromWs === 'function') window.updateTabsFromWs(d);
        };
    }
    connectWs();
}
