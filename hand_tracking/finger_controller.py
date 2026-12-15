"""
hand_tracking/finger_controller.py
==================================
Direct finger-to-robot joint mapping control.

Maps your finger joints (MCP, PIP, TIP) to robot arm joints.
- Index finger controls the arm
- Pinch distance controls gripper force
- Press 'S' key to toggle between finger mode and gesture mode
"""

import numpy as np
from collections import deque

class FingerController:
    """
    Direct finger joint mapping to robot arm.
    Toggle with 'S' key.
    """
    
    def __init__(self):
        self.mode = "gesture"  # "gesture" or "finger"
        
        # Smoothing buffers for angles
        self.shoulder_buffer = deque(maxlen=5)
        self.elbow_buffer = deque(maxlen=5)
        self.wrist_buffer = deque(maxlen=5)
        
    def toggle_mode(self):
        """Toggle between gesture and finger mode"""
        self.mode = "finger" if self.mode == "gesture" else "gesture"
        # Clear buffers on mode change
        self.shoulder_buffer.clear()
        self.elbow_buffer.clear()
        self.wrist_buffer.clear()
        return self.mode
        
    def process(self, hand_data: dict | None) -> dict:
        """
        Process hand data and return control commands.
        
        Returns:
            {
                "mode": "gesture" | "finger",
                "finger_angles": [base, shoulder, elbow] or None,
                "gripper_force": 0.0-1.0
            }
        """
        
        if hand_data is None:
            return {
                "mode": self.mode,
                "finger_angles": None,
                "gripper_force": 0.0
            }
        
        # Calculate gripper force from pinch distance
        lm = hand_data["landmarks"]
        pinch_dist = np.linalg.norm(np.array(lm[4][:2]) - np.array(lm[8][:2]))
        
        # Map pinch: 15px (tight) -> 1.0 force, 170px (loose) -> 0.0 force
        gripper_force = np.clip(1.0 - (pinch_dist - 15) / 155, 0.0, 1.0)
        
        # Calculate finger angles if in finger mode
        finger_angles = None
        if self.mode == "finger":
            finger_angles = self._calculate_finger_angles(lm)
        
        return {
            "mode": self.mode,
            "finger_angles": finger_angles,
            "gripper_force": gripper_force
        }
    
    def _calculate_finger_angles(self, lm: list[tuple]) -> list[float]:
        """
        Calculate robot arm angles using stable hand anchoring and relative segment bends.
        """
        wrist = np.array(lm[0][:2])
        mcp = np.array(lm[5][:2])
        pip = np.array(lm[6][:2])
        dip = np.array(lm[7][:2])
        tip = np.array(lm[8][:2])
        
        # Helper to get stable absolute angles in OpenCV (Y-axis is down, so we invert it)
        # Returns: 0=Right, 90=Up, 180=Left, -90=Down
        def get_abs_angle(p1, p2):
            return np.degrees(np.arctan2(-(p2[1] - p1[1]), p2[0] - p1[0]))
        
        # 1. SHOULDER (Base): Anchored to the Palm (Wrist -> MCP)
        # This prevents the wild swings when the finger curls towards the camera.
        a_base = get_abs_angle(wrist, mcp)
        shoulder_angle = np.clip(a_base, -90, 135)
        
        self.shoulder_buffer.append(shoulder_angle)
        shoulder_angle = np.mean(self.shoulder_buffer)
        
        # Get absolute angles of the actual finger segments
        a_prox = get_abs_angle(mcp, pip)
        a_inter = get_abs_angle(pip, dip)
        a_dist = get_abs_angle(dip, tip)
        
        # 2. ELBOW: Relative bend between proximal and intermediate segments
        elbow_angle = a_inter - a_prox
        # Normalize to strictly stay within -180 to 180 safely
        elbow_angle = (elbow_angle + 180) % 360 - 180
        elbow_angle = np.clip(elbow_angle, -135, 0)
        
        self.elbow_buffer.append(elbow_angle)
        elbow_angle = np.mean(self.elbow_buffer)
        
        # 3. WRIST: Relative bend between intermediate and distal segments
        wrist_angle = a_dist - a_inter
        wrist_angle = (wrist_angle + 180) % 360 - 180
        wrist_angle = np.clip(wrist_angle, -90, 90)
        
        self.wrist_buffer.append(wrist_angle)
        wrist_angle = np.mean(self.wrist_buffer)
        
        return [shoulder_angle, elbow_angle, wrist_angle]
