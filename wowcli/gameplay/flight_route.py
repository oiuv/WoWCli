"""Plan and check a mounted flight using terrain and extracted static models."""

from functools import lru_cache
from heapq import heappop, heappush
from itertools import pairwise
import math
from pathlib import Path
import struct

from navpath import water
from navpath.vmap import VMapCollision


GROUND_CLEARANCE = 2.0
DEFAULT_CRUISE_CLEARANCE = 25.0
LANDING_LIFT = 0.15
MAP_COORD_LIMIT = 533.3333 * 32 - 0.5
MODEL_MARGIN = 4.0
CANDIDATE_LIMIT = 24
COLLISION_ERRORS = (OSError, ValueError, struct.error)


@lru_cache(maxsize=2)
def _model_data(directory):
    return VMapCollision(directory)


def model_data(terrain):
    data = terrain.default_data_dir()
    directory = Path(data) / "vmaps" if data else None
    return _model_data(directory) if directory is not None and directory.is_dir() else None


def _surface(terrain, map_id, point, *, ceiling=None, cruise=False):
    levels = terrain.height(map_id, point[0], point[1], all_levels=True)
    if ceiling is not None:
        levels = [height for height in levels or () if height <= ceiling]
    if levels:
        return max(levels)
    # A steep cliff can have terrain but no walkable Detour polygon. Raw
    # height alone is only clearance evidence for an outdoor flight segment.
    if not cruise or ceiling is not None:
        return None
    return _outdoor_height(terrain, map_id, point)


def _outdoor_height(terrain, map_id, point):
    directory = getattr(terrain, "data_dir", None)
    if not directory and hasattr(terrain, "default_data_dir"):
        directory = terrain.default_data_dir()
    if not directory:
        return None
    try:
        ground = water.ground_at(directory, map_id, *point[:2])
    except (OSError, ValueError, struct.error):
        return None
    return ground if ground is not None and math.isfinite(ground) else None


def standing_on_surface(terrain, collision, map_id, point):
    """Require both a walkable level and physical contact at the character's feet."""
    x, y, z = point
    # Detour can put a platform polygon a few tenths above the model.
    level = _surface(terrain, map_id, point, ceiling=z + 0.5)
    if level is None or abs(level - z) > 0.5:
        return False
    if collision is not None:
        hit = collision.first_hit(map_id, (x, y, z + 0.2), (x, y, z - 0.2))
        if hit is not None:
            return abs(hit.point[2] - z) <= LANDING_LIFT
    ground = _outdoor_height(terrain, map_id, point)
    return ground is not None and abs(ground - z) <= LANDING_LIFT


def _terrain_profile(terrain, map_id, start, goal, *, local_floor=False):
    steps = max(1, math.ceil(math.hypot(goal[0] - start[0], goal[1] - start[1]) / 5.0))
    for index in range(steps + 1):
        fraction = index / steps
        x, y = (a + (b - a) * fraction for a, b in zip(start[:2], goal[:2]))
        flight_z = start[2] + (goal[2] - start[2]) * fraction
        ceiling = flight_z + GROUND_CLEARANCE if local_floor else None
        yield fraction, _surface(terrain, map_id, (x, y), ceiling=ceiling, cruise=not local_floor)


def _clear_route(terrain, map_id, start, goal, *, local_floor=False):
    for fraction, floor in _terrain_profile(terrain, map_id, start, goal, local_floor=local_floor):
        if floor is None:
            return "terrain_unavailable"
        height = start[2] + (goal[2] - start[2]) * fraction
        if height < floor + GROUND_CLEARANCE:
            return "terrain_clearance"
    return None


def model_hit(collision, map_id, start, goal):
    if collision is None:
        return None
    dx, dy = (b - a for a, b in zip(start[:2], goal[:2]))
    horizontal = math.hypot(dx, dy)
    if horizontal:
        nx, ny = -dy / horizontal * 0.75, dx / horizontal * 0.75
        sides = ((nx, ny, 0.6), (-nx, -ny, 0.6))
    else:
        sides = ((0.75, 0, 0.6), (-0.75, 0, 0.6), (0, 0.75, 0.6), (0, -0.75, 0.6))
    for offset in ((0, 0, 0), (0, 0, 1.6), *sides):
        origin = tuple(a + shift for a, shift in zip(start, offset))
        end = tuple(b + shift for b, shift in zip(goal, offset))
        hit = collision.first_hit(map_id, origin, end)
        if hit is not None:
            return hit
    return None


