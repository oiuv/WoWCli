"""Report recent realm threat snapshots for visible creatures."""

import math
import time
from typing import NamedTuple

from wowcli.gameplay import targeting, threat_packets
from wowcli.session import emit_data


PULL_THRESHOLDS = {"melee": 110, "ranged": 130}
NOMINAL_MELEE_RANGE = 5.0
REACH_TOLERANCE = 4.0 / 3.0


class Table(NamedTuple):
    changed: float
    victim: int
    values: dict


def _pull_margin(world, unit, member, victim_threat, threat):
    additional = {label: max(0, victim_threat * percent // 100 + 1 - threat)
                  for label, percent in PULL_THRESHOLDS.items()}
    target_pos = unit.position()
    member_pos = world.pos if member is not None and member.guid == world.char_guid else (
        member.position() if member is not None else None
    )
    distance = math.dist(target_pos, member_pos) if target_pos is not None and member_pos is not None else None
    melee_range = None
    estimate = "unknown"
    if distance is not None:
        reach = unit.combat_reach, member.combat_reach
        if all(math.isfinite(value) and value > 0 for value in reach):
            melee_range = max(NOMINAL_MELEE_RANGE, sum(reach) + REACH_TOLERANCE)
            if distance < melee_range:
                estimate = "melee"
            elif distance >= melee_range + 2 * REACH_TOLERANCE:
                estimate = "ranged"
            else:
                # The server expands melee reach when both units are moving.
                estimate = "movement_dependent"
    return {"range_estimate": estimate,
            "distance_yards": round(distance, 2) if distance is not None else None,
            "base_melee_range_yards": round(melee_range, 2) if melee_range is not None else None,
            "threshold_pct_of_victim": PULL_THRESHOLDS.get(estimate),
            "additional_threat": additional.get(estimate), "additional_threat_by_range": additional}


def _describe(world, unit, table):
    result = {"unit_guid": str(unit.guid), "unit_entry": unit.entry, "victim_guid": None, "members": []}
    if table is None:
        return dict(result, status="no_threat_observed")
    result["age_ms"] = max(0, int((time.monotonic() - table.changed) * 1000))
    if not table.values:
        return dict(result, status="cleared")
    if table.victim:
        result["victim_guid"] = str(table.victim)
    victim_threat = table.values.get(table.victim)
    result["victim_threat"] = victim_threat

    group = world.party.group
    names = {int(m["guid"]): m["name"] for m in group["members"]} if group else {}
    names[world.char_guid] = world.char_name
    top = max(table.values.values())
    for guid, amount in sorted(table.values.items(), key=lambda pair: (-pair[1], pair[0])):
        obj = world.play.objs.get(guid)
        result["members"].append({
            "guid": str(guid), "name": names.get(guid) or world.social.names.get(guid),
            "visible": obj is not None, "entry": obj.entry if obj else None,
            "self": guid == world.char_guid, "threat": amount,
            "pct_of_max": round(100 * amount / top, 2) if top else None,
            "pct_of_victim": round(100 * amount / victim_threat, 2) if victim_threat else None,
            "pull_margin": _pull_margin(world, unit, obj, victim_threat, amount)
            if victim_threat and guid != table.victim else None,
        })
    return dict(result, status="observed")


class Threat:
    def __init__(self):
        self.tables = {}

    def receive(self, world, opcode, reader):
        update = threat_packets.decode(opcode, reader)
        unit = world.play.objs.get(update.owner)
        if not unit or unit.kind != "unit":
            return
        old = self.tables.get(update.owner)
        if update.removed:
            if not old or update.removed not in old.values:
                return
            values = old.values.copy()
            del values[update.removed]
        else:
            values = update.values or {}
        # A regular list carries no victim. A taunt can override numerical order.
        victim = update.victim or (old.victim if old and old.victim in values else 0)
        self.tables[update.owner] = Table(time.monotonic(), victim, values)

    def snapshot(self, world, args, target_field):
        if args == ["all"]:
            units = [_describe(world, world.play.objs[guid], table) for guid, table in sorted(self.tables.items())
                     if table.values and guid in world.play.objs]
            return {"status": "observed", "units": units}

        wait = None
        if args and args[-1].startswith("wait="):
            wait = float(args[-1].split("=", 1)[1])
            if not math.isfinite(wait) or wait <= 0:
                raise ValueError("wait must be finite and positive")
            args = args[:-1]
        if len(args) > 1 or (args and (args[0] == "all" or "=" in args[0])):
            raise ValueError("usage: threat [GUID] [wait=SECONDS] | threat all")
        if args:
            guid = targeting.resolve(world, args[0])
        else:
            me = world.play.me()
            guid = me.u64(target_field) if me else None
            if not guid:
                return {"status": "no_target"}
        unit = world.play.objs.get(guid)
        if not unit or unit.kind != "unit":
            raise ValueError("choose a visible creature")
        before = self.tables.get(guid)
        if wait:
            world.play._wait(lambda: world.play.objs.get(guid) is not unit or self.tables.get(guid) is not before,
                             wait, step=0.05)
            if world.play.objs.get(guid) is not unit:
                return {"status": "left_view", "unit_guid": str(guid)}
            if self.tables.get(guid) is before:
                return {"status": "timed_out", "unit_guid": str(guid)}
        return _describe(world, unit, self.tables.get(guid))

    def execute(self, world, args, target_field):
        emit_data(world, "threat_state", self.snapshot(world, args, target_field))
