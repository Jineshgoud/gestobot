"""
hardware/webcam_bridge.py
==========================
Background thread that runs MediaPipe hand tracking from the webcam and
exposes the latest hand state to the FastAPI WebSocket loop.

No OpenCV window is opened — this runs headlessly as a pure data source.

Shared state is available via the module-level `state` dict which is updated
at ~30fps and read by api_server.py's telemetry loop.
"""

from __future__ import annotations

import threading
import time
import sys
import logging
from pathlib import Path

log = logging.getLogger("WebcamBridge")

# Shared state — read by api_server.py
state: dict = {
    "running":         False,
    "hand_detected":   False,
    "gesture":         "NONE",
    "shoulder_deg":    90.0,
    "elbow_deg":       90.0,
    "target_x":        400.0,
    "target_y":        300.0,
    "velocity":        [0.0, 0.0],
    "mode":            "COARSE",
    "grab":            False,
    "release":         False,
    "pitch":           0.0,
    "roll":            0.0,
    "latency_ms":      0.0,
    "fps":             0.0,
    "frame_count":     0,
}

# Latest annotated frame (with hand skeleton overlay)
_latest_frame = None
_frame_lock = threading.Lock()

_thread: threading.Thread | None = None
_running = False


def get_latest_frame():
    """Get the latest annotated frame with hand tracking overlay"""
    with _frame_lock:
        return _latest_frame.copy() if _latest_frame is not None else None


def start(camera_index: int = 0) -> None:
    """Start the webcam bridge background thread."""
    global _thread, _running
    if _running:
        return
    _running = True
    state["running"] = True
    _thread = threading.Thread(
        target=_loop, args=(camera_index,), daemon=True, name="WebcamBridge"
    )
    _thread.start()
    log.info(f"WebcamBridge started on camera {camera_index}")


def stop() -> None:
    global _running
    _running = False
    state["running"] = False
    log.info("WebcamBridge stopped")