def _corners(bounds):
    left, front, _, right, back, _ = bounds
    left, front, right, back = left - MODEL_MARGIN, front - MODEL_MARGIN, right + MODEL_MARGIN, back + MODEL_MARGIN
    points = ((left, front), (right, front), (right, back), (left, back))
    for index, point in enumerate(points):
        if any(abs(value) > MAP_COORD_LIMIT for value in point):
            continue
        yield (point,)
        for neighbor in (points[(index - 1) % 4], points[(index + 1) % 4]):
            if all(abs(value) <= MAP_COORD_LIMIT for value in neighbor):
                yield point, neighbor


def _describe(hit):
    return {"model": hit.model, "position": hit.point}


def plan_flight(terrain, map_id, start, destination, collision=None, *, airborne=False):
    @lru_cache(maxsize=None)
    def surface(x, y, cruise=True):
        return _surface(terrain, map_id, (x, y), cruise=cruise)

    ground_start = surface(*start[:2], cruise=airborne)
    ground_end = surface(*destination, cruise=False)
    if ground_start is None or ground_end is None:
        return {"status": "terrain_unavailable"}
    if ground_start > start[2] + LANDING_LIFT:
        return {"status": "takeoff_surface_unavailable"}

    def route_height(points, minimum):
        height = minimum
        for a, b in pairwise(points):
            steps = max(1, math.ceil(math.dist(a, b) / 5.0))
            for index in range(steps + 1):
                fraction = index / steps
                ground = surface(a[0] + (b[0] - a[0]) * fraction, a[1] + (b[1] - a[1]) * fraction)
                if ground is None:
                    return None
                height = max(height, ground + DEFAULT_CRUISE_CLEARANCE)
        return height

    direct = (start[:2], destination)
    initial_height = route_height(direct, start[2])
    if initial_height is None:
        return {"status": "terrain_unavailable"}

    landing = (*destination, ground_end + LANDING_LIFT)
    pending, seen = [], set()

    def queue(points, minimum):
        height = route_height(points, minimum)
        if height is None or (points, height) in seen:
            return
        seen.add((points, height))
        vertical = abs(height - start[2]) + abs(height - landing[2])
        horizontal = sum(math.dist(a, b) for a, b in pairwise(points))
        heappush(pending, (horizontal + 3 * vertical, height, points))

    queue(direct, initial_height)
    obstacle = None
    for _ in range(CANDIDATE_LIMIT):
        if not pending:
            break
        _, height, points = heappop(pending)
        cruise = [(*point, height) for point in points]
        try:
            column = (model_hit(collision, map_id, start, cruise[0])
                      or model_hit(collision, map_id, cruise[-1], landing))
            if column is not None:
                obstacle = obstacle or column
                continue
            for index, (a, b) in enumerate(pairwise(cruise)):
                hit = model_hit(collision, map_id, a, b)
                if hit is not None:
                    break
            else:
                result = {"status": "planned", "map_id": map_id, "departure": start, "cruise_height": height,
                          "waypoints": [*cruise, landing], "collision": "vmaps" if collision else "terrain_only"}
                if obstacle is not None:
                    result["avoided_model"] = _describe(obstacle)
                    result["avoidance"] = "detour" if len(points) > 2 else "climb"
                return result
        except COLLISION_ERRORS:
            return {"status": "collision_data_unavailable"}

        obstacle = obstacle or hit
        if hit.bounds is not None:
            queue(points, max(height + MODEL_MARGIN, hit.bounds[5] + MODEL_MARGIN))
            if len(points) < 10:
                for bypass in _corners(hit.bounds):
                    if any(point in points for point in bypass):
                        continue
                    queue((*points[:index + 1], *bypass, *points[index + 1:]), height)
        else:
            queue(points, height + 20.0)

    return {"status": "model_clearance", "obstacle": _describe(obstacle), "collision": "vmaps"}
