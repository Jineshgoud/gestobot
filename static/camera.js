/* ── GestoBot V2 — camera.js — Browser-side hand tracking (tablet camera) ──
 * Runs MediaPipe HandLandmarker in the browser (WASM, vendored locally),
 * computes the same servo mapping as the Python webcam bridge, and pushes
 * the servo solution up to the server over the existing WebSocket so the
 * 3D arm, kinematics and telemetry all follow the tablet's camera.
 * No hand (or camera off) → just stop sending; the server falls back to
 * DEMO mode after 1s of stale client data.
 *
 * v8 — camera-first start: getUserMedia is requested BEFORE the model
 * loads, so the permission prompt appears instantly and the video preview
 * is already showing while the 7.8MB model + WASM warm up. The model is
 * also preloaded in the background shortly after page load. A big status
 * line (not just the small pill) shows LOADING / WAITING FOR PERMISSION /
 * TRACKING / DENIED / ERROR with a RETRY button on failure.
 */
'use strict';

import { FilesetResolver, HandLandmarker } from "/static/vendor/mediapipe/vision_bundle.js";

const MODEL_URL = "/static/models/hand_landmarker.task";
const WASM_URL = "/static/vendor/mediapipe/wasm";
const SEND_EVERY_MS = 66;   // ~15 Hz up to the server
const FINGER_TIPS = [8, 12, 16, 20];   // index, middle, ring, pinky tips
const FINGER_PIPS = [6, 10, 14, 18];   // matching PIP joints
const FINGER_MCPS = [5, 9, 13, 17];    // matching MCP joints (fist predicate reference)
// MediaPipe hand connections for the landmark overlay (21 landmarks).
const HAND_CONNECTIONS = [
    [0,1],[1,2],[2,3],[3,4],[0,5],[5,6],[6,7],[7,8],
    [5,9],[9,10],[10,11],[11,12],[9,13],[13,14],[14,15],[15,16],
    [13,17],[17,18],[18,19],[19,20],[0,17],
];

let landmarker = null;
let modelPromise = null;   // shared in-flight load — preload + tap never double-load
let modelFailed = null;    // last model error, so retry can surface it
let stream = null;
let running = false;
let starting = false;      // guard against double-taps while starting
let rafId = 0;
let lastVideoTime = -1;
let lastSend = 0;
let frames = 0;
let fpsTimer = performance.now();
let fps = 0;
let prevX = null, prevY = null, prevT = 0;
let fistBuffer = [];  // 3-frame debounce for the gripper (mirrors Python's 2/3 majority)

// Build 5 — smoothness + fingers + wrist. Raw landmarks jitter frame to
// frame, so every output goes through an EMA (same idea as the Python
// bridge's EMA filter). Detection is gated to ~20 Hz: the tablet's CPU
// can't usefully run it faster, and a steady cadence feels smoother.
const DETECT_EVERY_MS = 50;
const EMA = 0.35;
let lastDetect = 0;
const sm = { base: 90, shoulder: 90, elbow: 90, wrist: 90, gripper: 90,
             curls: [0, 0, 0, 0, 0] };

const btn = document.getElementById('cam-btn');
const btnMini = document.getElementById('cam-btn-mini');
const pill = document.getElementById('cam-status');
const statusLine = document.getElementById('cam-status-line');
const statusText = document.getElementById('cam-status-text');
const statusDot = document.getElementById('cam-dot');
const retryBtn = document.getElementById('cam-retry');
const video = document.getElementById('local-cam');
const overlay = document.getElementById('local-cam-overlay');
const backendImg = document.getElementById('backend-feed');
const dotCam = document.getElementById('dot-cam');

function setPill(text, cls) {
    if (!pill) return;
    pill.textContent = text;
    pill.className = 'cam-pill' + (cls ? ' ' + cls : '');
}

/* Big, obvious camera status line: text + colored dot + retry button.
 * state: off | waiting | loading | tracking | denied | error */