def _loop(camera_index: int) -> None:
    """Main hand-tracking loop running in a background thread."""
    global _latest_frame
    import importlib.util, types

    # Add GestoBot root to sys.path
    root = Path(__file__).parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

    # ── CRITICAL: pre-inject real main/config.py into sys.modules ────────────
    # When uvicorn loads 'main.api_server', Python registers 'main' as the
    # server package. All hand_tracking files do `from main.config import ...`
    # which then resolves to api_server, not config — causing an ImportError.
    # Fix: load config.py directly via its file path and register it properly.
    try:
        cfg_path = root / "main" / "config.py"
        spec = importlib.util.spec_from_file_location("main.config", cfg_path)
        cfg_mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cfg_mod)

        # Create a 'main' namespace that holds config as an attribute
        if "main" not in sys.modules or not hasattr(sys.modules.get("main"), "config"):
            main_pkg = types.ModuleType("main")
            main_pkg.config = cfg_mod
            sys.modules["main"] = main_pkg
        sys.modules["main.config"] = cfg_mod
        # Also evict any cached hand_tracking modules so they re-import with the new config
        stale = [k for k in sys.modules if k.startswith("hand_tracking")]
        for k in stale:
            del sys.modules[k]
        log.info("main.config injected into sys.modules for hand_tracking imports")
    except Exception as e:
        log.error(f"Could not pre-load main.config: {e}")

    try:
        import cv2
        from hand_tracking.tracker import HandTracker
        from hand_tracking.gesture_recognizer import GestureRecognizer, Gesture
        from hand_tracking.velocity_controller import VelocityController
    except ImportError as e:
        log.error(f"Could not import hand tracking modules: {e}")
        # Server-side tracking unavailable (e.g. no mediapipe on this host).
        # The tablet camera is the tracking source in the hosted demo, so show
        # a clean state instead of a raw exception string.
        state["gesture"] = "SERVER CAM OFF"
        return

    try:
        cap = cv2.VideoCapture(camera_index)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 30)
        cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        if not cap.isOpened():
            log.error("Cannot open webcam!")
            state["gesture"] = "NO CAMERA"
            return

        tracker    = HandTracker(
            max_hands=1, 
            detection_confidence=0.2,  # Very low for maximum sensitivity
            tracking_confidence=0.2
        )
        recognizer = GestureRecognizer()
        controller = VelocityController()

        fps_timer   = time.time()
        frames      = 0

        log.info("Webcam hand tracking loop running...")

        frame_count = 0
        last_log_time = time.time()

        while _running:
            t0 = time.perf_counter()
            ret, frame = cap.read()
            if not ret:
                time.sleep(0.02)
                continue

            frame_count += 1
            
            # Log status every 5 seconds
            if time.time() - last_log_time > 5.0:
                log.info(f"Webcam running: {frame_count} frames processed, hand_detected={state.get('hand_detected', False)}")
                last_log_time = time.time()

            # Process the frame ONCE — annotated frame and hand data come
            # from the same pass (previously MediaPipe ran twice per frame).
            annotated, hands_data = tracker.process_frame(frame)
            with _frame_lock:
                _latest_frame = annotated

            # Get gestures for grip control
            g_right, d_right = recognizer.recognize(
                hands_data.get("right") if hands_data else None
            )
            g_left, d_left = recognizer.recognize(
                hands_data.get("left") if hands_data else None
            )

            has_hand = bool(hands_data and (hands_data.get("right") or hands_data.get("left")))

            if has_hand and not state.get("hand_detected", False):
                log.info(f"✓ HAND DETECTED!")
            elif not has_hand and state.get("hand_detected", False):
                log.info("✗ Hand lost")

            # ── DIRECT HAND POSITION → SERVO MAPPING ──────────────────
            # Use the raw wrist landmark (index 0) position to directly
            # drive servo angles. This makes the arm follow hand position
            # in real time regardless of gesture.
            gesture_name = "NONE"
            hand_x, hand_y = 0.5, 0.5  # normalized 0-1

            if has_hand:
                # Get active hand info dict
                # Format: {"wrist": (px_x, px_y, z), "landmarks": [...], ...}
                hand_info = hands_data.get("right") or hands_data.get("left")
                if hand_info and "wrist" in hand_info:
                    wrist = hand_info["wrist"]  # (pixel_x, pixel_y, z)
                    # Normalize to 0-1 using the full frame size (640x480)
                    hand_x = wrist[0] / 640.0  # 0=left, 1=right
                    hand_y = wrist[1] / 480.0  # 0=top, 1=bottom
                    hand_x = max(0.0, min(1.0, hand_x))
                    hand_y = max(0.0, min(1.0, hand_y))

                # Get gesture name
                gesture = g_right if hands_data.get("right") is not None else g_left
                gesture_name = gesture.value if hasattr(gesture, "value") else str(gesture)

            # Map hand position → servo angles (0-180°)
            # hand_x 0→1 maps to base 180→0 (mirror: move hand right = arm goes right)
            base_servo     = int(max(0, min(180, (1.0 - hand_x) * 180)))
            # hand_y 0→1 maps to shoulder 180→0 (hand up = shoulder up)
            shoulder_servo = int(max(0, min(180, (1.0 - hand_y) * 180)))
            # Elbow follows shoulder inversely for natural look
            elbow_servo    = int(max(0, min(180, 180 - shoulder_servo * 0.6)))
            wrist_servo    = 90
            # Gripper: FIST = closed(0°), anything else = open(90°)
            gripper_servo  = 0 if gesture_name in ("fist", "FIST", "Gesture.FIST") else 90

            latency = (time.perf_counter() - t0) * 1000
            frames += 1

            state.update({
                "hand_detected":  has_hand,
                "gesture":        gesture_name,
                "shoulder_deg":   shoulder_servo,
                "elbow_deg":      elbow_servo,
                "target_x":       hand_x * 640,
                "target_y":       hand_y * 480,
                "velocity":       [0, 0],
                "mode":           "DIRECT",
                "grab":           gesture_name in ("fist", "FIST"),
                "release":        False,
                "latency_ms":     round(latency, 1),
                "frame_count":    frames,
                "servos": {
                    "base":     base_servo,
                    "shoulder": shoulder_servo,
                    "elbow":    elbow_servo,
                    "wrist":    wrist_servo,
                    "gripper":  gripper_servo,
                }
            })

            # FPS counter
            if time.time() - fps_timer >= 1.0:
                state["fps"] = frames / (time.time() - fps_timer + 0.001)
                frames = 0
                fps_timer = time.time()

    except Exception as e:
        log.error(f"WebcamBridge error: {e}", exc_info=True)
        state["gesture"] = f"ERROR: {e}"
    finally:
        try:
            cap.release()
        except Exception:
            pass
        log.info("WebcamBridge loop exited")
