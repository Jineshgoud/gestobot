"""
robotic_arm/arm_renderer.py
============================
Draws the robotic arm onto a Pygame surface.

Rules
-----
- No pygame.init() calls here — caller owns the Pygame lifecycle.
- No config constants read at module-level inside draw() — safe for headless import.
- DEBUG_MODE flag checked at draw-time (not import-time) so it can be toggled at runtime.
"""

from __future__ import annotations

import math

import pygame

from ..main import config as _cfg
from .arm_model import RoboticArm


# ── Colour palette ────────────────────────────────────────────────────────────

_SEG_COLORS: list[tuple[int, int, int]] = [
    (70,  130, 230),   # segment 0 — shoulder  (blue)
    (50,  180, 220),   # segment 1 — elbow     (cyan)
    (40,  200, 160),   # segment 2 — wrist     (teal)
]

_JOINT_COLOR:          tuple[int, int, int] = (255, 200,  50)   # gold
_SHADOW_COLOR:         tuple[int, int, int] = ( 20,  20,  30)
_END_EFF_COLOR:        tuple[int, int, int] = (255, 255, 255)
_GRIPPER_OPEN_COLOR:   tuple[int, int, int] = ( 80, 220,  80)   # green
_GRIPPER_CLOSED_COLOR: tuple[int, int, int] = (220,  60,  60)   # red
_GRIPPER_HOLD_COLOR:   tuple[int, int, int] = (220, 180,  40)   # yellow

_SEGMENT_WIDTH  = 8    # px — main segment line width
_SHADOW_OFFSET  = 6    # px — shadow shift
_JOINT_RADIUS   = 9    # px
_END_EFF_RADIUS = 6    # px
_FINGER_WIDTH   = 5    # px