function setCamStatus(state, text) {
    setPill(text, state === 'tracking' ? 'live'
        : (state === 'waiting' || state === 'loading') ? 'busy'
        : (state === 'denied' || state === 'error') ? 'err' : '');
    if (statusText) statusText.textContent = text;
    if (statusLine) statusLine.className = 'cam-status-line st-' + state;
    if (statusDot) statusDot.className = 'cam-dot d-' + state;
    if (dotCam) dotCam.className = 'dot ' + (
        state === 'tracking' ? 'dot-live'
        : (state === 'waiting' || state === 'loading') ? 'dot-busy'
        : (state === 'denied' || state === 'error') ? 'dot-err' : 'dot-off');
    if (retryBtn) retryBtn.hidden = !(state === 'denied' || state === 'error');
}

function log(msg) {
    if (typeof window.__termLog === 'function') window.__termLog(msg);
    else console.log('[camera]', msg);
}

function fingerExtended(lm, tip, pip, mcp) {
    // Exact copy of the Python bridge predicate (gesture_recognizer.py):
    // tip-to-MCP distance must exceed PIP-to-MCP distance by 30%.
    const mx = lm[mcp].x, my = lm[mcp].y;
    const dTip = Math.hypot(lm[tip].x - mx, lm[tip].y - my);
    const dPip = Math.hypot(lm[pip].x - mx, lm[pip].y - my);
    return dTip > dPip * 1.3;
}
function thumbExtended(lm) {
    // Python: thumb tip (4) farther from wrist than IP (3), by 15%.
    const w = lm[0];
    const dTip = Math.hypot(lm[4].x - w.x, lm[4].y - w.y);
    const dIp = Math.hypot(lm[3].x - w.x, lm[3].y - w.y);
    return dTip > dIp * 1.15;
}
function classifyHand(lm) {
    let n = 0;
    for (let i = 0; i < 4; i++) {
        if (fingerExtended(lm, FINGER_TIPS[i], FINGER_PIPS[i], FINGER_MCPS[i])) n++;
    }
    const thumb = thumbExtended(lm);
    // Python: FIST = no fingers extended AND thumb not extended.
    const isFist = n === 0 && !thumb;
    const gesture = isFist ? 'FIST' : (n >= 4 ? 'OPEN' : 'HALF');
    return { isFist, gesture };
}
function debounceFist(isFist) {
    // 2/3 majority over the last 3 frames — stops gripper flicker.
    fistBuffer.push(isFist);
    if (fistBuffer.length > 3) fistBuffer.shift();
    return fistBuffer.filter(Boolean).length >= 2;
}

function jointAngle(a, b, c) {
    // Angle at joint b between points a-b-c, in 3D (degrees). 180 = straight.
    const v1x = a.x - b.x, v1y = a.y - b.y, v1z = (a.z || 0) - (b.z || 0);
    const v2x = c.x - b.x, v2y = c.y - b.y, v2z = (c.z || 0) - (b.z || 0);
    const d1 = Math.hypot(v1x, v1y, v1z) || 1e-6;
    const d2 = Math.hypot(v2x, v2y, v2z) || 1e-6;
    const cos = Math.max(-1, Math.min(1, (v1x * v2x + v1y * v2y + v1z * v2z) / (d1 * d2)));
    return Math.acos(cos) * 180 / Math.PI;
}
function fingerCurls(lm) {
    // Per-finger curl 0..1 from the PIP joint angle (IP for the thumb) —
    // the standard per-finger feature (Aura/BROTEUS use the same).
    // Extended ≈ 175°, fully curled ≈ 65°. [thumb, index, middle, ring, pinky]
    const joints = [[2, 3, 4], [5, 6, 7], [9, 10, 11], [13, 14, 15], [17, 18, 19]];
    return joints.map(([a, b, c]) => {
        const ang = jointAngle(lm[a], lm[b], lm[c]);
        return Math.max(0, Math.min(1, (175 - ang) / 110));
    });
}
function wristRoll(lm) {
    // In-plane twist of the hand: angle of the wrist→middle-MCP vector.
    // Fingers pointing up = neutral (90). Twist clockwise/counterclockwise
    // and the wrist servo follows. Null when the hand points at the camera
    // (vector too short to trust) — caller holds the last value.
    const dx = lm[9].x - lm[0].x, dy = lm[9].y - lm[0].y;
    if (Math.hypot(dx, dy) < 0.08) return null;
    let d = Math.atan2(dy, dx) * 180 / Math.PI + 90; // 0 when fingers point up
    while (d > 180) d -= 360;
    while (d < -180) d += 360;
    return Math.max(45, Math.min(135, 90 + d));
}

