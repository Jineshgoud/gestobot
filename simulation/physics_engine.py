"""
simulation/physics_engine.py
UPDATED — SUPER FORGIVING MVP MODE (E key toggles Easy Mode)
"""

import math
import time
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from robotic_arm.arm_model import RoboticArm


class PhysicsObject:
    def __init__(self, x: int, y: int, width: int = 48, height: int = 48,
                 color: tuple = (180, 180, 180), label: str = ""):
        self.pos = [float(x), float(y)]
        self.width = width
        self.height = height
        self.color = color
        self.label = label
        self.is_held = False
        self.is_placed = False
        self.highlight = False

    def draw(self, surface):
        import pygame
        cx, cy = int(self.pos[0]), int(self.pos[1])
        rect = pygame.Rect(cx - self.width//2, cy - self.height//2, self.width, self.height)

        # Stronger highlight in easy mode
        col = tuple(min(255, c + 80) for c in self.color) if self.highlight else self.color
        pygame.draw.rect(surface, col, rect, border_radius=8)
        if self.highlight:
            pygame.draw.rect(surface, (255, 255, 100), rect, width=4, border_radius=8)

        if self.label:
            font = pygame.font.SysFont("segoe ui", 18, bold=True)
            txt = font.render(self.label, True, (255, 255, 255))
            surface.blit(txt, txt.get_rect(center=(cx, cy + 5)))


class TargetZone:
    def __init__(self, x: int, y: int, width: int = 75, height: int = 75,
                 color: tuple = (100, 200, 100, 80), label: str = ""):
        self.pos = [float(x), float(y)]
        self.width = width
        self.height = height
        self.color = color
        self.label = label
        self.is_completed = False

    def draw(self, surface):
        import pygame
        cx, cy = int(self.pos[0]), int(self.pos[1])
        r = self.width // 2
        if self.is_completed:
            pygame.draw.circle(surface, (60, 255, 120), (cx, cy), r + 8, 6)
        else:
            pygame.draw.circle(surface, (100, 200, 100), (cx, cy), r, 4)
            pygame.draw.circle(surface, (*self.color[:3], 60), (cx, cy), r + 12, 2)

        if self.label:
            font = pygame.font.SysFont("segoe ui", 20, bold=True)
            txt = font.render(self.label, True, (255, 255, 255))
            surface.blit(txt, txt.get_rect(center=(cx, cy)))


class PhysicsEngine:
    def __init__(self):
        self.objects = []
        self.targets = []
        self.score = 0
        self.events = []
        self.easy_mode = True   # ← Default ON for MVP (press E to toggle)

    def setup_factory_scene(self):
        self.objects.clear()
        self.targets.clear()
        self.score = 0

        # Bigger, more spaced objects
        cube_xs = [180, 280, 380, 480]
        for i, x in enumerate(cube_xs):
            self.objects.append(PhysicsObject(x, 490, color=[(220,50,50),(50,100,220),(50,200,100),(220,200,50)][i], label="RBGY"[i]))

        # Bigger, more forgiving targets
        zone_xs = [660, 740, 820, 900]
        for i, x in enumerate(zone_xs):
            self.targets.append(TargetZone(x, 490, label="RBGY"[i]))

    def update(self, arm: "RoboticArm", commands: dict):
        self.events = []
        ee = arm.end_effector

        # Highlight nearest object with bigger radius
        grab_threshold = 85 if self.easy_mode else 55
        nearest = None
        min_dist = float('inf')
        for obj in self.objects:
            if obj.is_held or obj.is_placed: continue
            d = math.hypot(ee[0] - obj.pos[0], ee[1] - obj.pos[1])
            obj.highlight = d < grab_threshold
            if d < min_dist:
                min_dist = d
                nearest = obj

        # GRAB
        if commands.get("grab_triggered") and not arm.held_object:
            if nearest and min_dist < grab_threshold:
                arm.grab_object(nearest)
                nearest.is_held = True
                self.events.append("GRAB")

        # Move held object
        if arm.held_object:
            arm.held_object.pos[0] = float(ee[0])
            arm.held_object.pos[1] = float(ee[1])

        # RELEASE + AUTO-SNAP
        if commands.get("release_triggered") and arm.held_object:
            released = arm.release_object()
            released.is_held = False

            # Auto-snap to nearest target (very forgiving)
            snap_threshold = 90 if self.easy_mode else 55
            placed = False
            for target in self.targets:
                if not target.is_completed:
                    tx, ty = target.pos
                    d = math.hypot(released.pos[0] - tx, released.pos[1] - ty)
                    if d < snap_threshold:
                        released.pos[0] = tx
                        released.pos[1] = ty
                        released.is_placed = True
                        target.is_completed = True
                        self.score += 100
                        self.events.append("PLACE_SUCCESS")
                        placed = True
                        break

            if not placed:
                self.events.append("DROP")

        return self.events

    def all_placed(self):
        return all(t.is_completed for t in self.targets)

    def reset(self):
        self.setup_factory_scene()

    def draw_all(self, surface):
        import pygame
        # Table
        pygame.draw.rect(surface, (25,30,45), (60, 450, 880, 160), border_radius=12)
        pygame.draw.rect(surface, (40,60,100), (60, 605, 880, 3))

        for t in self.targets: t.draw(surface)
        for o in self.objects: o.draw(surface)