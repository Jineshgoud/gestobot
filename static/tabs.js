/* ── GestoBot V2 — tabs.js — Tab switching + Kinematics/AI Debug canvases ── */
'use strict';

// ── Tab Switching ─────────────────────────────────────────────────────────────
function switchTab(name) {
    document.querySelectorAll('.tab-content').forEach(el => el.style.display = 'none');
    document.querySelectorAll('.tab').forEach(el => el.classList.remove('active'));
    document.getElementById(`tab-${name}`).style.display = 'flex';
    document.querySelector(`[data-tab="${name}"]`).classList.add('active');
    if (name === 'kinematics') drawKinematics();
}

// ── Shared servo state (updated by app.js websocket handler) ─────────────────
window.__servos = { base: 90, shoulder: 90, elbow: 90, wrist: 90, gripper: 90 };
window.__hand = {
    detected: false, gesture: 'NONE', target_x: 400, target_y: 300,
    velocity: [0, 0], mode: 'COARSE', latency_ms: 0, fps: 0,
    shoulder_deg: 0, elbow_deg: 0
};

// ── Kinematics: 2D Arm Canvas ─────────────────────────────────────────────────
const L1 = 110, L2 = 100;   // pixels — arm segment lengths for drawing

function drawKinematics() {
    const canvas = document.getElementById('kin-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width, H = canvas.height;
    const cx = W * 0.35, cy = H * 0.88;  // base position
    ctx.clearRect(0, 0, W, H);

    // Grid
    ctx.strokeStyle = '#061208';
    ctx.lineWidth = 1;
    for (let x = 0; x < W; x += 30) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let y = 0; y < H; y += 30) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }

    // Ground line
    ctx.strokeStyle = '#0d3d1a';
    ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(cx - 80, cy); ctx.lineTo(cx + 80, cy); ctx.stroke();

    const s = window.__servos;

    // Convert servo angles to radians for drawing
    // Base: 0-180° → shown as rotation in side view
    // Shoulder: 0-180 → -90 degrees from vertical
    // Elbow:    0-180 → angle relative to upper arm
    const shoulderAngle = -(s.shoulder - 90) * Math.PI / 180;  // 90° = straight up
    const elbowAngle = -(s.elbow - 90) * Math.PI / 180;

    // Joint positions
    const j1x = cx, j1y = cy;  // base
    const j2x = j1x + L1 * Math.sin(shoulderAngle);
    const j2y = j1y - L1 * Math.cos(shoulderAngle);
    const elbowWorld = shoulderAngle + elbowAngle;
    const j3x = j2x + L2 * Math.sin(elbowWorld);
    const j3y = j2y - L2 * Math.cos(elbowWorld);

    // Gripper direction
    const gripLen = 30;
    const wristAngle = elbowWorld - (s.wrist - 90) * Math.PI / 180 * 0.5;
    const gx1 = j3x + gripLen * Math.sin(wristAngle - 0.25);
    const gy1 = j3y - gripLen * Math.cos(wristAngle - 0.25);
    const gx2 = j3x + gripLen * Math.sin(wristAngle + 0.25);
    const gy2 = j3y - gripLen * Math.cos(wristAngle + 0.25);

    // Draw reach circle
    ctx.strokeStyle = 'rgba(13,224,80,0.08)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(j1x, j1y, L1 + L2, 0, Math.PI * 2);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(j1x, j1y, Math.abs(L1 - L2), 0, Math.PI * 2);
    ctx.stroke();

    // Draw arm segments
    const glowColor = '#00ff77';
    function drawSegment(x1, y1, x2, y2, width, glow) {
        ctx.save();
        ctx.shadowColor = glowColor; ctx.shadowBlur = glow;
        ctx.strokeStyle = glowColor; ctx.lineWidth = width;
        ctx.lineCap = 'round';
        ctx.beginPath(); ctx.moveTo(x1, y1); ctx.lineTo(x2, y2); ctx.stroke();
        ctx.restore();
    }

    drawSegment(j1x, j1y, j2x, j2y, 5, 12);  // Upper arm
    drawSegment(j2x, j2y, j3x, j3y, 4, 10);  // Forearm

    // Gripper
    const gripOpen = s.gripper / 180;
    ctx.save();
    ctx.strokeStyle = '#00ffcc'; ctx.lineWidth = 3; ctx.shadowColor = '#00ffcc'; ctx.shadowBlur = 8;
    ctx.beginPath(); ctx.moveTo(j3x, j3y); ctx.lineTo(gx1, gy1); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(j3x, j3y); ctx.lineTo(gx2, gy2); ctx.stroke();
    ctx.restore();

    // Joints
    function drawJoint(x, y, r, label) {
        ctx.save();
        ctx.fillStyle = '#020a04';
        ctx.strokeStyle = glowColor; ctx.lineWidth = 2; ctx.shadowColor = glowColor; ctx.shadowBlur = 15;
        ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2);
        ctx.fill(); ctx.stroke();
        ctx.shadowBlur = 0; ctx.fillStyle = glowColor; ctx.font = '9px Share Tech Mono';
        ctx.fillText(label, x + r + 3, y + 4);
        ctx.restore();
    }
    drawJoint(j1x, j1y, 9, 'J1');
    drawJoint(j2x, j2y, 7, 'J2');
    drawJoint(j3x, j3y, 6, 'J3');

    // End effector crosshair
    ctx.save();
    ctx.strokeStyle = '#ff6600'; ctx.lineWidth = 1.5; ctx.shadowColor = '#ff6600'; ctx.shadowBlur = 8;
    ctx.beginPath(); ctx.moveTo(j3x - 10, j3y); ctx.lineTo(j3x + 10, j3y); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(j3x, j3y - 10); ctx.lineTo(j3x, j3y + 10); ctx.stroke();
    ctx.restore();

    // Reach readout
    const reachPx = Math.hypot(j3x - j1x, j3y - j1y);
    const reachMm = (reachPx / (L1 + L2) * 380).toFixed(0);
    const reachEl = document.getElementById('kin-reach');
    if (reachEl) reachEl.textContent = `Reach: ${reachMm} mm`;

    // Angle labels
    ctx.fillStyle = 'rgba(13,224,80,0.5)';
    ctx.font = '9px Share Tech Mono';
    ctx.fillText(`${(s.shoulder).toFixed(0)}°`, j2x + 6, j2y - 6);
    ctx.fillText(`${(s.elbow).toFixed(0)}°`, j3x + 6, j3y - 6);
}