function servosFromLandmarks(lm) {
    // Mirror the Python bridge mapping (its frame is flipped, so flip x here).
    const wrist = lm[0];
    const handX = 1 - wrist.x;   // 0..1, user's perspective
    const handY = wrist.y;       // 0..1, top..bottom
    const base = Math.max(0, Math.min(180, (1 - handX) * 180));
    const shoulder = Math.max(0, Math.min(180, (1 - handY) * 180));
    const elbow = Math.max(0, Math.min(180, 180 - shoulder * 0.6));
    const curls = fingerCurls(lm);
    const meanCurl = (curls[1] + curls[2] + curls[3] + curls[4]) / 4;
    const gripper = (1 - meanCurl) * 90; // continuous — no more snap open/shut
    const roll = wristRoll(lm);
    // EMA smoothing on every output (raw landmarks jitter frame to frame).
    sm.base += (base - sm.base) * EMA;
    sm.shoulder += (shoulder - sm.shoulder) * EMA;
    sm.elbow += (elbow - sm.elbow) * EMA;
    if (roll !== null) sm.wrist += (roll - sm.wrist) * EMA;
    sm.gripper += (gripper - sm.gripper) * EMA;
    for (let i = 0; i < 5; i++) sm.curls[i] += (curls[i] - sm.curls[i]) * EMA;
    const { gesture } = classifyHand(lm);
    return { handX, handY, gesture,
             curls: sm.curls.slice(),
             servos: { base: Math.round(sm.base), shoulder: Math.round(sm.shoulder),
                       elbow: Math.round(sm.elbow), wrist: Math.round(sm.wrist),
                       gripper: Math.round(sm.gripper) } };
}

function drawOverlay(lm) {
    // Landmark skeleton on the mirrored preview — proves the tablet tracks.
    if (!overlay || !video) return;
    const w = video.videoWidth || 640, h = video.videoHeight || 480;
    if (overlay.width !== w) overlay.width = w;
    if (overlay.height !== h) overlay.height = h;
    const ctx = overlay.getContext('2d');
    ctx.clearRect(0, 0, w, h);
    if (!lm) return;
    ctx.strokeStyle = 'rgba(0,255,119,0.9)';
    ctx.lineWidth = 2;
    for (const [a, b] of HAND_CONNECTIONS) {
        ctx.beginPath();
        ctx.moveTo(lm[a].x * w, lm[a].y * h);
        ctx.lineTo(lm[b].x * w, lm[b].y * h);
        ctx.stroke();
    }
    ctx.fillStyle = '#00ffcc';
    for (const p of lm) {
        ctx.beginPath();
        ctx.arc(p.x * w, p.y * h, 4, 0, Math.PI * 2);
        ctx.fill();
    }
    // Wrist marker (the control point) — bigger, accent orange.
    ctx.fillStyle = '#ff4f00';
    ctx.beginPath();
    ctx.arc(lm[0].x * w, lm[0].y * h, 7, 0, Math.PI * 2);
    ctx.fill();
}

