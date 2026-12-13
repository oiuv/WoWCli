"""Locate visible spell focus objects for a recipe or quest spell."""

import math
import struct

from wowcli.session import emit_data


def _candidates(world):
    return [o for o in world.play.objs.values() if o.kind == "go" and o.go_type == 8 and o.entry]


def locate(world, spell):
    result = {"spell_id": spell, "map": world.map_id, "objects": []}
    try:
        focus = world.client_catalog.spell_focus(spell)
    except (ValueError, OSError, struct.error) as exc:
        return dict(result, status="data_unavailable", reason=str(exc))
    if not focus:
        return dict(result, status="not_required")
    result["focus"] = focus
    if world.pos is None or not all(map(math.isfinite, world.pos)):
        return dict(result, status="unknown")
    # Query each distinct type once. A reply can arrive alongside movement or despawns.
    cache = world.quest_discovery
    entries = sorted({obj.entry for obj in _candidates(world)})
    cache.prime_givers(world, [("go", entry) for entry in entries])
    if world.map_id != result["map"] or world.pos is None:
        return dict(result, status="unknown")
    missing = set()
    for obj in _candidates(world):
        data = cache.game_objects.get(obj.entry) or {}
        if "focus_id" not in data:
            missing.add(obj.entry)
            continue
        if data["focus_id"] != focus["id"]:
            continue
        position = obj.position()
        if not position or not all(map(math.isfinite, position)):
            missing.add(obj.entry)
            continue
        distance = math.dist(world.pos, position)
        radius = data["focus_radius"]
        # GameObjectFocusCheck uses strict 3D center distance, with no combat reach.
        row = {"entry": obj.entry, "guid": str(obj.guid), "name": data.get("name"),
               "position": position, "distance": distance, "radius_exclusive": radius,
               "in_range": distance < radius}
        result["objects"].append(row)

    rows = result["objects"]
    rows.sort(key=lambda row: (not row["in_range"], row["distance"], row["guid"]))
    for row in rows:
        row["distance"] = round(row["distance"], 3)
    if missing:
        result["unresolved_entries"] = sorted(missing)
    if not rows:
        return dict(result, status="unknown" if missing else "not_visible")
    best = rows[0]
    result["suggested_guid"] = best["guid"]
    if best["in_range"]:
        return dict(result, status="in_range")
    if best["radius_exclusive"] > 0:
        stop = min(4, best["radius_exclusive"] / 2)
        xyz = ",".join(f"{value:.3f}" for value in best["position"])
        result["approach"] = f"goto-path {xyz} map={world.map_id} range={stop:g}"
    return dict(result, status="too_far")


def execute(world, args):
    if len(args) != 1 or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
        raise ValueError("usage: spell-focus SPELL_ID")
    emit_data(world, "spell_focus", locate(world, int(args[0])))
