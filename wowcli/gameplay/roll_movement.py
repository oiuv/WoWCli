"""Ground movement driven by the monk's server-confirmed Roll aura."""

import math
import time
from bisect import bisect_left

from wowcli import session


AURA_ID = 107427
HEARTBEAT = 0.10
SIDE_TOLERANCE = 0.20


def forward_track(origin, heading, path):
    """Keep the forward portion of a sampled navmesh path, before its first detour."""
    if not path or math.dist(origin[:2], path[0][:2]) > SIDE_TOLERANCE:
        return [0.0], [origin]
    if abs(path[0][2] - origin[2]) > 1.0:
        return [0.0], [origin]

    cos, sin = math.cos(heading), math.sin(heading)
    distances, points = [0.0], [origin]
    for x, y, z in path[1:]:
        dx, dy = x - origin[0], y - origin[1]
        forward = dx * cos + dy * sin
        step = forward - distances[-1]
        if (step <= 0.0 or abs(dy * cos - dx * sin) > SIDE_TOLERANCE
                or abs(z - points[-1][2]) > step + 0.5):
            break
        distances.append(forward)
        points.append((x, y, z))
    return distances, points


class RollMovement:
    def __init__(self, play):
        self.play = play
        self.active = False
        self.next_at = 0.0
        self._seen = None

    def _context(self):
        w = self.play.w
        return w.map_id, w.char_guid, self.play.pos_corrected

    def _in_control(self):
        play = self.play
        w = play.w
        return (w.pos is not None and w.map_id is not None and not w.on_transport
                and w.move_guid in (None, w.char_guid) and not play.vehicle
                and not play.knockback.active and not play.on_taxi() and play.own_spline is None)

    def _can_roll(self):
        play = self.play
        return (self._in_control() and not play.rooted and not play.is_dead()
                and not play.extra_move_flags)

    def observe_aura(self):
        play = self.play
        w = play.w
        auras = play.combat.auras.get(w.char_guid, {})
        roll = next(((slot, seen, aura["remaining_ms"]) for slot, (seen, aura) in auras.items()
                     if aura["spell_id"] == AURA_ID), None)
        if roll is None:
            self._seen = None
            if self.active:
                self._finish("aura-ended")
            return
        if roll == self._seen:
            return
        self._seen = roll
        if self.active or not self._can_roll():
            return

        _, seen, remaining_ms = roll
        if not remaining_ms:
            return
        end = seen + remaining_ms / 1000
        speed = play.run_speed()
        distance = speed * (end - time.monotonic())
        if distance <= 0:
            return
        origin, heading = w.pos, w.orientation
        goal = (origin[0] + distance * math.cos(heading),
                origin[1] + distance * math.sin(heading), origin[2])
        path, _ = play.nav_path(origin, goal, step=1.0)
        distances, points = forward_track(origin, heading, path)
        now = time.monotonic()
        if len(points) < 2 or now >= end:
            session.emit_data(w, "roll_movement", {
                "status": "blocked", "reason": "terrain" if len(points) < 2 else "aura-ended",
                "distance_yards": 0.0, "start": origin, "end": origin,
            })
            return

        self._roll_context = self._context()
        self._origin, self._position, self._heading = origin, origin, heading
        self._distances, self._points = distances, points
        self._distance, self._last_at, self._end_at = 0.0, now, end
        self.next_at = min(now + HEARTBEAT, end)
        self.active = True
        w.move_forward(origin, heading, start=True)

    def tick(self):
        if not self.active:
            return
        now = time.monotonic()
        if self._context() != self._roll_context or not self._can_roll():
            self._finish("control-changed")
            return
        if now >= self._end_at:
            self._finish("aura-ended")
            return
        if now < self.next_at:
            return

        distance = min(self._distances[-1],
                       self._distance + self.play.run_speed() * (now - self._last_at))
        i = bisect_left(self._distances, distance, lo=1)
        left, right = self._distances[i - 1:i + 1]
        fraction = (distance - left) / (right - left)
        pos = tuple(a + (b - a) * fraction for a, b in zip(self._points[i - 1], self._points[i]))
        self.play.w.move_forward(pos, self._heading)
        self._position = pos
        self.play.w._observe_walk_area_triggers()
        self._distance, self._last_at = distance, now
        self.next_at = min(now + HEARTBEAT, self._end_at)
        if distance == self._distances[-1]:
            self._finish("route-end")

    def _finish(self, reason):
        self.active = False
        w = self.play.w
        if self._context() == self._roll_context and self._in_control():
            w.move_stop()
        session.emit_data(w, "roll_movement", {
            "status": "moved" if self._distance > 0 else "blocked", "reason": reason,
            "distance_yards": round(self._distance, 3), "start": self._origin, "end": self._position,
        })
