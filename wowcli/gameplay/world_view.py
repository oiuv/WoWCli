"""Structured observations of nearby world objects."""

import math
from typing import NamedTuple

from wowcli.gameplay import auras, far_sight, spell_areas, transports
from wowcli.session import emit_data


class UnitFields(NamedTuple):
    level: int
    faction: int
    npc_flags: int


KINDS = ("unit", "player", "go")
AREA_KIND = "area-trigger"
# GameObjectFlags in build 18414. Zero flags alone do not prove a click will work.
INTERACTION_BLOCKS = ((0x01, "in_use"), (0x02, "locked"), (0x04, "condition"), (0x10, "not_selectable"))


def interaction_blocks(flags):
    return [name for mask, name in INTERACTION_BLOCKS if flags & mask]


def nearby(world, fields, radius, kind=None, entry=None, limit=20, *, focus=False, aura=None, without=False):
    view = far_sight.observe(world) if focus else None
    if view and view["status"] != "observed":
        return {"map": world.map_id, **view, "matched": None, "objects": []}
    frame = transports.passenger_frame(world)
    player = frame.fields(world.transport_local) if frame else {}
    observer = view or player
    origin = observer.get("position", world.pos)
    matches = []
    kinds = (kind,) if kind else KINDS
    metadata = {}
    unknown = 0
    for obj in world.play.objs.values():
        if obj.kind not in kinds or obj.guid == world.char_guid:
            continue
        if entry is not None and obj.entry != entry:
            continue
        projected = frame.project(obj) if frame else {}
        position = projected["position"] if projected else obj.position()
        if position is None:
            continue
        distance = math.dist(origin, position)
        if not math.isfinite(distance) or distance > radius:
            continue
        if aura is not None:
            if obj.kind not in ("unit", "player"):
                continue
            rows, baseline, _ = auras.matching(world, obj.guid, metadata, spell=aura)
            if not rows and not baseline:
                # The realm can omit the entire aura list when it would be empty.
                unknown += 1
                continue
            if (without and rows) or (not without and not rows):
                continue
            projected = dict(projected, matching_auras=rows, aura_baseline_received=baseline)
        matches.append((distance, obj, position, projected))

    matches.sort(key=lambda match: (match[0], match[1].guid))
    selected = matches[:limit]
    names = {guid: name for name, guid in world.group_members.items()}
    if kind == "player":
        # Only the explicit player view requests names. Keep repeated general scans cheap.
        missing = [obj.guid for _, obj, _, _ in selected if obj.guid not in names]
        if missing:
            world.social.resolve_names(world, missing)
    rows = []
    for distance, obj, position, projected in selected:
        row = {"guid": str(obj.guid), "entry": obj.entry, "kind": obj.kind,
               "distance": round(distance, 2), "position": position, **projected}
        if focus:
            row["player_distance"] = round(math.dist(player.get("position", world.pos), position), 2)
        if obj.vehicle_id:
            row["vehicle_id"] = obj.vehicle_id
        if obj.kind == AREA_KIND:
            row.update(spell_areas.describe(obj))
        elif obj.kind == "player":
            row["name"] = world.social.names.get(obj.guid) or names.get(obj.guid)
            row["ghost"] = obj.is_ghost()
        else:
            query = world.quest_discovery.creature if obj.kind == "unit" else world.quest_discovery.game_object
            row["name"] = (query(world, obj.entry) or {}).get("name")
        if obj.kind in ("unit", "player"):
            row.update(level=obj.fields.get(fields.level), faction=obj.fields.get(fields.faction),
                       npc_flags=obj.fields.get(fields.npc_flags), health=obj.health,
                       max_health=obj.max_health, alive=obj.alive())
        elif obj.kind == "go":
            row.update(go_type=obj.go_type, go_state=obj.go_state, go_flags=obj.go_flags,
                       interaction_blocks=interaction_blocks(obj.go_flags))
        rows.append(row)
    result = {"map": world.map_id, **observer, "matched": len(matches), "objects": rows}
    if aura is not None:
        result["aura_filter"] = {"spell_id": aura, "without": without, "unknown": unknown}
    return result


def execute(world, fields, positional, options):
    if (len(positional) > 1 or set(options) - {"kind", "entry", "limit", "from", "aura", "without-aura"}
            or ("aura" in options and "without-aura" in options)
            or options.get("from", "player") not in ("player", "focus")):
        raise ValueError("usage: nearby [RADIUS] [kind=unit|player|go|area-trigger] [entry=ID] "
                         "[aura=ID|without-aura=ID] [limit=N] [from=player|focus]")
    radius = float(positional[0]) if positional else 60.0
    kind = options.get("kind")
    entry = int(options["entry"]) if "entry" in options else None
    limit = int(options.get("limit", "20"))
    if not math.isfinite(radius) or radius <= 0 or limit <= 0:
        raise ValueError("radius and limit must be positive")
    if kind is not None and kind not in (*KINDS, AREA_KIND):
        raise ValueError("kind must be unit, player, go, or area-trigger")
    if entry is not None and not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("entry must be a positive template ID")
    without = "without-aura" in options
    value = options.get("without-aura" if without else "aura")
    aura = int(value) if value is not None else None
    if aura is not None and (not 0 < aura <= 0xFFFFFFFF or kind in ("go", AREA_KIND)):
        raise ValueError("aura filters need a positive spell ID and a unit or player")
    result = nearby(world, fields, radius, kind, entry, limit,
                    focus=options.get("from") == "focus", aura=aura, without=without)
    emit_data(world, "nearby", result)
