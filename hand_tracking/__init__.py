"""
hand_tracking package

Exports modules for processing camera frames into hand gestures and commands.
"""

from hand_tracking.kalman_filter import KalmanFilter2D
from hand_tracking.tracker import HandTracker
from hand_tracking.gesture_recognizer import GestureRecognizer, Gesture
from hand_tracking.dual_hand_controller import DualHandController
from hand_tracking.single_hand_controller import SingleHandController
from hand_tracking.pose_tracker import PoseTracker
from hand_tracking.arm_pose_controller import ArmPoseController

__all__ = [
    "KalmanFilter2D",
    "HandTracker",
    "GestureRecognizer",
    "Gesture",
    "DualHandController",
    "SingleHandController",
    "PoseTracker",
    "ArmPoseController",
]
