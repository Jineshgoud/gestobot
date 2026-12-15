"""
hand_tracking/velocity_controller.py
=====================================
Gesture → velocity → integrated screen position → 2-joint IK → arm angles.

The arm end-effector moves to an actual SCREEN POSITION, not just bend angles.
This gives full UP/DOWN/LEFT/RIGHT control via pointing gestures.
"""

from __future__ import annotations

import math
import numpy as np

from hand_tracking.gesture_recognizer import Gesture


# ── Speed constants ────────────────────────────────────────────────────────
SPEED_COARSE = 10.0    # px/frame — repositioning (increased from 6.0)
SPEED_FINE   = 3.5     # px/frame — precision (increased from 2.0)
ACCEL_FRAMES = 3       # frames to ramp 0 → full speed (reduced from 5 for faster response)

# ── Arm geometry (must match arm_model.py) ─────────────────────────────────
ARM_BASE_X = 500.0
ARM_BASE_Y = 580.0
L1 = 150.0    # shoulder segment length
L2 = 130.0    # elbow segment length
MAX_REACH = L1 + L2 - 5.0   # stay just inside reach limit

# ── Workspace limits (screen pixels) ──────────────────────────────────────
# End-effector stays within these bounds
X_MIN, X_MAX = 120.0, 880.0
Y_MIN, Y_MAX = 200.0, 575.0


def _ik_2joint(target_x: float, target_y: float) -> tuple[float, float]:
    """
    2-joint IK using law of cosines.
    
    Given a target position in screen coords, compute shoulder and elbow
    angles that place the end-effector at that position.
    
    The arm starts pointing straight up (-90° in screen coords),
    and joint angles are additive along the kinematic chain.
    
    Returns (shoulder_deg, elbow_deg) compatible with arm_model.
    """
    # Vector from base to target
    dx = target_x - ARM_BASE_X
    dy = target_y - ARM_BASE_Y
    dist = math.sqrt(dx * dx + dy * dy)

    # Clamp to reachable distance
    if dist < 10.0:
        dist = 10.0
    if dist > MAX_REACH:
        scale = MAX_REACH / dist
        dx *= scale
        dy *= scale
        dist = MAX_REACH

    # Angle from base to target (screen coords, y-down)
    angle_to_target = math.atan2(dy, dx)

    # Law of cosines for elbow angle
    cos_elbow = (L1 * L1 + L2 * L2 - dist * dist) / (2 * L1 * L2)
    cos_elbow = max(-1.0, min(1.0, cos_elbow))
    elbow_interior = math.acos(cos_elbow)  # interior angle at elbow

    # Law of cosines for shoulder offset
    cos_shoulder = (L1 * L1 + dist * dist - L2 * L2) / (2 * L1 * dist)
    cos_shoulder = max(-1.0, min(1.0, cos_shoulder))
    shoulder_offset = math.acos(cos_shoulder)

    # Shoulder angle in world frame
    # The arm's FK starts at -90° (pointing up), so we need to offset
    shoulder_world = angle_to_target - shoulder_offset
    shoulder_deg = math.degrees(shoulder_world) - (-90.0)  # relative to "pointing up"

    # Elbow angle: the interior angle gives us how much the elbow bends
    # In the FK chain, elbow_deg is added to cumulative angle
    # Full extension = 0°, full bend = -180°
    elbow_deg = -(math.pi - elbow_interior)
    elbow_deg = math.degrees(elbow_deg)

    # Clamp to joint limits
    shoulder_deg = max(-90.0, min(135.0, shoulder_deg))
    elbow_deg = max(-135.0, min(0.0, elbow_deg))

    return shoulder_deg, elbow_deg


