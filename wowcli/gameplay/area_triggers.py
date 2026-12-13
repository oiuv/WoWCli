"""Track 18414 client area triggers during ordinary character movement."""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass


DENIED = 0x148F


def decode_denial(reader):
    trigger_id = reader.read_u32()
    # SendAreaTriggerDenied can leave the trailing bit unflushed on this realm.
    entered = bool(reader.read_bit()) if reader.remaining() else None
    if not trigger_id or reader.remaining():
        raise ValueError("invalid area trigger denial")
    return {"trigger_id": trigger_id, "entered": entered}


@dataclass(frozen=True)
class AreaTrigger:
    id: int
    map_id: int
    center: tuple[float, float, float]
    shape: int
    radius: float
    box: tuple[float, float, float]
    yaw: float

    def contains(self, position):
        # Match Player::IsInAreaTrigger and the Position geometry helpers.
        dx, dy, dz = (point - center for point, center in zip(position, self.center))
        distance_sq = dx * dx + dy * dy
        if self.shape == 0:  # Sphere
            return distance_sq + dz * dz < self.radius * self.radius
        if self.shape == 1:  # Rotated box with full lengths in the DBC
            cosine, sine = math.cos(self.yaw), math.sin(self.yaw)
            length, width, height = self.box
            return (
                abs(dx * cosine + dy * sine) <= length / 2
                and abs(dy * cosine - dx * sine) <= width / 2
                and abs(dz) <= height / 2
            )
        if self.shape == 4:  # Cylinder extends upward from its center
            return 0 <= dz <= self.box[2] and distance_sq < self.radius * self.radius
        return False

    def exit_points(self, position, clearance):
        """Ground candidates beyond the trigger, nearest side first."""
        x, y, _ = self.center
        dx, dy = position[0] - x, position[1] - y
        z = position[2]
        if self.shape == 1:
            cosine, sine = math.cos(self.yaw), math.sin(self.yaw)
            along, across = dx * cosine + dy * sine, dy * cosine - dx * sine
            u, v = (axis / 2 + clearance for axis in self.box[:2])
            sides = ((u, across), (-u, across), (along, v), (along, -v))
            points = [(x + a * cosine - b * sine, y + a * sine + b * cosine, z) for a, b in sides]
        elif self.shape in (0, 4):
            radius = self.radius + clearance
            angle = math.atan2(dy, dx)
            angles = (angle + i * math.pi / 4 for i in range(8))
            points = [(x + radius * math.cos(a), y + radius * math.sin(a), z) for a in angles]
        else:
            return []
        return sorted(points, key=lambda p: math.dist(p, position))

    def crosses_path(self, points):
        for start, end in zip(points, points[1:]):
            # Check between mesh vertices, which can straddle a small trigger volume.
            steps = max(1, math.ceil(math.dist(start, end)))
            for i in range(steps + 1):
                position = tuple(a + i / steps * (b - a) for a, b in zip(start, end))
                if self.contains(position):
                    return True
        return False


class AreaTriggerTracker:
    def __init__(self, triggers):
        self.by_map = defaultdict(list)
        for trigger in triggers:
            self.by_map[trigger.map_id].append(trigger)
        self.map_id = None
        self.inside = set()

    def reset(self):
        self.map_id = None
        self.inside.clear()

    def observe(self, map_id, position, *, defer_enter=None, only=None):
        previous = self.inside if map_id == self.map_id else set()
        if only is not None:
            previous = previous & {only}
        current = {
            trigger.id for trigger in self.by_map.get(map_id, ())
            if (only is None or only == trigger.id) and trigger.contains(position)
        }
        if defer_enter is not None and defer_enter not in previous:
            current.discard(defer_enter)
        self.map_id, self.inside = map_id, current
        return [(trigger_id, False) for trigger_id in sorted(previous - current)] + [
            (trigger_id, True) for trigger_id in sorted(current - previous)
        ]