async function loadModel() {
    if (landmarker) return landmarker;
    if (modelPromise) return modelPromise;
    modelFailed = null;
    modelPromise = (async () => {
        const vision = await FilesetResolver.forVisionTasks(WASM_URL);
        const opts = {
            baseOptions: { modelAssetPath: MODEL_URL, delegate: 'GPU' },
            runningMode: 'VIDEO',
            numHands: 1,
            minHandDetectionConfidence: 0.5,
            minHandPresenceConfidence: 0.5,
            minTrackingConfidence: 0.5,
        };
        try {
            landmarker = await HandLandmarker.createFromOptions(vision, opts);
        } catch (e) {
            // GPU delegate unavailable on this device — fall back to CPU.
            console.warn('GPU delegate failed, retrying on CPU:', e);
            opts.baseOptions.delegate = 'CPU';
            landmarker = await HandLandmarker.createFromOptions(vision, opts);
        }
        return landmarker;
    })();
    try {
        return await modelPromise;
    } catch (e) {
        // Both delegates failed — clear the promise so a retry can try again.
        modelPromise = null;
        modelFailed = e;
        throw e;
    }
}

// Warm the model in the background shortly after page load, so it is
// ready (or already known-bad) by the time the user taps ENABLE CAMERA.
setTimeout(() => {
    loadModel().catch((e) => {
        console.warn('Background model preload failed:', e);
        setCamStatus('error', 'AI MODEL FAILED TO LOAD — tap ENABLE CAMERA to retry');
        log('Model preload failed: ' + (e && e.message ? e.message : e));
    });
}, 900);

async function requestCamera() {
    // Mobile-robust getUserMedia: front camera first, then rear, then any.
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
        const err = new Error('Camera API not available in this browser');
        err.name = 'NotSupportedError';
        throw err;
    }
    const attempts = [
        { video: { facingMode: 'user', width: { ideal: 640 }, height: { ideal: 480 } }, audio: false },
        { video: { facingMode: 'environment', width: { ideal: 640 }, height: { ideal: 480 } }, audio: false },
        { video: true, audio: false },
    ];
    let lastErr = null;
    for (const c of attempts) {
        try {
            return await navigator.mediaDevices.getUserMedia(c);
        } catch (e) {
            lastErr = e;
            // A permission denial must not be retried with other constraints —
            // the user said no, and re-asking will not help.
            if (e && e.name === 'NotAllowedError') throw e;
        }
    }
    throw lastErr || new Error('Camera unavailable');
}

async function startCamera() {
    if (running || starting) return;
    starting = true;
    try {
        // 1) Camera FIRST — the permission prompt appears instantly and the
        //    preview is already showing while the model loads.
        setCamStatus('waiting', 'WAITING FOR PERMISSION — allow camera when asked');
        let s;
        try {
            s = await requestCamera();
        } catch (e) {
            console.error(e);
            if (e && e.name === 'NotAllowedError') {
                setCamStatus('denied', 'CAMERA DENIED — allow camera in the browser site settings, then tap RETRY');
                log('Camera denied — user must allow it in site settings');
            } else if (e && e.name === 'NotFoundError') {
                setCamStatus('error', 'NO CAMERA FOUND on this device');
                log('Camera failed: no camera device');
            } else if (e && e.name === 'NotSupportedError') {
                setCamStatus('error', 'CAMERA NOT SUPPORTED — use Chrome on Android over HTTPS');
                log('Camera failed: getUserMedia not supported');
            } else {
                setCamStatus('error', 'CAMERA ERROR — ' + (e && e.message ? e.message : e));
                log('Camera failed: ' + (e && e.message ? e.message : e));
            }
            return;
        }
        stream = s;
        if (video) {
            video.muted = true;
            video.playsInline = true;
            video.srcObject = stream;
            video.style.display = 'block';
            try { await video.play(); }
            catch (e) { console.warn('video.play() failed, stream still live:', e); }
        }
        if (overlay) overlay.style.display = 'block';
        if (backendImg) backendImg.style.display = 'none';

        // 2) Model second — already warm from the background preload in
        //    the common case; otherwise it loads while the preview shows.
        if (!landmarker) {
            setCamStatus('loading', 'LOADING AI MODEL…');
            try {
                await loadModel();
            } catch (e) {
                console.error(e);
                setCamStatus('error', 'AI MODEL FAILED — ' + (e && e.message ? e.message : e) + ' — tap RETRY');
                log('Model failed: ' + (e && e.message ? e.message : e));
                return; // keep the camera preview visible; RETRY re-runs start
            }
        }

        running = true;
        setBtns(true);
        setCamStatus('tracking', 'TRACKING — show your hand to drive the arm');
        log('Tablet camera ON — hand tracking in browser');
        lastVideoTime = -1;
        prevX = prevY = null;
        rafId = requestAnimationFrame(loop);
    } finally {
        starting = false;
    }
}

