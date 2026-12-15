"""
hand_tracking/tracker.py
========================
MediaPipe Hand Landmarker (Task API) — compatible with mediapipe >= 0.10.

Replaces the legacy mp.solutions.hands API (removed in 0.10.x).

Interface (unchanged — locked)
-------------------------------
Input : BGR numpy array (already flipped with cv2.flip)
Output: (annotated_frame, hands_data)

hands_data schema
-----------------
{
    'left'  : { landmarks, wrist, thumb_tip, index_tip, middle_tip,
                ring_tip, pinky_tip, index_mcp, middle_mcp, confidence } | None,
    'right' : same | None,
    'num_hands': int,
}

Note on model file
------------------
Requires 'hand_landmarker.task' in the GestoBot root directory.
Download once with:
  curl -L -o hand_landmarker.task https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task
"""

from __future__ import annotations

import os
import cv2
import numpy as np
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision

from main.config import (
    DETECTION_CONFIDENCE,
    TRACKING_CONFIDENCE,
    MAX_HANDS,
    FRAME_WIDTH,
    FRAME_HEIGHT,
)
from hand_tracking.kalman_filter import KalmanFilter2D

# Landmark index constants
_WRIST      = 0
_THUMB_TIP  = 4
_INDEX_TIP  = 8
_MIDDLE_TIP = 12
_RING_TIP   = 16
_PINKY_TIP  = 20
_INDEX_MCP  = 5
_MIDDLE_MCP = 9

# Model files (in GestoBot root, one level above main/)
_HAND_MODEL_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "hand_landmarker.task",
)

_POSE_MODEL_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "pose_landmarker.task",
)

# Drawing colours
_CONNECTION_COLOR = (0, 200, 100)
_LANDMARK_COLOR   = (255, 220, 50)


