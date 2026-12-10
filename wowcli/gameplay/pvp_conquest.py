"""Isle of Conquest objectives and reinforcement counters in build 18414."""

import math


MAP_ID = 628
WORLD_FIELDS = {4226: "alliance_reinforcements", 4227: "horde_reinforcements"}

_NODE_STATES = ("neutral", "alliance_contested", "horde_contested",
                "alliance_controlled", "horde_controlled")
_NODE_FIELDS = {
    "docks": (4301, 4305, 4302, 4304, 4303),
    "hangar": (4296, 4300, 4297, 4299, 4298),
    "quarry": (4306, 4310, 4307, 4309, 4308),
    "refinery": (4311, 4315, 4312, 4314, 4313),
    "workshop": (4294, 4228, 4293, 4229, 4230),
    "alliance_keep": (4341, 4342, 4343, 4339, 4340),
    "horde_keep": (4346, 4347, 4348, 4344, 4345),
}
# Match the order in _NODE_STATES. Keeps start controlled and have no neutral banner.
BANNER_ENTRIES = {
    "docks": (195157, 195154, 195156, 195153, 195155),
    "hangar": (195158, 195144, 195145, 195132, 195130),
    "quarry": (195338, 195335, 195337, 195334, 195336),
    "refinery": (195343, 195340, 195342, 195339, 195341),
    "workshop": (195133, 195150, 195152, 195149, 195151),
    "alliance_keep": (None, 195397, 195399, 195396, 195398),
    "horde_keep": (None, 195392, 195394, 195391, 195393),
}
_BANNERS = {
    entry: (node, state)
    for node, entries in BANNER_ENTRIES.items()
    for entry, state in zip(entries, _NODE_STATES)
    if entry is not None
}
_GATE_FIELDS = {
    "alliance_front_gate": (4328, 4323),
    "alliance_west_gate": (4327, 4324),
    "alliance_east_gate": (4326, 4325),
    "horde_front_gate": (4317, 4322),
    # Match the gate entries and their destruction announcements on the realm.
    "horde_west_gate": (4319, 4320),
    "horde_east_gate": (4318, 4321),
}
ICON_FIELDS = {
    (field, 1): (node, state)
    for node, fields in _NODE_FIELDS.items()
    for field, state in zip(fields, _NODE_STATES)
}
ICON_FIELDS.update({
    (field, 1): (gate, state)
    for gate, fields in _GATE_FIELDS.items()
    for field, state in zip(fields, ("unbreached", "breached"))
})


def banner_locked(point, objectives):
    if point not in ("alliance_keep", "horde_keep"):
        return False
    team = point.removesuffix("_keep")
    return all(objectives.get(f"{team}_{side}_gate") == "unbreached" for side in ("front", "west", "east"))


def visible_banners(world, objectives):
    banners = []
    for obj in world.play.objs.values():
        banner = _BANNERS.get(obj.entry)
        if obj.kind != "go" or banner is None:
            continue
        point, state = banner
        position = obj.position()
        if position is None or objectives.get(point, state) != state:
            continue
        banners.append({
            "point": point, "state": state, "guid": str(obj.guid), "position": list(position),
            "distance": round(math.dist(world.pos, position), 2),
            "locked": banner_locked(point, objectives),
        })
    return sorted(banners, key=lambda row: (row["distance"], row["point"], row["guid"]))
