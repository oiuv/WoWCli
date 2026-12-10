"""Temple of Kotmogu orb world states and carrier markers for build 18414."""

from dataclasses import dataclass
import math


MAP_ID = 998
WORLD_FIELDS = {
    6303: "alliance_resources", 6304: "horde_resources", 1600: "resource_limit",
    4247: "match_timer_visible", 4248: "match_minutes_remaining",
}
@dataclass(frozen=True)
class Orb:
    world_field: int
    entry: int
    aura: int
    position: tuple[float, float, float]


# This order matches OrbsWorldStates and GetOrbPickersGUID on the realm.
ORBS = {
    "blue_orb": Orb(6714, 212091, 121164, (1716.83, 1249.93, 13.5706)),
    "purple_orb": Orb(6715, 212092, 121175, (1850.26, 1416.77, 13.5709)),
    "green_orb": Orb(6716, 212093, 121176, (1716.78, 1416.64, 13.5709)),
    "orange_orb": Orb(6717, 212094, 121177, (1850.29, 1250.31, 13.5708)),
}
ORB_FIELDS = {orb.world_field: name for name, orb in ORBS.items()}
ORB_STATUS = {0: "held", 1: "available"}
_ORB_ENTRIES = {orb.entry: name for name, orb in ORBS.items()}


def visible_orbs(world, world_states):
    if world.pos is None:
        return []
    objects = []
    for obj in world.play.objs.values():
        name = _ORB_ENTRIES.get(obj.entry)
        if obj.kind != "go" or name is None or world_states.get(ORBS[name].world_field) == 0:
            continue
        position = obj.position()
        if position is not None:
            objects.append({
                "orb": name, "entry": obj.entry, "guid": str(obj.guid), "position": list(position),
                "distance": round(math.dist(world.pos, position), 2),
            })
    return sorted(objects, key=lambda row: (row["distance"], row["guid"]))


def associate_orbs(carriers, world_states):
    held = [orb for field, orb in ORB_FIELDS.items() if world_states.get(field) == 0]
    if all(world_states.get(field) in ORB_STATUS for field in ORB_FIELDS) and len(held) == len(carriers):
        return [dict(carrier, orb=orb) for carrier, orb in zip(carriers, held)]
    return [dict(carrier, orb=None) for carrier in carriers]
