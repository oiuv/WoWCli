"""Report recent realm threat snapshots for visible creatures."""

import math
import time
from typing import NamedTuple

from wowcli.gameplay import targeting, threat_packets
from wowcli.session import emit_data


class Table(NamedTuple):
    changed: float
    victim: int
    values: dict


def _describe(world, unit, table):
    result = {"unit_guid": str(unit.guid), "unit_entry": unit.entry, "victim_guid": None, "members": []}
    if table is None:
        return dict(result, status="no_threat_observed")
    result["age_ms"] = max(0, int((time.monotonic() - table.changed) * 1000))
    if not table.values:
        return dict(result, status="cleared")
    if table.victim:
        result["victim_guid"] = str(table.victim)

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
