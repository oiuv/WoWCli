"""Summarize an active party or raid from the roster, visible units and combat log."""

import math
import time

from wowcli.gameplay import auras, unit_references
from wowcli.session import emit_data


COMMANDS = {"group-combat"}
USAGE = "usage: group-combat [injured] [range=YARDS] [harmful] [dispel=TYPE]"
WINDOW_SECONDS = 5


def _options(args):
    injured = harmful = False
    radius = dispel = None
    for arg in args:
        if arg == "injured" and not injured:
            injured = True
        elif arg == "harmful" and not harmful:
            harmful = True
        elif arg.startswith("dispel=") and dispel is None:
            dispel = auras.dispel_type(arg[7:])
        elif arg.startswith("range=") and radius is None:
            radius = float(arg.split("=", 1)[1])
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError("group-combat range must be a positive number of yards")
        else:
            raise ValueError(USAGE)
    return injured, radius, harmful or dispel is not None, dispel


def _recent(log, members):
    # The log clock starts at character login. Count effective damage and
    # healing separately. A selected unit alone is no evidence of a hit.
    cutoff = int((time.monotonic() - log.started - WINDOW_SECONDS) * 1000)
    rows = {guid: {"damage": 0, "healing": 0, "damage_sources": []} for guid in members}
    for event in reversed(log.events):
        if event["time_ms"] < cutoff:
            break
        row = rows.get(event["target_guid"])
        if row is None or event["type"] not in ("damage", "heal"):
            continue
        amount = event["effective_amount"]
        if amount is None:  # Environmental damage has no effective amount.
            continue
        if event["type"] == "heal":
            row["healing"] += amount
        else:
            row["damage"] += amount
            source = event["source_guid"]
            if source and amount and source not in row["damage_sources"]:
                row["damage_sources"].append(source)
    return rows


def snapshot(world, args, target_field, combat_flag):
    injured, radius, harmful, dispel = _options(args)
    group = world.party.group
    if not group:
        return {"status": "not_grouped", "group_guid": None, "members": []}

    rows = []
    metadata = {}
    scan = {"dispel": dispel, "examined": 0, "unavailable": [], "without_baseline": [], "unknown_dispel_count": 0}
    targets = unit_references.group_targets(group, world.char_guid)
    recent = _recent(world.combat_log, (member["guid"] for member in group["members"]))
    for member in group["members"]:
        guid = int(member["guid"])
        row = {key: member[key] for key in ("guid", "name", "role_names", "online", "subgroup_number")}
        unit = world.play.objs.get(guid)
        row["visible"] = unit is not None and unit.kind == "player"
        row["self"] = guid == world.char_guid
        row["group_references"] = []
        if not row["visible"] or not row["online"]:
            if harmful:
                scan["unavailable"].append(member["guid"])
            elif not injured and radius is None:
                rows.append(row)
            continue

        row["group_references"] = [key for key, target in targets.items() if target is member]
        pos = world.pos if row["self"] else unit.position()
        distance = math.dist(world.pos, pos) if world.pos and pos else None
        if radius is not None and (distance is None or distance > radius):
            continue
        hp, maximum = unit.health, unit.max_health
        alive = unit.alive() if maximum else None
        if injured and (not alive or hp >= maximum):
            continue
        if harmful:
            effects, baseline, unknown = auras.matching(world, guid, metadata, side="harmful", dispel=dispel)
            scan["examined"] += 1
            if not baseline:
                scan["without_baseline"].append(member["guid"])
            scan["unknown_dispel_count"] += unknown
            if not effects:
                continue
            row["harmful_auras"] = effects
        target = unit.u64(target_field)
        row.update(health=hp if maximum else None, max_health=maximum or None, alive=alive,
                   health_pct=round(100 * hp / maximum, 2) if maximum else None,
                   missing_health=max(0, maximum - hp) if maximum else None,
                   distance=round(distance, 2) if distance is not None else None,
                   in_combat=bool(unit.unit_flags & combat_flag), target_guid=str(target) if target else None,
                   recent=recent[member["guid"]])
        rows.append(row)
    if injured:
        rows.sort(key=lambda row: row["health"] / row["max_health"])
    result = {"status": "observed", "group_guid": group["guid"], "member_count": len(group["members"]),
              "window_seconds": WINDOW_SECONDS, "members": rows}
    if harmful:
        result["aura_scan"] = scan
    return result


def execute(world, args, target_field, combat_flag):
    emit_data(world, "group_combat", snapshot(world, args, target_field, combat_flag))
