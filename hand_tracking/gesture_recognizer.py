"""
hand_tracking/gesture_recognizer.py
====================================
ORIENTATION-INDEPENDENT gesture recognition.

Key insight: The old code used `tip.y < mcp.y` to detect if a finger is 
extended. This ONLY works when your hand points upward. When you point 
sideways, tip.y ≈ mcp.y and everything looks "curled" → FIST everywhere.

FIX: Use DISTANCE-based detection. A finger is extended if the tip is 
far from the MCP joint (relative to the pip-mcp distance). This works
at ANY hand orientation — pointing up, down, left, right, sideways.

Landmarks: list[tuple[int, int, float]]  (pixel_x, pixel_y, depth_z)
"""

from __future__ import annotations

import math
from enum import Enum
from collections import deque

import numpy as np

from main.config import GRAB_THRESHOLD, RELEASE_THRESHOLD


# ── Gesture Enum ──────────────────────────────────────────────────────────────

class Gesture(Enum):
    NONE         = "none"
    OPEN_HAND    = "open_hand"
    FIST         = "fist"
    GRAB         = "grab"
    RELEASE      = "release"
    PEACE        = "peace"
    THUMBS_UP    = "thumbs_up"
    POINT_UP     = "point_up"
    POINT_DOWN   = "point_down"
    POINT_LEFT   = "point_left"
    POINT_RIGHT  = "point_right"
    POINT_FWD    = "point_fwd"
    OK_SIGN      = "ok_sign"
    POINT        = "point"
    ROTATE_CW    = "rotate_clockwise"
    ROTATE_CCW   = "rotate_counterclockwise"


