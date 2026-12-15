"""
hand_tracking/pose_tracker.py
=============================
MediaPipe Pose wrapper using Tasks API (as required by Python 3.12).
Extracts shoulder, elbow, and wrist coordinates for the right and left arms.
"""

from __future__ import annotations
import os
import cv2
import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision as mp_vision

_POSE_MODEL_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "pose_landmarker.task",
)

class PoseTracker:
    def __init__(self) -> None:
        if not os.path.exists(_POSE_MODEL_PATH):
            raise FileNotFoundError(f"Pose model not found at: {_POSE_MODEL_PATH}")

        # Use lite model via the provided .task file
        opts = mp_vision.PoseLandmarkerOptions(
            base_options = mp_python.BaseOptions(model_asset_path=_POSE_MODEL_PATH),
            running_mode = mp_vision.RunningMode.VIDEO,
            min_pose_detection_confidence = 0.5,
            min_pose_presence_confidence  = 0.5,
            min_tracking_confidence       = 0.5,
        )
        self.pose = mp_vision.PoseLandmarker.create_from_options(opts)
        self._frame_ts_ms = 0

    def process_frame(self, frame) -> dict | None:
        """
        Returns a dictionary of relevant pose landmarks or None if no person is found.
        Expects a BGR frame (mirrored).
        """
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        
        self._frame_ts_ms += 33
        results = self.pose.detect_for_video(mp_img, self._frame_ts_ms)

        if not results.pose_landmarks:
            return None

        lm = results.pose_landmarks[0]
        h, w = frame.shape[:2]

        # Since the frame is mirrored horizontally, the person's physical right arm
        # appears on the visual RIGHT side of the image. MediaPipe designates visual
        # right side joints as 'Left' (indices 11, 13, 15).
        return {
            "right_shoulder": (lm[11].x * w, lm[11].y * h),
            "right_elbow":    (lm[13].x * w, lm[13].y * h),
            "right_wrist":    (lm[15].x * w, lm[15].y * h),
            "left_shoulder":  (lm[12].x * w, lm[12].y * h),
            "left_elbow":     (lm[14].x * w, lm[14].y * h),
            "left_wrist":     (lm[16].x * w, lm[16].y * h),
            "visibility": {
                "right_elbow": lm[13].visibility,
                "right_wrist": lm[15].visibility
            }
        }

    def release(self) -> None:
        self.pose.close()
