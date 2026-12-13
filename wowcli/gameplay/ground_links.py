"""Ground connections across verified holes in extracted movement meshes."""

from dataclasses import dataclass
from functools import lru_cache
from itertools import permutations
import math
import time

from wowcli.gameplay import flight_route, pvp_alterac
from wowcli.session import emit_data


@dataclass(frozen=True)
class Link:
    name: str
    a: tuple
    b: tuple
    gate: tuple | None = None


_ALTERAC_LINKS = (
    Link("frostwolf_cave_exit", (-1385.52, -545.41, 55.205), (-1382.52, -542.77, 55.169),
         (180424, (-1375.193, -538.981, 55.2824))),
    Link("coldtooth_mine_entrance", (-961.0, -201.0, 69.268), (-958.0, -198.0, 68.477)),
)
_MAP_LINKS = {pvp_alterac.MAP_ID: _ALTERAC_LINKS}


def supports(map_id):
    return map_id in _MAP_LINKS


def _route(terrain, map_id, start, goal):
    links = _MAP_LINKS[map_id]

    @lru_cache(maxsize=None)
    def distance(a, b):
        route = terrain.query_path(map_id, a, b)
        return route["length"] if route.get("ok") and not route.get("partial") else math.inf

    candidates = [(link, a, b) for link in links for a, b in ((link.a, link.b), (link.b, link.a))]
    best_length, best_plan = math.inf, None
    for count in range(1, len(links) + 1):
        for plan in permutations(candidates, count):
            if len({link.name for link, _, _ in plan}) != count:
                continue
            length, position = 0.0, start
            for link, a, b in plan:
                length += distance(position, a) + math.dist(a, b)
                position = b
                if length >= best_length:
                    break
            else:
                length += distance(position, goal)
                if length < best_length:
                    best_length, best_plan = length, plan
    return best_plan


def _corridor(collision, map_id, start, end):
    """Trace the supporting floor and check clearance at the character's feet and shoulders."""
    length = math.dist(start, end)
    steps = max(1, math.ceil(length / 0.45))
    heading = math.atan2(end[1] - start[1], end[0] - start[0])
    dx, dy = -0.28 * math.sin(heading), 0.28 * math.cos(heading)
    points = []
    for i in range(steps + 1):
        x, y, height = (a + (b - a) * i / steps for a, b in zip(start, end))
        floor = collision.first_hit(map_id, (x, y, height + 0.7), (x, y, height - 1.4))
        if floor is None:
            return None
        z = floor.point[2]
        if points:
            px, py, pz = points[-1]
            if abs(z - pz) > 0.65:
                return None
            for side in (-1, 0, 1):
                sx, sy = dx * side, dy * side
                for h in (0.45, 1.1, 1.75):
                    a = (px + sx, py + sy, pz + h)
                    b = (x + sx, y + sy, z + h)
                    if collision.first_hit(map_id, a, b) is not None:
                        return None
        points.append((x, y, z))
    if abs(start[2] - points[0][2]) > 0.9 or abs(end[2] - points[-1][2]) > 0.9:
        return None
    return [(x, y, z + 0.25) for x, y, z in points[1:]]


def _gate_open(world, gate, state_field):
    entry, anchor = gate
    for obj in world.play.objs.values():
        if obj.kind != "go" or obj.entry != entry:
            continue
        position = obj.position()
        if position is not None and math.dist(position, anchor) <= 2.0:
            if obj.u32(state_field, 0xFF) & 0xFF == 0:
                return True
    return False


def _cross(world, points, interrupted):
    if not points or interrupted():
        return False
    play = world.play
    map_id = world.map_id
    correction = play.pos_corrected
    previous = world.pos
    heading = math.atan2(points[-1][1] - previous[1], points[-1][0] - previous[0]) % math.tau
    speed = min(4.0, play.ground_speed())
    if speed <= 0:
        return False
    world.move_forward(previous, heading, start=True)
    try:
        for point in points:
            world.pump(math.dist(previous, point) / speed)
            if interrupted() or correction != play.pos_corrected:
                return False
            world.move_forward(point, heading)
            previous = point
    finally:
        if world.map_id == map_id:
            world.move_stop()
    return True


def walk(world, terrain, goal_fn, stop_range, verb, args, timeout, stuck_s, abort_fn, quest, fail, state_field):
    """Try verified links only after the caller's full mesh route failed."""
    if terrain is None:
        return None
    map_id = world.map_id
    play = world.play
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def interrupted():
        return (not remaining() or world.map_id != map_id or play.pending_worldport is not None
                or play.is_dead() or play.vehicle or play.rooted or play.flight.airborne or world.on_transport
                or (abort_fn is not None and abort_fn()))

    def mesh_walk(destination, radius, failure):
        return play.walk_to(destination, radius, verb, args, timeout=remaining(), stuck_s=stuck_s,
                            abort_fn=interrupted, quest=quest, fail=failure, require_path=True,
                            allow_ground_links=False)

    try:
        collision = flight_route.model_data(terrain)
        goal = goal_fn()
        if collision is None or goal is None:
            return None
        plan = _route(terrain, map_id, tuple(world.pos), tuple(goal))
        if plan is None:
            return None
        for link, start, end in plan:
            if interrupted():
                return "abort"
            walked = mesh_walk(lambda: start, 0.6, "return")
            if walked != "ok":
                return walked
            if link.gate and not _gate_open(world, link.gate, state_field):
                emit_data(world, "ground_link_progress", {"link": link.name, "map_id": map_id, "status": "waiting_for_gate"})
                play._wait(lambda: interrupted() or _gate_open(world, link.gate, state_field), remaining())
            if interrupted() or (link.gate and not _gate_open(world, link.gate, state_field)):
                return "abort"
            points = _corridor(collision, map_id, world.pos, end)
            if points is None:
                return "no_path"
            if not _cross(world, points, interrupted):
                return "abort"
            emit_data(world, "ground_link_progress", {"link": link.name, "map_id": map_id, "status": "crossed"})
        return mesh_walk(goal_fn, stop_range, fail)
    except flight_route.COLLISION_ERRORS:
        return "no_path"