class GestureRecognizer:
    """
    Orientation-independent gesture recognizer with 3-frame debounce.
    Uses DISTANCE-BASED finger extension detection.
    """

    def __init__(
        self,
        grab_threshold:    float = GRAB_THRESHOLD,
        release_threshold: float = RELEASE_THRESHOLD,
    ) -> None:
        # Use calibrated thresholds directly (already optimized from user's hand data)
        self.grab_threshold    = grab_threshold
        self.release_threshold = release_threshold
        self.is_grabbing: bool = False
        # Reduce debounce buffer for faster response (3 frames instead of 5)
        self._buffer: deque[Gesture] = deque(maxlen=3)

    # ── Public ────────────────────────────────────────────────────────────────

    def recognize(self, hand_data: dict | None) -> tuple[Gesture, dict]:
        if hand_data is None:
            self._buffer.clear()
            return Gesture.NONE, {}

        lm = hand_data["landmarks"]

        pinch_dist = self._dist(lm, 4, 8)
        hand_angle = self._hand_angle(lm)

        # Classify
        raw = self._classify(lm, pinch_dist)

        # Debounce: 2/3 majority (faster response)
        self._buffer.append(raw)
        gesture = raw
        if len(self._buffer) >= 2:
            counts: dict[Gesture, int] = {}
            for g in self._buffer:
                counts[g] = counts.get(g, 0) + 1
            stable = max(counts, key=counts.get)  # type: ignore
            if counts[stable] >= 2:  # Only need 2 matching frames now
                gesture = stable

        # Build details
        details: dict = {
            "pinch_distance": float(pinch_dist),
            "hand_angle":     float(hand_angle),
            "is_grabbing":    self.is_grabbing,
            "wrist_pos":      lm[0][:2],
            "palm_center":    self._palm_center(lm),
            "pointing_dx":    float(lm[8][0] - lm[5][0]),
            "pointing_dy":    float(lm[8][1] - lm[5][1]),
        }

        return gesture, details

    def reset(self) -> None:
        self.is_grabbing = False
        self._buffer.clear()

    # ── Core classifier ───────────────────────────────────────────────────────

    def _classify(self, lm: list[tuple], pinch_dist: float) -> Gesture:
        # Compute finger extension states (orientation-independent)
        thumb_ext  = self._thumb_extended(lm)
        index_ext  = self._finger_extended(lm, 8, 6, 5)
        middle_ext = self._finger_extended(lm, 12, 10, 9)
        ring_ext   = self._finger_extended(lm, 16, 14, 13)
        pinky_ext  = self._finger_extended(lm, 20, 18, 17)

        n_fingers = sum([index_ext, middle_ext, ring_ext, pinky_ext])

        # ── 0. GRAB / RELEASE (pinch hysteresis) ─────────────────────────
        if pinch_dist < self.grab_threshold:
            if not self.is_grabbing:
                self.is_grabbing = True
            return Gesture.GRAB

        if self.is_grabbing and pinch_dist > self.release_threshold:
            self.is_grabbing = False
            return Gesture.RELEASE

        # ── 1. FIST — no fingers extended ────────────────────────────────
        if n_fingers == 0 and not thumb_ext:
            return Gesture.FIST

        # ── 2. THUMBS_UP — thumb extended, no other fingers ─────────────
        if thumb_ext and n_fingers == 0:
            return Gesture.THUMBS_UP

        # ── 3. OK_SIGN — thumb+index close, other 3 extended ────────────
        if (pinch_dist < self.grab_threshold * 1.5
            and middle_ext and ring_ext and pinky_ext):
            return Gesture.OK_SIGN

        # ── 4. PEACE — index + middle extended, ring + pinky curled ──────
        if index_ext and middle_ext and not ring_ext and not pinky_ext:
            return Gesture.PEACE

        # ── 5. POINT — index only extended ───────────────────────────────
        if index_ext and not middle_ext and not ring_ext and not pinky_ext:
            return self._pointing_direction(lm)

        # ── 6. OPEN_HAND — 3+ fingers extended ──────────────────────────
        if n_fingers >= 3:
            return Gesture.OPEN_HAND

        # ── 7. NONE ──────────────────────────────────────────────────────
        return Gesture.NONE

    # ── DISTANCE-BASED finger detection ───────────────────────────────────────
    # These work at ANY hand orientation because they measure distances,
    # not y-axis positions.

    @staticmethod
    def _finger_extended(lm: list[tuple], tip: int, pip: int, mcp: int) -> bool:
        """
        True if finger is extended (works at any orientation).
        
        Uses tip-to-mcp distance vs pip-to-mcp distance.
        If tip is farther from MCP than PIP is, finger is extended.
        """
        mcp_pos = lm[mcp]
        tip_to_mcp = math.hypot(lm[tip][0] - mcp_pos[0], lm[tip][1] - mcp_pos[1])
        pip_to_mcp = math.hypot(lm[pip][0] - mcp_pos[0], lm[pip][1] - mcp_pos[1])
        # Finger is extended if tip is farther from MCP than PIP is
        # Use 1.3 threshold: tip must be 30% farther than pip for "extended"
        return tip_to_mcp > pip_to_mcp * 1.3

    @staticmethod
    def _thumb_extended(lm: list[tuple]) -> bool:
        """
        True if thumb is extended.
        Compare thumb tip (4) distance from wrist vs thumb IP (3) from wrist.
        """
        wrist = lm[0]
        tip_dist = math.hypot(lm[4][0] - wrist[0], lm[4][1] - wrist[1])
        ip_dist  = math.hypot(lm[3][0] - wrist[0], lm[3][1] - wrist[1])
        # Thumb extended if tip is farther from wrist than IP joint
        return tip_dist > ip_dist * 1.15

    @staticmethod
    def _dist(lm: list[tuple], a: int, b: int) -> float:
        dx = lm[a][0] - lm[b][0]
        dy = lm[a][1] - lm[b][1]
        return math.sqrt(dx * dx + dy * dy)

    @staticmethod
    def _pointing_direction(lm: list[tuple]) -> Gesture:
        """Detect which way the index finger points using tip→mcp vector."""
        dx = lm[8][0] - lm[5][0]
        dy = lm[8][1] - lm[5][1]

        # Need a minimum vector length to be confident
        length = math.sqrt(dx * dx + dy * dy)
        if length < 5:  # Reduced threshold for better sensitivity
            return Gesture.POINT_UP  # default

        # Add 20% bias to make diagonal gestures easier to trigger
        if abs(dy) > abs(dx) * 0.8:  # Favor vertical
            return Gesture.POINT_UP if dy < 0 else Gesture.POINT_DOWN
        elif abs(dx) > abs(dy) * 0.8:  # Favor horizontal
            return Gesture.POINT_LEFT if dx < 0 else Gesture.POINT_RIGHT
        else:
            # Diagonal - pick strongest component
            if abs(dy) > abs(dx):
                return Gesture.POINT_UP if dy < 0 else Gesture.POINT_DOWN
            else:
                return Gesture.POINT_LEFT if dx < 0 else Gesture.POINT_RIGHT

    def _hand_angle(self, lm: list[tuple]) -> float:
        wrist = np.array(lm[0][:2], dtype=float)
        middle_mcp = np.array(lm[9][:2], dtype=float)
        delta = middle_mcp - wrist
        return float(np.degrees(np.arctan2(delta[1], delta[0]))) + 90.0

    def _palm_center(self, lm: list[tuple]) -> tuple[int, int]:
        ids = [0, 5, 9, 13, 17]
        x = int(np.mean([lm[i][0] for i in ids]))
        y = int(np.mean([lm[i][1] for i in ids]))
        return x, y
