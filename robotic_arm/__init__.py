"""
robotic_arm package.

Exports
-------
RoboticArm, Joint  — importable without pygame (pure math/dataclass)
ArmRenderer        — requires pygame; imported lazily to keep tests clean
"""

from __future__ import annotations

from robotic_arm.arm_model import RoboticArm, Joint


def get_renderer():
    """Return ArmRenderer class. Call this only after pygame.init()."""
    from robotic_arm.arm_renderer import ArmRenderer  # noqa: PLC0415
    return ArmRenderer


__all__ = ["RoboticArm", "Joint", "get_renderer"]