class HandTracker:
    """
    Wraps MediaPipe HandLandmarker (Task API) for dual-hand landmark detection.

    The returned hands_data dict is identical to the legacy solutions-API version
    so all downstream modules (GestureRecognizer, DualHandController) are unaffected.
    """

    # Connections between landmarks (same as legacy HAND_CONNECTIONS)
    _CONNECTIONS: list[tuple[int, int]] = [
        (0,1),(1,2),(2,3),(3,4),         # thumb
        (0,5),(5,6),(6,7),(7,8),         # index
        (0,9),(9,10),(10,11),(11,12),    # middle
        (0,13),(13,14),(14,15),(15,16),  # ring
        (0,17),(17,18),(18,19),(19,20),  # pinky
        (5,9),(9,13),(13,17),            # palm
    ]

    def __init__(
        self,
        max_hands:            int   = MAX_HANDS,
        detection_confidence: float = DETECTION_CONFIDENCE,
        tracking_confidence:  float = TRACKING_CONFIDENCE,
    ) -> None:
        if not os.path.exists(_HAND_MODEL_PATH):
            raise FileNotFoundError(f"Hand model not found at: {_HAND_MODEL_PATH}")
            
        if not os.path.exists(_POSE_MODEL_PATH):
            raise FileNotFoundError(f"Pose model not found at: {_POSE_MODEL_PATH}")

        # Hands Setup
        hand_opts = mp_vision.HandLandmarkerOptions(
            base_options           = mp_python.BaseOptions(model_asset_path=_HAND_MODEL_PATH),
            running_mode           = mp_vision.RunningMode.VIDEO,
            num_hands              = max_hands,
            min_hand_detection_confidence = detection_confidence,
            min_hand_presence_confidence  = detection_confidence,
            min_tracking_confidence       = tracking_confidence,
        )
        self._hand_landmarker = mp_vision.HandLandmarker.create_from_options(hand_opts)
        
        # Pose Setup (for elbows)
        pose_opts = mp_vision.PoseLandmarkerOptions(
            base_options           = mp_python.BaseOptions(model_asset_path=_POSE_MODEL_PATH),
            running_mode           = mp_vision.RunningMode.VIDEO,
            min_pose_detection_confidence = detection_confidence,
            min_pose_presence_confidence  = detection_confidence,
            min_tracking_confidence       = tracking_confidence,
        )
        self._pose_landmarker = mp_vision.PoseLandmarker.create_from_options(pose_opts)
        self._frame_ts_ms: int = 0   # monotonically increasing timestamp (VIDEO mode)

        # One Kalman filter per hand
        self._kalman: dict[str, KalmanFilter2D] = {
            "left":  KalmanFilter2D(),
            "right": KalmanFilter2D(),
        }

        self._frame_width  = FRAME_WIDTH
        self._frame_height = FRAME_HEIGHT

    # ── Public API ────────────────────────────────────────────────────────────

    def process_frame(
        self, frame: np.ndarray
    ) -> tuple[np.ndarray, dict]:
        """
        Detect hands in one BGR camera frame.

        Parameters
        ----------
        frame : np.ndarray
            BGR image, already mirrored with cv2.flip(raw, 1).

        Returns
        -------
        (annotated_frame, hands_data)
        """
        self._frame_height, self._frame_width = frame.shape[:2]

        # Convert BGR → RGB for MediaPipe
        rgb    = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)

        # Increment timestamp (VIDEO mode requires strictly increasing values)
        self._frame_ts_ms += 33   # ≈30 fps

        # Detect hands and pose
        hand_res = self._hand_landmarker.detect_for_video(mp_img, self._frame_ts_ms)
        pose_res = self._pose_landmarker.detect_for_video(mp_img, self._frame_ts_ms)

        hands_data: dict = {"left": None, "right": None, "num_hands": 0}
        annotated   = frame.copy()
        
        # Dictionary to store elbow positions: {"left": (x,y,z), "right": (x,y,z)}
        elbows: dict[str, tuple[int, int, float] | None] = {"left": None, "right": None}
        
        # ── Parse pose for elbows ─────────────────────────────────────────────
        if pose_res.pose_landmarks:
            pose_lms = pose_res.pose_landmarks[0]
            # Pose labels are from camera POV. Left elbow is 13, Right is 14.
            # Because we flipped the frame, the person's right elbow is on the right side of the image (index 13 in original, flipped to 14?)
            # Actually, MediaPipe returns mirrored points. The visual left elbow is index 13, visual right elbow is 14.
            # So index 13 is the user's LEFT elbow (mirror swapped). Index 14 is user's RIGHT elbow.
            l_elbow = pose_lms[13]
            r_elbow = pose_lms[14]
            elbows["left"] = (int(l_elbow.x * self._frame_width), int(l_elbow.y * self._frame_height), l_elbow.z)
            elbows["right"] = (int(r_elbow.x * self._frame_width), int(r_elbow.y * self._frame_height), r_elbow.z)

        if hand_res.hand_landmarks:
            n = len(hand_res.hand_landmarks)
            hands_data["num_hands"] = n

            for i, (hand_lms, handedness_list) in enumerate(
                zip(hand_res.hand_landmarks, hand_res.handedness)
            ):
                # ── Handedness mirror-correction ──────────────────────────────
                # Task API labels from camera POV; we've flipped the frame, so swap.
                mp_label   = handedness_list[0].category_name   # "Left" | "Right"
                user_label = "right" if mp_label == "Left" else "left"
                confidence = handedness_list[0].score

                # ── Convert normalised → pixel coords ─────────────────────────
                landmarks: list[tuple[int, int, float]] = []
                for lm in hand_lms:
                    x = int(lm.x * self._frame_width)
                    y = int(lm.y * self._frame_height)
                    landmarks.append((x, y, lm.z))

                # ── Smooth wrist with Kalman filter ───────────────────────────
                wx, wy = self._kalman[user_label].update(
                    landmarks[_WRIST][0], landmarks[_WRIST][1]
                )

                hand_info: dict = {
                    "landmarks":  landmarks,
                    "wrist":      (wx, wy, landmarks[_WRIST][2]),
                    "elbow":      elbows[user_label],
                    "thumb_tip":  landmarks[_THUMB_TIP],
                    "index_tip":  landmarks[_INDEX_TIP],
                    "middle_tip": landmarks[_MIDDLE_TIP],
                    "ring_tip":   landmarks[_RING_TIP],
                    "pinky_tip":  landmarks[_PINKY_TIP],
                    "index_mcp":  landmarks[_INDEX_MCP],
                    "middle_mcp": landmarks[_MIDDLE_MCP],
                    "confidence": float(confidence),
                }
                hands_data[user_label] = hand_info

                # ── Draw skeleton on frame ────────────────────────────────────
                self._draw_landmarks(annotated, landmarks)

        else:
            # Hand lost — reset Kalman to avoid velocity bleed
            for kf in self._kalman.values():
                kf.reset()

        return annotated, hands_data

    def get_finger_distance(
        self,
        hand_data: dict | None,
        finger1_idx: int,
        finger2_idx: int,
    ) -> float:
        """Euclidean pixel distance between two landmark indices."""
        if hand_data is None:
            return float("inf")
        lm = hand_data["landmarks"]
        p1 = np.array(lm[finger1_idx][:2], dtype=float)
        p2 = np.array(lm[finger2_idx][:2], dtype=float)
        return float(np.linalg.norm(p1 - p2))

    def release(self) -> None:
        """Release MediaPipe resources. Call on app quit."""
        self._hand_landmarker.close()
        self._pose_landmarker.close()

    # ── Private ───────────────────────────────────────────────────────────────

    def _draw_landmarks(
        self,
        frame: np.ndarray,
        landmarks: list[tuple[int, int, float]],
    ) -> None:
        """Draw connections then landmark dots on *frame* in-place."""
        for s, e in self._CONNECTIONS:
            p1 = (landmarks[s][0], landmarks[s][1])
            p2 = (landmarks[e][0], landmarks[e][1])
            cv2.line(frame, p1, p2, _CONNECTION_COLOR, 2)

        for x, y, _ in landmarks:
            cv2.circle(frame, (x, y), 4, _LANDMARK_COLOR, -1)