// ── AI Debug Canvas: velocity vector + target cross-hair ─────────────────────
function drawAiDebug() {
    const canvas = document.getElementById('ai-canvas');
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    const W = canvas.width, H = canvas.height;
    ctx.clearRect(0, 0, W, H);

    // Background grid
    ctx.strokeStyle = '#061208'; ctx.lineWidth = 1;
    for (let x = 0; x < W; x += 40) { ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, H); ctx.stroke(); }
    for (let y = 0; y < H; y += 40) { ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(W, y); ctx.stroke(); }

    const h = window.__hand;

    // Normalize target to canvas
    const tx = (h.target_x / 800) * W;
    const ty = (h.target_y / 600) * H;

    // Target zone glow ring
    ctx.save();
    ctx.strokeStyle = '#00ff77'; ctx.shadowColor = '#00ff77'; ctx.shadowBlur = 18; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.arc(tx, ty, 24, 0, Math.PI * 2); ctx.stroke();
    ctx.beginPath(); ctx.arc(tx, ty, 6, 0, Math.PI * 2); ctx.fill();
    ctx.restore();

    // Crosshair
    ctx.save();
    ctx.strokeStyle = '#00ff77'; ctx.lineWidth = 1;
    ctx.beginPath(); ctx.moveTo(tx - 20, ty); ctx.lineTo(tx + 20, ty); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(tx, ty - 20); ctx.lineTo(tx, ty + 20); ctx.stroke();
    ctx.restore();

    // Velocity arrow
    const vx = h.velocity[0] || 0, vy = h.velocity[1] || 0;
    const vScale = 0.4;
    const ex = tx + vx * vScale, ey = ty + vy * vScale;
    if (Math.abs(vx) > 1 || Math.abs(vy) > 1) {
        ctx.save();
        ctx.strokeStyle = '#ff6a00'; ctx.shadowColor = '#ff6a00'; ctx.shadowBlur = 10;
        ctx.lineWidth = 2; ctx.lineCap = 'round';
        ctx.beginPath(); ctx.moveTo(tx, ty); ctx.lineTo(ex, ey); ctx.stroke();
        // arrowhead
        const ang = Math.atan2(ey - ty, ex - tx);
        ctx.beginPath();
        ctx.moveTo(ex, ey);
        ctx.lineTo(ex - 8 * Math.cos(ang - 0.4), ey - 8 * Math.sin(ang - 0.4));
        ctx.lineTo(ex - 8 * Math.cos(ang + 0.4), ey - 8 * Math.sin(ang + 0.4));
        ctx.closePath(); ctx.fillStyle = '#ff6a00'; ctx.fill();
        ctx.restore();
    }

    // Labels
    ctx.fillStyle = 'rgba(13,224,80,0.5)'; ctx.font = '9px Share Tech Mono';
    ctx.fillText(`Vx:${vx.toFixed(1)} Vy:${vy.toFixed(1)}`, 8, H - 10);
    ctx.fillText(`${h.detected ? '● HAND DETECTED' : '○ NO HAND'}`, 8, 14);

    // Hand status text + status dots (AI Debug cards)
    const sEl = document.getElementById('ai-hand-status');
    if (sEl) {
        sEl.textContent = h.detected ? 'DETECTED' : 'NO HAND';
        sEl.style.color = h.detected ? 'var(--text)' : 'var(--text-dim)';
    }
    const dotH = document.getElementById('dot-hand');
    if (dotH) dotH.className = 'dot ' + (h.detected ? 'dot-live' : 'dot-off');
    const dotG = document.getElementById('dot-gesture');
    if (dotG) dotG.className = 'dot ' + (h.detected && h.gesture && h.gesture !== 'NONE' ? 'dot-live' : 'dot-off');
}

