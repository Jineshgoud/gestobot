"""
hand_tracking/arm_pose_controller.py
======================================
Maps real human arm angles to robot arm joint angles.
Logic:
  - upper_arm_angle = atan2(elbow.y - shoulder.y, elbow.x - shoulder.x)
    This gives the angle of YOUR upper arm in screen space.
  - forearm_bend = angle between upper arm vector and forearm vector
    This gives how much YOUR elbow is bent.
  - These angles map DIRECTLY to robot shoulder and elbow joints.
  - NO position IK. NO target_x/target_y.
"""

from __future__ import annotations
import math

class ArmPoseController:
    def __init__(self, frame_width=640, frame_height=480) -> None:
        self.frame_width = frame_width
        self.frame_height = frame_height
        self.alpha = 0.35            # EMA smoothing factor
        self._prev_shoulder = 60.0   # degrees — robot shoulder default
        self._prev_elbow = -45.0     # degrees — robot elbow default

    def process(self, pose_data: dict | None, hand_commands: dict) -> dict:
        # Always start with locked interface keys
        commands = {
            "arm_x": 0.0,
            "arm_y": 0.0,
            "arm_z": 0.0,
            "arm_rotation": 0.0,
            "wrist_rotation": 0.0,
            "gripper_open":     hand_commands.get("gripper_open", 1.0),
            "grab_triggered":   hand_commands.get("grab_triggered", False),
            "release_triggered":hand_commands.get("release_triggered", False),
            "has_left_hand":    hand_commands.get("has_left_hand", False),
            "has_right_hand":   hand_commands.get("has_right_hand", False),
            # Direct joint overrides (new keys — arm_model will read these)
            "shoulder_deg": self._prev_shoulder,
            "elbow_deg":    self._prev_elbow,
        }

        if pose_data is None:
            return commands

        shoulder = pose_data["right_shoulder"]
        elbow    = pose_data["right_elbow"]
        wrist    = pose_data["right_wrist"]

        # ── Shoulder mapping (Wrist X Sweep) ───────────────────────────
        # Using the human shoulder angle made it impossible to reach the far boxes.
        # Instead, we map your wrist's X-position linearly to the robot's shoulder swing.
        # This gives you full horizontal reach across the screen!
        wrist_x = wrist[0]
        norm_x = wrist_x / self.frame_width  # 0.0 (left) to 1.0 (right)
        
        # Sweep robot shoulder from -90 (pointing left) to 90 (pointing right)
        robot_shoulder = -90.0 + (norm_x * 180.0)
        robot_shoulder = max(-90.0, min(90.0, robot_shoulder))

        # ── Forearm vector (elbow → wrist) ─────────────────────────────
        # For the elbow, we keep your brilliant dot/cross product calculation
        # so the robot arm still physically bends identically to your real arm.
        ua_dx = elbow[0] - shoulder[0]
        ua_dy = elbow[1] - shoulder[1]
        fa_dx = wrist[0] - elbow[0]
        fa_dy = wrist[1] - elbow[1]

        # Angle between upper arm and forearm = elbow bend
        # Use cross product and dot product to get signed angle
        dot   = ua_dx*fa_dx + ua_dy*fa_dy
        cross = ua_dx*fa_dy - ua_dy*fa_dx
        elbow_bend_deg = math.degrees(math.atan2(cross, dot))
        # elbow_bend_deg ≈ 0 when arm fully extended
        # elbow_bend_deg ≈ −90 to −130 when elbow bent naturally

        # Map to robot elbow joint range [−135°, 0°]
        robot_elbow = max(-135.0, min(0.0, elbow_bend_deg))

        # ── EMA smoothing ───────────────────────────────────────────────
        a = self.alpha
        smooth_shoulder = a * robot_shoulder + (1-a) * self._prev_shoulder
        smooth_elbow    = a * robot_elbow    + (1-a) * self._prev_elbow

        self._prev_shoulder = smooth_shoulder
        self._prev_elbow    = smooth_elbow

        commands["shoulder_deg"] = smooth_shoulder
        commands["elbow_deg"]    = smooth_elbow

        return commands

    def reset(self) -> None:
        self._prev_shoulder = 60.0
        self._prev_elbow    = -45.0
