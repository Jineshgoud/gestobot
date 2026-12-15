"""
hand_tracking/dual_hand_controller.py
======================================
Maps left-hand and right-hand data into a single 'commands' dict that drives
the robotic arm.

Locked output contract — do NOT add, remove, or rename keys:
-------------------------------------------------------------
{
    'arm_x':             float,   # -1.0 to +1.0   lateral   (left hand)
    'arm_y':             float,   # -1.0 to +1.0   vertical  (left hand)
    'arm_z':             float,   # -1.0 to +1.0   depth     (left hand z)
    'arm_rotation':      float,   # degrees, base rotation from hand angle
    'wrist_rotation':    float,   # degrees, wrist roll from right-hand angle
    'gripper_open':      float,   # 0.0=closed  1.0=fully open
    'grab_triggered':    bool,    # True ONLY on the frame grab starts
    'release_triggered': bool,    # True ONLY on the frame release starts
    'has_left_hand':     bool,
    'has_right_hand':    bool,
}

Design
------
LEFT  hand → arm_x / arm_y / arm_z / arm_rotation
RIGHT hand → gripper_open / wrist_rotation / grab & release events

Coordinate mapping
------------------
Camera frame (FRAME_WIDTH × FRAME_HEIGHT px) → normalised −1 … +1
Depth (MediaPipe lm.z is relative; negative = closer to camera):
    norm_z = -wrist_z * 5   (scaled so it feels like forward reach)

Smoothing: Exponential Moving Average applied to position + gripper.
"""

from __future__ import annotations

import numpy as np

from main.config import (
    FRAME_WIDTH,
    FRAME_HEIGHT,
    ARM_SMOOTH_ALPHA,
)
from hand_tracking.gesture_recognizer import Gesture


class DualHandController:
    """
    Converts dual-hand tracking data into a single arm-command dict.

    Parameters
    ----------
    frame_width, frame_height : int
        Camera resolution — used to normalise hand position to −1…+1.
    position_sensitivity : float
        Multiplier on the normalised position.  1.0 = neutral.
    """

    def __init__(
        self,
        frame_width:  int   = FRAME_WIDTH,
        frame_height: int   = FRAME_HEIGHT,
        position_sensitivity:  float = 1.5,
        rotation_sensitivity:  float = 2.0,
        smooth_alpha:  float = ARM_SMOOTH_ALPHA,
        dead_zone:     float = 0.02,   # normalised — ignore jitter below this
    ) -> None:
        self.frame_width  = frame_width
        self.frame_height = frame_height
        self.position_sensitivity = position_sensitivity
        self.rotation_sensitivity = rotation_sensitivity
        self.smooth_alpha = smooth_alpha
        self.dead_zone    = dead_zone

        # EMA state — previous frame values
        self._prev_arm_pos:   list[float] = [0.0, 0.0, 0.0]
        self._prev_gripper:   float       = 1.0
        self._prev_rotation:  float       = 0.0

    # ── Public ────────────────────────────────────────────────────────────────

    def process(
        self,
        hands_data:     dict,
        gesture_left:   Gesture,
        gesture_right:  Gesture,
        details_left:   dict,
        details_right:  dict,
    ) -> dict:
        """
        Build and return the locked commands dict.

        Parameters
        ----------
        hands_data     : dict produced by HandTracker.process_frame()
        gesture_left   : Gesture enum for left hand
        gesture_right  : Gesture enum for right hand
        details_left   : details dict for left hand  (may be {})
        details_right  : details dict for right hand (may be {})
        """
        commands: dict = {
            "arm_x":             0.0,
            "arm_y":             0.0,
            "arm_z":             0.0,
            "arm_rotation":      0.0,
            "wrist_rotation":    0.0,
            "gripper_open":      1.0,
            "grab_triggered":    False,
            "release_triggered": False,
            "has_left_hand":     False,
            "has_right_hand":    False,
        }

        # ── LEFT HAND → arm position ──────────────────────────────────────────
        left = hands_data.get("left")
        if left is not None:
            commands["has_left_hand"] = True
            wrist = left["wrist"]          # (x, y, z) pixel coords

            # Normalise wrist x,y to −1…+1
            norm_x =  (wrist[0] / self.frame_width  - 0.5) * 2.0
            norm_y = -(wrist[1] / self.frame_height - 0.5) * 2.0  # flip y
            norm_z =  -wrist[2] * 5.0          # depth; scale to useful range

            commands["arm_x"] = norm_x * self.position_sensitivity
            commands["arm_y"] = norm_y * self.position_sensitivity
            commands["arm_z"] = norm_z * self.position_sensitivity

            # Dead zone — suppress tiny jitter
            if abs(commands["arm_x"]) < self.dead_zone:
                commands["arm_x"] = 0.0
            if abs(commands["arm_y"]) < self.dead_zone:
                commands["arm_y"] = 0.0

            # Base rotation from hand angle
            commands["arm_rotation"] = details_left.get("hand_angle", 0.0)

        # ── RIGHT HAND → gripper + wrist ─────────────────────────────────────
        right = hands_data.get("right")
        if right is not None:
            commands["has_right_hand"] = True

            pinch = details_right.get("pinch_distance", 100.0)
            # Map 20…100 px pinch distance → 0.0…1.0 gripper openness
            commands["gripper_open"] = float(np.clip((pinch - 20.0) / 80.0, 0.0, 1.0))

            # Grab / release events (fire for one frame only — hysteresis
            # is maintained inside GestureRecognizer)
            if gesture_right == Gesture.GRAB:
                commands["grab_triggered"] = True
            elif gesture_right == Gesture.RELEASE:
                commands["release_triggered"] = True

            # Wrist roll from right-hand angle
            commands["wrist_rotation"] = details_right.get("hand_angle", 0.0)

        # ── EMA smoothing ─────────────────────────────────────────────────────
        commands = self._smooth(commands)

        return commands

    def reset(self) -> None:
        """Reset EMA state (call on scenario restart)."""
        self._prev_arm_pos  = [0.0, 0.0, 0.0]
        self._prev_gripper  = 1.0
        self._prev_rotation = 0.0

    # ── Private ───────────────────────────────────────────────────────────────

    def _smooth(self, commands: dict) -> dict:
        """
        Apply Exponential Moving Average to continuous outputs.

        alpha = self.smooth_alpha
            0.1 → very smooth, laggy
            0.5 → moderate
            0.9 → responsive, jittery

        Boolean flags (grab_triggered, release_triggered) are NOT smoothed —
        they must fire exactly once on the trigger frame.
        """
        a = self.smooth_alpha

        commands["arm_x"] = a * commands["arm_x"] + (1 - a) * self._prev_arm_pos[0]
        commands["arm_y"] = a * commands["arm_y"] + (1 - a) * self._prev_arm_pos[1]
        commands["arm_z"] = a * commands["arm_z"] + (1 - a) * self._prev_arm_pos[2]

        self._prev_arm_pos = [commands["arm_x"], commands["arm_y"], commands["arm_z"]]

        commands["gripper_open"] = (
            a * commands["gripper_open"] + (1 - a) * self._prev_gripper
        )
        self._prev_gripper = commands["gripper_open"]

        return commands
