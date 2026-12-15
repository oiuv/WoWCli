"""Structured observations of nearby world objects."""

import math
from typing import NamedTuple

from wowcli.gameplay import auras, far_sight, reactions, spell_areas, transports
from wowcli.session import emit_data


class UnitFields(NamedTuple):
    level: int
    faction: int
    npc_flags: int
    reaction_fields: reactions.Fields | None = None


KINDS = ("unit", "player", "go")
AREA_KIND = "area-trigger"
# GameObjectFlags in build 18414. Zero flags alone do not prove a click will work.
INTERACTION_BLOCKS = ((0x01, "in_use"), (0x02, "locked"), (0x04, "condition"), (0x10, "not_selectable"))


def interaction_blocks(flags):
    return [name for mask, name in INTERACTION_BLOCKS if flags & mask]


def _resolve_names(world, kind, rows):
    # Capture the objects before waiting. A name response can arrive after
    # a death, despawn or movement update in the same network pump.
    party = {guid: name for name, guid in world.group_members.items()}
    if kind == "player":
        # General scans reuse known player names without sending queries.
        missing = [int(row["guid"]) for row in rows if int(row["guid"]) not in party]
        if missing:
            world.social.resolve_names(world, missing)
    keys = [(row["kind"], row["entry"]) for row in rows if row["kind"] in ("unit", "go")]
    names = world.quest_discovery.template_names(world, keys) if keys else {}
    for row in rows:
        if row["kind"] == "player":
            guid = int(row["guid"])
            row["name"] = world.social.names.get(guid) or party.get(guid)
        elif row["kind"] in ("unit", "go"):
            row["name"] = names.get((row["kind"], row["entry"]))


def nearby(world, fields, radius, kind=None, entry=None, limit=20, *, focus=False, aura=None,
           without=False, alive=None, reaction=None):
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
    report = reactions.Reactions(world, fields.reaction_fields) if fields.reaction_fields is not None else None
    for obj in world.play.objs.values():
        if obj.kind not in kinds or obj.guid == world.char_guid:
            continue
        if entry is not None and obj.entry != entry:
            continue
        if alive is not None and (obj.kind not in ("unit", "player") or obj.alive() != alive):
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
            accepted, rows, baseline = auras.filter_unit(world, obj.guid, metadata, aura, without)
            if accepted is None:
                unknown += 1
            if not accepted:
                continue
            projected = dict(projected, matching_auras=rows, aura_baseline_received=baseline)
        unit_reaction = None
        if reaction is not None:
            if obj.kind != "unit" or report is None:
                continue
            unit_reaction = report.describe(obj)
            if unit_reaction["toward_you"]["reaction"] != reaction:
                continue
        matches.append((distance, obj, position, projected, unit_reaction))

    matches.sort(key=lambda match: (match[0], match[1].guid))
    selected = matches[:limit]
    rows = []
    for distance, obj, position, projected, unit_reaction in selected:
        row = {"guid": str(obj.guid), "entry": obj.entry, "kind": obj.kind,
               "distance": round(distance, 2), "position": position, **projected}
        if focus:
            row["player_distance"] = round(math.dist(player.get("position", world.pos), position), 2)
        if obj.vehicle_id:
            row["vehicle_id"] = obj.vehicle_id
        if obj.kind == AREA_KIND:
            row.update(spell_areas.describe(obj))
        elif obj.kind == "player":
            row["ghost"] = obj.is_ghost()
        if obj.kind in ("unit", "player"):
            row.update(level=obj.fields.get(fields.level), faction=obj.fields.get(fields.faction),
                       npc_flags=obj.fields.get(fields.npc_flags), health=obj.health,
                       max_health=obj.max_health, alive=obj.alive())
            if obj.kind == "unit" and report is not None:
                row["reaction"] = unit_reaction or report.describe(obj)
        elif obj.kind == "go":
            row.update(go_type=obj.go_type, go_state=obj.go_state, go_flags=obj.go_flags,
                       interaction_blocks=interaction_blocks(obj.go_flags))
        rows.append(row)
    result = {"map": world.map_id, **observer, "matched": len(matches), "objects": rows}
    if aura is not None:
        result["aura_filter"] = {"spell_id": aura, "without": without, "unknown": unknown}
    if reaction is not None:
        result["reaction_filter"] = reaction
    _resolve_names(world, kind, rows)
    return result


def execute(world, fields, positional, options):
    if (len(positional) > 1 or set(options) - {"kind", "entry", "limit", "from", "alive", "aura", "without-aura", "reaction"}
            or ("aura" in options and "without-aura" in options)
            or options.get("from", "player") not in ("player", "focus")):
        raise ValueError("usage: nearby [RADIUS] [kind=unit|player|go|area-trigger] [entry=ID] "
                         "[alive=0|1] [aura=ID|without-aura=ID] [reaction=TYPE] [limit=N] [from=player|focus]")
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
    if "alive" in options and (options["alive"] not in ("0", "1") or kind in ("go", AREA_KIND)):
        raise ValueError("alive needs 0 or 1 and a unit or player")
    alive = options["alive"] == "1" if "alive" in options else None
    without = "without-aura" in options
    value = options.get("without-aura" if without else "aura")
    aura = int(value) if value is not None else None
    if aura is not None and (not 0 < aura <= 0xFFFFFFFF or kind in ("go", AREA_KIND)):
        raise ValueError("aura filters need a positive spell ID and a unit or player")
    reaction = options.get("reaction")
    if reaction is not None and (reaction not in reactions.REACTIONS or kind not in (None, "unit")):
        raise ValueError("reaction requires a creature and friendly, neutral, unfriendly, hostile or unknown")
    result = nearby(world, fields, radius, kind, entry, limit, focus=options.get("from") == "focus",
                    aura=aura, without=without, alive=alive, reaction=reaction)
    emit_data(world, "nearby", result)
