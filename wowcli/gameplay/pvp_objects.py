"""Visible battleground gameobjects and destructible building health."""

import math


_GO_BYTES_1 = 0x012  # Byte 3 is the destructible building's 0-255 health bar.


def gate_health(world, guid):
    obj = world.play.objs.get(int(guid))
    word = obj.u32(_GO_BYTES_1, None) if obj is not None else None
    return word >> 24 if word is not None else None


def health_change(before, after):
    if before is None or after is None:
        return {}
    return {"previous_gate_health_pct": round(before * 100 / 255, 1),
            "gate_health_pct": round(after * 100 / 255, 1)}


def visible_gates(world, names, objectives):
    """The map icon can stay intact even after the health byte decreases."""
    gates = visible_objects(world, names)
    for row in gates:
        gate = names[row["entry"]]
        health = gate_health(world, row["guid"])
        row.update(gate=gate, state=objectives.get(gate), health_byte=health,
                   health_pct=round(health * 100 / 255, 1) if health is not None else None)
    return gates


def unavailable(world, map_id):
    play = world.play
    if (world.map_id != map_id or world.pos is None or play.is_dead()
            or play.vehicle or play.flight.airborne or world.on_transport):
        return "character_unavailable"
    return None


def visible_objects(world, entries):
    if world.pos is None:
        return []
    rows = []
    for obj in world.play.objs.values():
        if obj.kind != "go" or obj.entry not in entries:
            continue
        position = obj.position()
        if position is not None:
            rows.append({"guid": str(obj.guid), "entry": obj.entry, "position": list(position),
                         "distance": round(math.dist(world.pos, position), 2)})
    return sorted(rows, key=lambda row: (row["distance"], row["guid"]))
