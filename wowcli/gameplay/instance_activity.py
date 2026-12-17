"""Boss frames observed from the realm on the current instance map."""

import struct

from wowcli.gameplay.instance_attempts import InstanceAttempts
from wowcli.packet import read_raw_packed_guid
from wowcli.session import emit_data


UPDATE = 0x0332
ENGAGE, DISENGAGE, PRIORITY = 2, 3, 4
UNIT_FRAMES = {ENGAGE: "engaged", DISENGAGE: "disengaged", PRIORITY: "priority_changed"}
FRAME_FIELDS = {
    0: ("combat_resurrection_limit", ("limit",)),
    1: ("combat_resurrection_reset", ()),
    5: ("timer_added", ("value",)),
    6: ("objective_enabled", ("objective",)),
    7: ("objective_updated", ("objective", "value")),
    8: ("objective_disabled", ("objective",)),
    9: ("encounter_order_updated", ()),
    10: ("combat_resurrection_added", ()),
}


def describe_encounter_mask(catalog, map_id, difficulty_id, mask):
    if not mask:
        return []
    try:
        names = catalog.dungeon_encounter_names(map_id, difficulty_id)
    except (OSError, ValueError, struct.error):
        names = {}
    rows = []
    for index in range(32):
        if mask & (1 << index):
            entry, name = names.get(index, (None, None))
            rows.append({"index": index, "encounter_id": entry, "name": name})
    return rows


def decode_frame(reader):
    code = reader.read_u32()
    if code in UNIT_FRAMES:
        guid = read_raw_packed_guid(reader.read_u8)
        event = {"code": code, "event": UNIT_FRAMES[code], "unit_guid": str(guid), "priority": reader.read_u8()}
    elif code in FRAME_FIELDS:
        event_name, fields = FRAME_FIELDS[code]
        event = {"code": code, "event": event_name}
        for field in fields:
            event[field] = reader.read_u8()
    else:
        raise ValueError(f"unknown encounter frame {code}")
    if reader.remaining():
        raise ValueError("unexpected encounter frame trailer")
    return event


class InstanceEncounters:
    def __init__(self):
        self.active = {}
        self.last_update = None
        self.attempts = InstanceAttempts()

    def reset(self):
        self.active.clear()
        self.last_update = None

    def receive(self, world, reader):
        event = decode_frame(reader)
        event["map_id"] = world.map_id
        guid = event.get("unit_guid")
        if guid is not None:
            target = world.play.objs.get(int(guid))
            event["unit_entry"] = (target.entry or None) if target else None
            code = event["code"]
            if code == ENGAGE:
                self.active[guid] = event
            elif code == DISENGAGE:
                self.active.pop(guid, None)
            elif guid in self.active:
                self.active[guid] = dict(self.active[guid], priority=event["priority"])

        self.last_update = event
        self.attempts.observe_frame(world, event)
        emit_data(world, "instance_encounter", event)

    def execute(self, world, args):
        if args:
            raise ValueError("usage: instance-encounters")
        emit_data(world, "instance_encounters", {
            "status": "observed" if self.last_update is not None else "unobserved",
            "map_id": world.map_id, "active": list(self.active.values()), "last_update": self.last_update,
        })
