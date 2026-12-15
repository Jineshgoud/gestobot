"""
robotic_arm/arm_model.py
========================
Joint dataclass and 6-DOF RoboticArm model with forward kinematics.

Consumes the locked commands dict from dual_hand_controller.py:
    arm_x, arm_y, arm_z       → normalised −1…+1
    arm_rotation              → degrees (base joint)
    wrist_rotation            → degrees (wrist_pitch joint)
    gripper_open              → 0.0 closed … 1.0 fully open
    grab_triggered            → bool (handled by PhysicsEngine, not here)
    release_triggered         → bool (handled by PhysicsEngine, not here)

Joint order (forward kinematics chain):
    BASE  →  SHOULDER  →  ELBOW  →  WRIST_PITCH

Side view:
          ELBOW ─────── WRIST ─── [GRIPPER]
         /
        /
       / SHOULDER
      /
    BASE ═══════ (table)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from ..main.config import ARM_BASE_X, ARM_BASE_Y


# ── Joint ─────────────────────────────────────────────────────────────────────

@dataclass
class Joint:
    """
    A single revolute joint of the robotic arm.

    Angles are in degrees. ``update()`` smoothly steps ``angle``
    toward ``target_angle`` by ``speed`` degrees per frame.
    """

    name:         str
    min_angle:    float                     = -180.0
    max_angle:    float                     =  180.0
    length:       float                     =  100.0   # segment length (px)
    color:        tuple[int, int, int]      = (100, 100, 255)
    speed:        float                     =    5.0   # degrees/frame

    # Runtime state — not constructor params
    angle:        float = field(default=0.0, init=False)
    target_angle: float = field(default=0.0, init=False)

    # ── Public ────────────────────────────────────────────────────────────────

    def set_angle(self, angle: float) -> None:
        """Set target angle, clamped to [min_angle, max_angle]."""
        self.target_angle = float(np.clip(angle, self.min_angle, self.max_angle))

    def update(self) -> None:
        """Step current angle toward target by at most ``speed`` degrees."""
        diff = self.target_angle - self.angle
        if abs(diff) > self.speed:
            self.angle += self.speed * np.sign(diff)
        else:
            self.angle = self.target_angle


# ── RoboticArm ────────────────────────────────────────────────────────────────

class RoboticArm:
    """
    6-DOF virtual robotic arm driven by the commands dict.

    Attributes
    ----------
    joint_positions : list[tuple[int, int]]
        Screen pixel positions of each joint (updated every frame).
    end_effector : tuple[int, int]
        Pixel position of the gripper tip (last element of joint_positions).
    gripper_openness : float
        Current gripper state 0.0 (closed) … 1.0 (open). Smoothed via EMA.
    held_object : Any | None
        Reference to the PhysicsObject currently gripped, or None.
    """

    def __init__(
        self,
        base_x: int = ARM_BASE_X,
        base_y: int = ARM_BASE_Y,
    ) -> None:
        self.base_x = base_x
        self.base_y = base_y

        # Joints keyed by name; order matters for FK chain
        self.joints: dict[str, Joint] = {
            "base": Joint(
                name="Base Rotation",
                min_angle=-90.0, max_angle=90.0,
                length=0.0, color=(80, 80, 80),
            ),
            "shoulder": Joint(
                name="Shoulder",
                min_angle=-90.0, max_angle=135.0,
                length=150.0, color=(50, 50, 200),
            ),
            "elbow": Joint(
                name="Elbow",
                min_angle=-135.0, max_angle=0.0,
                length=130.0, color=(50, 150, 200),
            ),
            "wrist_pitch": Joint(
                name="Wrist Pitch",
                min_angle=-90.0, max_angle=90.0,
                length=60.0, color=(50, 200, 150),
            ),
        }

        # Gripper state
        self.gripper_openness: float  =  1.0   # current (smoothed)
        self._gripper_target:  float  =  1.0   # from commands dict
        self.gripper_length:   float  = 40.0   # px
        self.gripper_max_width: float = 30.0   # px half-spread when fully open

        # Forward-kinematics cache
        self.joint_positions: list[tuple[int, int]] = []
        self.end_effector:    tuple[int, int]        = (base_x, base_y)

        # Object attached to gripper (set / cleared by PhysicsEngine)
        self.held_object = None

    # ── Main update ───────────────────────────────────────────────────────────

    def set_angles(
        self,
        base: float,
        shoulder: float,
        elbow: float,
        wrist: float,
        gripper: float,
    ) -> None:
        """
        Accept servo angles (0-180, center=90) from app.py
        and map them to joint target angles.
        
        Args:
            base: 0-180° (90=center)
            shoulder: 0-180° (90=center)
            elbow: 0-180° (maps to -135 to 0)
            wrist: 0-180° (90=center)
            gripper: 10=open, 73=closed
        """
        # Servo 0-180 → joint degrees (center 90 = 0°)
        self.joints["base"].set_angle(base - 90.0)
        self.joints["shoulder"].set_angle(shoulder - 90.0)
        
        # Elbow: servo 0-180 → joint -135 to 0
        self.joints["elbow"].set_angle(
            ((elbow / 180.0) * 135.0) - 135.0
        )
        
        self.joints["wrist_pitch"].set_angle(wrist - 90.0)
        
        # Gripper: 10=open(1.0), 73=closed(0.0)
        self._gripper_target = 1.0 - (gripper - 10.0) / (73.0 - 10.0)
        self._gripper_target = float(np.clip(self._gripper_target, 0.0, 1.0))
    
    def update(self) -> None:
        """Step all joints toward targets and recalculate FK positions."""
        for joint in self.joints.values():
            joint.update()
        
        # Smooth gripper
        self.gripper_openness += (
            self._gripper_target - self.gripper_openness
        ) * 0.2
        
        self._calculate_positions()

    def update_from_commands(self, commands: dict) -> None:
        # ── Direct angle mode (pose tracking) ─────────────────────────
        if "shoulder_deg" in commands:
            self.joints["base"].set_angle(0.0)   # base locked in 2D mode
            self.joints["shoulder"].set_angle(commands["shoulder_deg"])
            self.joints["elbow"].set_angle(commands["elbow_deg"])
            self.joints["wrist_pitch"].set_angle(0.0)
        else:
            # ── Fallback: old command mapping ─────────────────────────
            self.joints["base"].set_angle(commands.get("arm_x", 0.0) * 90.0)
            self.joints["shoulder"].set_angle(
                45.0 + commands.get("arm_y", 0.0) * 90.0)
            self.joints["elbow"].set_angle(
                -45.0 + commands.get("arm_z", 0.0) * 45.0)
            self.joints["wrist_pitch"].set_angle(0.0)

        self._gripper_target = float(commands.get("gripper_open", 1.0))

        for joint in self.joints.values():
            joint.update()

        self.gripper_openness += (self._gripper_target - self.gripper_openness) * 0.2
        self._calculate_positions()

    # ── Forward Kinematics ────────────────────────────────────────────────────

    def _calculate_positions(self) -> list[tuple[int, int]]:
        """
        Compute pixel position of every joint by walking the FK chain.

        The arm starts pointing straight up (−90° in screen coords where
        y increases downward), then each joint's angle is added cumulatively.
        """
        positions: list[tuple[int, int]] = [(self.base_x, self.base_y)]
        cumulative_angle: float = -90.0   # start pointing up
        x: float = float(self.base_x)
        y: float = float(self.base_y)

        for name in ("shoulder", "elbow", "wrist_pitch"):
            joint = self.joints[name]
            cumulative_angle += joint.angle
            rad = math.radians(cumulative_angle)
            x += joint.length * math.cos(rad)
            y += joint.length * math.sin(rad)
            positions.append((int(x), int(y)))

        self.joint_positions = positions
        self.end_effector    = positions[-1]
        return positions

    # ── Gripper geometry ──────────────────────────────────────────────────────

    def get_gripper_points(
        self,
    ) -> tuple[
        tuple[tuple[float, float], tuple[float, float]] | None,
        tuple[tuple[float, float], tuple[float, float]] | None,
    ]:
        """
        Calculate the two finger-line endpoints for rendering.

        Returns
        -------
        (finger1, finger2) where each finger is ((base_x,base_y),(tip_x,tip_y)),
        or (None, None) if positions haven't been calculated yet.
        """
        if len(self.joint_positions) < 2:
            return None, None

        ex, ey = self.end_effector
        prev   = self.joint_positions[-2]

        dx = ex - prev[0]
        dy = ey - prev[1]
        length = math.sqrt(dx * dx + dy * dy)

        if length == 0:
            return None, None

        # Unit direction and perpendicular
        nx, ny = dx / length, dy / length   # along segment
        px, py = -ny, nx                    # perpendicular

        width = self.gripper_max_width * self.gripper_openness
        gl    = self.gripper_length

        finger1 = (
            (ex + px * width,            ey + py * width),
            (ex + nx * gl + px * width,  ey + ny * gl + py * width),
        )
        finger2 = (
            (ex - px * width,            ey - py * width),
            (ex + nx * gl - px * width,  ey + ny * gl - py * width),
        )
        return finger1, finger2

    # ── Grab helpers (called by PhysicsEngine) ────────────────────────────────

    def can_grab(self, object_pos: tuple[float, float], threshold: float = 40.0) -> bool:
        """Return True if end_effector is within *threshold* px of object_pos."""
        ex, ey = self.end_effector
        ox, oy = object_pos
        return math.hypot(ex - ox, ey - oy) < threshold

    def grab_object(self, obj: object) -> None:
        """Attach a PhysicsObject to this arm."""
        self.held_object = obj

    def release_object(self) -> object | None:
        """Detach and return the held object (None if nothing held)."""
        released         = self.held_object
        self.held_object = None
        return released
