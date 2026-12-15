"""
hand_tracking/single_hand_controller.py
=======================================
Replaces dual-hand control with ONE hand that handles both movement and gripper.

Locked output contract (identical to DualHandController):
{
  'arm_x': float,
  'arm_y': float,
  'arm_z': float,
  'arm_rotation': float,
  'wrist_rotation': float,
  'gripper_open': float,
  'grab_triggered': bool,
  'release_triggered': bool,
  'has_left_hand': bool,
  'has_right_hand': bool
}
"""

from __future__ import annotations

import numpy as np

from main.config import (
    FRAME_WIDTH,
    FRAME_HEIGHT,
    ARM_SMOOTH_ALPHA,
    GRAB_THRESHOLD,
    RELEASE_THRESHOLD,
)
from hand_tracking.gesture_recognizer import Gesture


class SingleHandController:
    """
    Converts single-hand tracking data into a complete arm-command dict.
    Uses right hand preferentially, falls back to left hand.
    """

    def __init__(
        self,
        frame_width: int = FRAME_WIDTH,
        frame_height: int = FRAME_HEIGHT,
        position_sensitivity: float = 1.5,
        smooth_alpha: float = ARM_SMOOTH_ALPHA,
        dead_zone: float = 0.02,
    ) -> None:
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.position_sensitivity = position_sensitivity
        self.smooth_alpha = smooth_alpha
        self.dead_zone = dead_zone

        # EMA state — previous frame values
        self._prev_arm_pos: list[float] = [0.0, 0.0, 0.0]
        self._prev_gripper: float = 1.0

    def process(
        self,
        hands_data: dict,
        gesture_right: Gesture,
        gesture_left: Gesture,
        details_right: dict,
        details_left: dict,
    ) -> dict:
        """
        Build and return the locked commands dict from a single hand.
        """
        commands: dict = {
            "arm_x": 0.0,
            "arm_y": 0.0,
            "arm_z": 0.0,
            "arm_rotation": 0.0,
            "wrist_rotation": 0.0,
            "gripper_open": 1.0,
            "grab_triggered": False,
            "release_triggered": False,
            "has_left_hand": False,
            "has_right_hand": False,
        }

        hand_info = None
        gesture = Gesture.NONE
        details = {}

        # ── Check right first, then left ──────────────────────────────────────
        if hands_data.get("right") is not None:
            hand_info = hands_data["right"]
            gesture = gesture_right
            details = details_right
            commands["has_right_hand"] = True
        elif hands_data.get("left") is not None:
            hand_info = hands_data["left"]
            gesture = gesture_left
            details = details_left
            commands["has_left_hand"] = True

        if hand_info is not None:
            wrist = hand_info["wrist"]
            elbow = hand_info.get("elbow")

            # Use elbow for positional tracking if available, fallback to wrist
            track_point = elbow if elbow is not None else wrist

            # Normalise x,y to -1.0 ... +1.0
            norm_x = (track_point[0] / self.frame_width - 0.5) * 2.0
            norm_y = -(track_point[1] / self.frame_height - 0.5) * 2.0  # flip y
            norm_z = -track_point[2] * 5.0

            commands["arm_x"] = norm_x * self.position_sensitivity
            commands["arm_y"] = norm_y * self.position_sensitivity
            commands["arm_z"] = norm_z * self.position_sensitivity

            # Dead zone — suppress tiny jitter
            if abs(commands["arm_x"]) < self.dead_zone:
                commands["arm_x"] = 0.0
            if abs(commands["arm_y"]) < self.dead_zone:
                commands["arm_y"] = 0.0

            # Suppress whole-arm tilt so it doesn't always lean left.
            # We map hand angle entirely to the wrist joint instead.
            commands["arm_rotation"] = 0.0
            commands["wrist_rotation"] = details.get("hand_angle", 0.0)

            # Gripper openness based on pinch distance (20px=closed, 100px=open)
            pinch = details.get("pinch_distance", 100.0)
            commands["gripper_open"] = float(np.clip((pinch - 20.0) / 80.0, 0.0, 1.0))

            if gesture == Gesture.GRAB:
                commands["grab_triggered"] = True
            elif gesture == Gesture.RELEASE:
                commands["release_triggered"] = True

        # ── EMA smoothing ─────────────────────────────────────────────────────
        commands = self._smooth(commands)

        return commands

    def reset(self) -> None:
        """Reset EMA state (call on scenario restart)."""
        self._prev_arm_pos = [0.0, 0.0, 0.0]
        self._prev_gripper = 1.0

    def _smooth(self, commands: dict) -> dict:
        """Apply Exponential Moving Average to continuous outputs."""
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