// ── Update UI from WS data ─────────────────────────────────────────────────────
// app.js calls this every WS message
window.updateTabsFromWs = function (d) {
    // Servo data → kinematic bars
    if (d.servos) {
        window.__servos = d.servos;
        const s = d.servos;
        setKinBar('kin-base', 'kin-base-val', s.base, 180);
        setKinBar('kin-shoulder', 'kin-shoulder-val', s.shoulder, 180);
        setKinBar('kin-elbow', 'kin-elbow-val', s.elbow, 180);
        setKinBar('kin-wrist', 'kin-wrist-val', s.wrist, 180);
        setKinBar('kin-gripper', 'kin-gripper-val', s.gripper, 180);

        // Redraw arm if on kinematics tab
        if (document.getElementById('tab-kinematics').style.display !== 'none')
            drawKinematics();
    }

    // Hand data → AI debug
    if (d.hand) {
        window.__hand = d.hand;
        const h = d.hand;
        setT('ai-gesture', h.gesture || 'NONE');
        setT('ai-mode', h.mode || 'COARSE');
        setT('ai-latency', `${h.latency_ms || 0} ms`);
        setT('ai-fps', (h.fps || 0).toFixed(1));
        setT('ai-tx', `${(h.target_x || 400).toFixed(0)} px`);
        setT('ai-ty', `${(h.target_y || 300).toFixed(0)} px`);
        setT('ai-vx', (h.velocity?.[0] || 0).toFixed(1));
        setT('ai-vy', (h.velocity?.[1] || 0).toFixed(1));
        setT('ai-sh', `${(h.shoulder_deg || 0).toFixed(1)}°`);
        setT('ai-el', `${(h.elbow_deg || 0).toFixed(1)}°`);
        setT('kin-mode', `Mode: ${h.mode || 'COARSE'}`);

        // Gesture chips (AI Debug) + PITCH live proof
        // Tablet camera sends OPEN/FIST/HALF; backend sends OPEN_HAND etc.
        // Normalise so the OPEN HAND chip lights for both.
        const g = (h.gesture || '').toLowerCase();
        const gKey = g === 'open' ? 'open_hand' : g;
        document.querySelectorAll('.g-chip').forEach(ch => {
            const key = ch.dataset.g;
            const on = key === 'point' ? gKey.startsWith('point') : gKey === key;
            ch.classList.toggle('on', on);
        });
        setT('pitch-gesture', h.gesture || 'NONE');
        setT('pitch-fps', h.fps ? `${h.fps.toFixed(1)} FPS` : '—');
        setT('pitch-latency', `${h.latency_ms || 0} ms`);

        if (document.getElementById('tab-aidebug').style.display !== 'none')
            drawAiDebug();
    }

    // Source label
    if (d.source) {
        setT('pitch-source', d.source);
        const sl = document.getElementById('source-label');
        if (sl) {
            sl.textContent = d.source;
            sl.style.color = (d.source === 'WEBCAM' || d.source === 'TABLET') ? 'var(--accent)'
                : d.source === 'HARDWARE' ? 'var(--text)' : 'var(--text-dim)';
        }
    }

    // Hand detected label in left panel
    if (d.hand) {
        const hs = document.getElementById('hand-status');
        if (hs) {
            hs.textContent = d.hand.detected ? '◉ TRACKING' : '○ SEARCHING';
            hs.style.color = d.hand.detected ? 'var(--text)' : 'var(--text-dim)';
        }
        setT('gesture-val', d.hand.gesture || 'NONE');
    }

    // AI pipeline availability — real status from the server (env keys),
    // not the old hardcoded READY labels.
    if (d.ai) {
        setAi('ai-state', d.ai.kimi);
        setAi('ai-groq', d.ai.groq);
        setAi('ai-tts', d.ai.tts);
        setAi('ai-kimi', d.ai.kimi);
        setAi('ai-groq-2', d.ai.groq);
        setAi('ai-tts-2', d.ai.tts);
    }

    // WS badge
    const badge = document.getElementById('ws-badge');
    if (badge) { badge.textContent = '⬤ LIVE'; badge.style.color = 'var(--text)'; }
};

function setKinBar(barId, valId, val, max) {
    const bar = document.getElementById(barId);
    const txt = document.getElementById(valId);
    if (bar) bar.style.width = `${(val / max) * 100}%`;
    if (txt) txt.textContent = `${val}°`;
}
function setT(id, v) { const e = document.getElementById(id); if (e) e.textContent = v; }
function setAi(id, ready) {
    const e = document.getElementById(id);
    if (!e) return;
    e.textContent = ready ? 'READY' : 'OFFLINE';
    e.className = ready ? 'status-ok' : 'status-off';
}

// Redraw canvases at idle if on those tabs
setInterval(() => {
    const kinTab = document.getElementById('tab-kinematics');
    const aiTab = document.getElementById('tab-aidebug');
    if (kinTab && kinTab.style.display !== 'none') drawKinematics();
    if (aiTab && aiTab.style.display !== 'none') drawAiDebug();
}, 100);