class VelocityController:
    """
    Gesture → smoothly accelerating velocity → integrated screen position → IK.

    GESTURE MAP:
      POINT_UP    → end-effector moves UP
      POINT_DOWN  → end-effector moves DOWN
      POINT_LEFT  → end-effector moves LEFT
      POINT_RIGHT → end-effector moves RIGHT
      OPEN_HAND   → STOP + gentle decelerate
      FIST        → GRAB
      PEACE       → RELEASE
      THUMBS_UP   → toggle COARSE ↔ FINE mode
      OK_SIGN     → toggle precision mode
    """

    def __init__(self) -> None:
        self.mode: str = "COARSE"
        # Start end-effector at a reasonable position (above cubes)
        self._pos = np.array([400.0, 350.0], dtype=float)
        self._vel = np.array([0.0, 0.0], dtype=float)
        self._accel_t: int = 0

        self._last_gesture:  Gesture = Gesture.NONE
        self._grab_armed:    bool = True
        self._release_armed: bool = True
        self._mode_cooldown: int  = 0

    def process(
        self,
        hands_data:    dict,
        gesture_right: Gesture,
        gesture_left:  Gesture,
        details_right: dict,
        details_left:  dict,
    ) -> dict:
        # Pick active hand
        if hands_data.get("right") is not None:
            gesture = gesture_right
            has_right, has_left = True, False
        elif hands_data.get("left") is not None:
            gesture = gesture_left
            has_right, has_left = False, True
        else:
            gesture = Gesture.NONE
            has_right, has_left = False, False

        speed = SPEED_COARSE if self.mode == "COARSE" else SPEED_FINE
        grab_out: bool = False
        release_out: bool = False

        # ── Mode toggles ──────────────────────────────────────────────
        if gesture == Gesture.THUMBS_UP and self._mode_cooldown == 0:
            self.mode = "FINE" if self.mode == "COARSE" else "COARSE"
            self._mode_cooldown = 40

        if gesture == Gesture.OK_SIGN and self._mode_cooldown == 0:
            self.mode = "FINE" if self.mode == "COARSE" else "COARSE"
            self._mode_cooldown = 40

        if self._mode_cooldown > 0:
            self._mode_cooldown -= 1

        # ── Velocity from pointing gesture ────────────────────────────
        # Screen coords: right=+x, DOWN=+y
        DIRECTION_MAP: dict[Gesture, np.ndarray] = {
            Gesture.POINT_UP:    np.array([ 0.0, -1.0]),
            Gesture.POINT_DOWN:  np.array([ 0.0,  1.0]),
            Gesture.POINT_LEFT:  np.array([-1.0,  0.0]),
            Gesture.POINT_RIGHT: np.array([ 1.0,  0.0]),
        }

        target_vel = np.zeros(2)
        if gesture in DIRECTION_MAP:
            direction = DIRECTION_MAP[gesture]
            # Ramp up
            if gesture == self._last_gesture:
                self._accel_t = min(self._accel_t + 1, ACCEL_FRAMES)
            else:
                self._accel_t = 1
            ramp = self._accel_t / ACCEL_FRAMES
            target_vel = direction * speed * ramp
        else:
            self._accel_t = max(self._accel_t - 1, 0)

        # Smooth velocity (increased alpha for more responsive control)
        alpha = 0.7  # Higher = more responsive (was 0.5)
        self._vel = alpha * target_vel + (1 - alpha) * self._vel

        # Integrate position (in screen pixels)
        self._pos += self._vel
        self._pos[0] = np.clip(self._pos[0], X_MIN, X_MAX)
        self._pos[1] = np.clip(self._pos[1], Y_MIN, Y_MAX)

        # ── 2-Joint IK → joint angles ────────────────────────────────
        shoulder_deg, elbow_deg = _ik_2joint(
            float(self._pos[0]), float(self._pos[1])
        )

        # ── Grab / Release (one-shot edge detection) ─────────────────
        if gesture == Gesture.FIST:
            if self._grab_armed:
                grab_out = True
                self._grab_armed = False
            self._release_armed = True
        elif gesture == Gesture.PEACE:
            if self._release_armed:
                release_out = True
                self._release_armed = False
            self._grab_armed = True
        else:
            if gesture != self._last_gesture:
                self._grab_armed   = True
                self._release_armed = True

        self._last_gesture = gesture
        gripper = 0.0 if gesture == Gesture.FIST else 1.0

        return {
            "shoulder_deg": shoulder_deg,
            "elbow_deg":    elbow_deg,
            "target_x":     float(self._pos[0]),
            "target_y":     float(self._pos[1]),
            "target_z":     0.0,
            "arm_x": 0.0, "arm_y": 0.0, "arm_z": 0.0,
            "arm_rotation": 0.0, "wrist_rotation": 0.0,
            "gripper_open":      gripper,
            "grab_triggered":    grab_out,
            "release_triggered": release_out,
            "has_left_hand":  has_left,
            "has_right_hand": has_right,
            "active_gesture": gesture,
            "control_mode":   self.mode,
            "z_locked":       False,
            "velocity":       self._vel.tolist(),
        }

    def reset(self) -> None:
        self._pos           = np.array([400.0, 350.0], dtype=float)
        self._vel           = np.zeros(2)
        self._accel_t       = 0
        self.mode           = "COARSE"
        self._last_gesture  = Gesture.NONE
        self._grab_armed    = True
        self._release_armed = True
        self._mode_cooldown = 0