class ArmRenderer:
    """Stateless renderer — all state lives in the RoboticArm passed to draw()."""
    
    def __init__(self):
        """Initialize renderer with cached font for debug display."""
        self._debug_font = None

    # ── Public ────────────────────────────────────────────────────────────────

    def draw(self, surface: pygame.Surface, arm: RoboticArm) -> None:
        """
        Render the complete arm onto *surface*.

        Draw order (painter's algorithm — back to front):
        1. Shadow
        2. Base platform
        3. Arm segments
        4. Joint circles (with glow)
        5. Gripper fingers
        6. End-effector dot
        7. Debug labels (if DEBUG_MODE)
        """
        positions = arm.joint_positions
        if len(positions) < 2:
            return

        self._draw_shadow(surface, positions)
        self._draw_base(surface, arm.base_x, arm.base_y)
        self._draw_segments(surface, positions)
        self._draw_joints(surface, positions)
        self._draw_gripper(surface, arm)
        self._draw_end_effector(surface, arm.end_effector)

        if _cfg.DEBUG_MODE:
            self._draw_debug(surface, arm)

    # ── Private helpers ───────────────────────────────────────────────────────

    def _draw_shadow(
        self,
        surface: pygame.Surface,
        positions: list[tuple[int, int]],
    ) -> None:
        o = _SHADOW_OFFSET
        shadow_pos = [(p[0] + o, p[1] + o) for p in positions]
        for i in range(len(shadow_pos) - 1):
            pygame.draw.line(
                surface, _SHADOW_COLOR,
                shadow_pos[i], shadow_pos[i + 1],
                _SEGMENT_WIDTH + 4,
            )

    def _draw_base(
        self,
        surface: pygame.Surface,
        x: int,
        y: int,
    ) -> None:
        # Rectangular mount
        rect = pygame.Rect(x - 40, y - 5, 80, 30)
        pygame.draw.rect(surface, (60, 60, 70), rect, border_radius=5)
        pygame.draw.rect(surface, (100, 100, 110), rect, width=2, border_radius=5)
        # Centre pivot
        pygame.draw.circle(surface, (80, 80, 90), (x, y), 14)
        pygame.draw.circle(surface, _JOINT_COLOR,  (x, y),  8)

    def _draw_segments(
        self,
        surface: pygame.Surface,
        positions: list[tuple[int, int]],
    ) -> None:
        for i in range(len(positions) - 1):
            color  = _SEG_COLORS[i % len(_SEG_COLORS)]
            darker = tuple(max(0, c - 40) for c in color)
            start, end = positions[i], positions[i + 1]
            w = max(4, _SEGMENT_WIDTH - i * 2)    # taper toward wrist

            # Draw darker outline first, then fill colour on top
            pygame.draw.line(surface, darker, start, end, w + 2)
            pygame.draw.line(surface, color,  start, end, w)

    def _draw_joints(
        self,
        surface: pygame.Surface,
        positions: list[tuple[int, int]],
    ) -> None:
        for i, pos in enumerate(positions):
            r = max(4, _JOINT_RADIUS - i)

            # Soft glow via translucent surface
            glow_size = r * 4
            glow_surf = pygame.Surface((glow_size, glow_size), pygame.SRCALPHA)
            pygame.draw.circle(
                glow_surf,
                (*_JOINT_COLOR, 30),
                (glow_size // 2, glow_size // 2),
                glow_size // 2,
            )
            surface.blit(
                glow_surf,
                (pos[0] - glow_size // 2, pos[1] - glow_size // 2),
            )

            pygame.draw.circle(surface, _JOINT_COLOR,        (int(pos[0]), int(pos[1])), r)
            pygame.draw.circle(surface, (200, 160, 30),      (int(pos[0]), int(pos[1])), r, width=2)

    def _draw_gripper(
        self,
        surface: pygame.Surface,
        arm: RoboticArm,
    ) -> None:
        finger1, finger2 = arm.get_gripper_points()
        if finger1 is None:
            return

        # Pick colour by state
        if arm.held_object is not None:
            color = _GRIPPER_HOLD_COLOR
        elif arm.gripper_openness < 0.3:
            color = _GRIPPER_CLOSED_COLOR
        else:
            color = _GRIPPER_OPEN_COLOR

        for finger in (finger1, finger2):
            base = (int(finger[0][0]), int(finger[0][1]))
            tip  = (int(finger[1][0]), int(finger[1][1]))
            pygame.draw.line(surface, color, base, tip, _FINGER_WIDTH)
            pygame.draw.circle(surface, color, tip, 4)

    def _draw_end_effector(
        self,
        surface: pygame.Surface,
        pos: tuple[int, int],
    ) -> None:
        pygame.draw.circle(surface, _END_EFF_COLOR, (int(pos[0]), int(pos[1])), _END_EFF_RADIUS)

        # Small crosshair
        x, y = int(pos[0]), int(pos[1])
        s = 10
        pygame.draw.line(surface, (180, 180, 180), (x - s, y), (x + s, y), 1)
        pygame.draw.line(surface, (180, 180, 180), (x, y - s), (x, y + s), 1)

    def _draw_debug(
        self,
        surface: pygame.Surface,
        arm: RoboticArm,
    ) -> None:
        # Cache font on first use
        if self._debug_font is None:
            self._debug_font = pygame.font.SysFont("consolas", 13)
        
        font = self._debug_font
        y_off = 10

        for name, joint in arm.joints.items():
            txt = font.render(f"{name}: {joint.angle:+.1f}°", True, (160, 200, 160))
            surface.blit(txt, (10, y_off))
            y_off += 16

        # End-effector coords
        ex, ey = arm.end_effector
        txt = font.render(f"EE: ({ex}, {ey})", True, (160, 200, 160))
        surface.blit(txt, (10, y_off))
        y_off += 16

        # Gripper %
        txt = font.render(f"Gripper: {arm.gripper_openness:.0%}", True, (160, 200, 160))
        surface.blit(txt, (10, y_off))

        # Draw joint labels next to each joint circle
        for i, pos in enumerate(arm.joint_positions[1:], start=1):
            name  = list(arm.joints.keys())[i - 1]
            angle = list(arm.joints.values())[i - 1].angle
            lbl   = font.render(f"{angle:+.0f}°", True, (240, 240, 100))
            surface.blit(lbl, (int(pos[0]) + 12, int(pos[1]) - 8))
