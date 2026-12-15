"""Describe the fishing schools the realm currently shows to the character."""

import math


POOL_TYPE = 25
CAST_MIN, CAST_MAX = 10.0, 20.0
# The caster and summoned bobber have a small distance allowance in the realm.
CAST_DISTANCE_ALLOWANCE = 2.0


def is_pool(obj, bytes_field):
    return (obj is not None and obj.kind == "go" and obj.position() is not None
            and (obj.u32(bytes_field) >> 8) & 0xFF == POOL_TYPE)


def _describe(world, obj, bytes_field):
    if not is_pool(obj, bytes_field) or world.pos is None:
        return None
    template = world.quest_discovery.game_objects.get(obj.entry) or {}
    position = obj.position()
    return {"guid": str(obj.guid), "entry": obj.entry, "name": template.get("name"),
            "radius": template.get("fishing_radius"), "position": position,
            "distance": round(math.dist(world.pos[:2], position[:2]), 2)}


def nearby(world, bytes_field, radius):
    if world.pos is None:
        return {"status": "unavailable", "map_id": world.map_id, "pools": []}
    play, map_id = world.play, world.map_id
    candidates = [obj for obj in play.objs.values()
                  if is_pool(obj, bytes_field) and math.dist(world.pos[:2], obj.position()[:2]) <= radius]
    world.quest_discovery.prime_givers(world, [("go", obj.entry) for obj in candidates])
    if world.play is not play or world.map_id != map_id or world.pos is None:
        return {"status": "position_changed", "map_id": world.map_id, "pools": []}
    rows = [_describe(world, obj, bytes_field) for obj in candidates if play.objs.get(obj.guid) is obj]
    rows = [row for row in rows if row is not None and row["distance"] <= radius]
    return {"status": "ready", "map_id": world.map_id, "pools": sorted(rows, key=lambda row: row["distance"])}


def plan(world, bytes_field, guid):
    play, map_id, origin = world.play, world.map_id, world.pos
    obj = play.objs.get(guid)
    if origin is None or not is_pool(obj, bytes_field):
        return "pool_unavailable", None
    world.quest_discovery.prime_givers(world, [("go", obj.entry)])
    if world.play is not play or world.map_id != map_id or world.pos != origin:
        return "position_changed", None
    if play.objs.get(guid) is not obj:
        return "pool_unavailable", None
    result = _describe(world, obj, bytes_field)
    if result is None:
        return "pool_unavailable", None
    radius = result["radius"]
    if not radius:
        return "pool_radius_unavailable", result
    distance = result["distance"]
    if distance - radius > CAST_MAX + CAST_DISTANCE_ALLOWANCE or distance + radius < CAST_MIN:
        return "pool_out_of_range", result
    return "ready", result


def landing(world, bytes_field, guid, map_id, radius, bobber_position):
    if world.map_id != map_id:
        return "position_changed"
    obj = world.play.objs.get(guid)
    if not is_pool(obj, bytes_field):
        return "pool_unavailable"
    if bobber_position is not None and math.dist(bobber_position, obj.position()) > radius:
        return "missed_pool"
    return None