function setBtns(on) {
    if (btn) {
        btn.textContent = on ? '⏹ STOP CAMERA' : '📷 ENABLE CAMERA';
        btn.classList.toggle('on', on);
    }
    if (btnMini) {
        btnMini.textContent = on ? '⏹ CAMERA ON' : '📷 CAMERA';
        btnMini.classList.toggle('on', on);
    }
}

function stopCamera(silent) {
    running = false;
    cancelAnimationFrame(rafId);
    if (stream) { stream.getTracks().forEach(t => t.stop()); stream = null; }
    if (video) { video.srcObject = null; video.style.display = 'none'; }
    if (overlay) { overlay.style.display = 'none'; }
    if (backendImg) backendImg.style.display = 'block';
    setBtns(false);
    fistBuffer = [];
    if (!silent) { setCamStatus('off', 'CAMERA OFF'); log('Tablet camera OFF — demo mode'); }
}

function loop() {
    if (!running) return;
    rafId = requestAnimationFrame(loop);
    if (!video || video.readyState < 2) return;
    const now = performance.now();
    if (video.currentTime === lastVideoTime) return;
    lastVideoTime = video.currentTime;
    if (now - lastDetect < DETECT_EVERY_MS) return; // ~20 Hz detection gate
    lastDetect = now;

    const t0 = performance.now();
    let res;
    try {
        res = landmarker.detectForVideo(video, now);
    } catch (e) {
        return; // transient WASM hiccup — try next frame
    }
    const latency = performance.now() - t0;
    frames++;
    if (now - fpsTimer >= 1000) {
        fps = Math.round(frames * 1000 / (now - fpsTimer));
        frames = 0; fpsTimer = now;
        const fEl = document.getElementById('ai-frames');
        if (fEl) fEl.textContent = String(fps);
    }

    const lm = res && res.landmarks && res.landmarks[0];
    drawOverlay(lm || null);
    if (!lm) {
        // No hand: don't send — server falls back to DEMO after 0.75s.
        prevX = prevY = null;
        return;
    }
    const { handX, handY, gesture, servos, curls } = servosFromLandmarks(lm);
    // Per-finger curls drive the 3D hand directly (no server round-trip).
    if (typeof window.__setFingerCurl === 'function') window.__setFingerCurl(curls);

    // Velocity from position delta (px/s in 640x480 space)
    let vx = 0, vy = 0;
    if (prevX !== null && now > prevT) {
        const dt = (now - prevT) / 1000;
        vx = (handX - prevX) * 640 / dt;
        vy = (handY - prevY) * 480 / dt;
    }
    prevX = handX; prevY = handY; prevT = now;

    if (now - lastSend >= SEND_EVERY_MS && typeof window.__sendWs === 'function') {
        lastSend = now;
        window.__sendWs({
            type: 'client_servos',
            servos,
            hand: {
                detected: true,
                gesture,
                target_x: handX * 640,
                target_y: handY * 480,
                velocity: [Math.round(vx), Math.round(vy)],
                mode: 'TABLET',
                latency_ms: Math.round(latency * 10) / 10,
                fps,
                shoulder_deg: servos.shoulder,
                elbow_deg: servos.elbow,
            },
        });
    }
}

function toggleCamera() {
    if (running) stopCamera(false);
    else startCamera();
}

if (btn) btn.addEventListener('click', toggleCamera);
if (btnMini) btnMini.addEventListener('click', toggleCamera);
if (retryBtn) retryBtn.addEventListener('click', () => { if (!running) startCamera(); });
// Terminal logging hook for app.js
window.__camStop = () => stopCamera(false);
