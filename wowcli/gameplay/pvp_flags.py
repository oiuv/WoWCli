"""Interactable flag objects from the character's current battleground view."""

import math


# Owner-indexed state fields and the spells carried by the player holding each flag.
TEAM_FLAG_FIELDS = {"alliance": 1545, "horde": 1546}
FLAG_AURAS = {"alliance": 23335, "horde": 23333, "neutral": 34976}
FLAG_BASES = {
    489: {"alliance": (1540.423, 1481.325, 351.8284), "horde": (916.0226, 1434.405, 345.413)},
    726: {"alliance": (2118.210, 191.621, 44.052), "horde": (1578.380, 344.037, 2.419)},
    566: {"neutral": (2174.782, 1569.055, 1160.362)},
}
DELIVERY_TRIGGERS = {
    489: {"alliance": 3646, "horde": 3647},
    726: {"alliance": 5904, "horde": 5905},
    566: {"blood_elf_tower": 4476, "fel_reaver_ruins": 4514, "mage_tower": 4516, "draenei_ruins": 4518},
}


TEAM_FLAGS = {
    179830: ("alliance", "at_base"), 179831: ("horde", "at_base"),
    179785: ("alliance", "dropped"), 179786: ("horde", "dropped"),
}
FLAG_TEMPLATES = {
    489: TEAM_FLAGS,  # Warsong Gulch
    726: TEAM_FLAGS,  # Twin Peaks
    566: {184141: ("neutral", "at_base"), 184142: ("neutral", "dropped")},
}


def visible_flags(world):
    if world.pos is None:
        return []
    templates = FLAG_TEMPLATES.get(world.map_id, {})
    flags = []
    for obj in world.play.objs.values():
        if obj.kind != "go" or obj.entry not in templates:
            continue
        position = obj.position()
        if position is not None:
            owner, status = templates[obj.entry]
            flags.append({
                "flag_owner": owner, "status": status, "entry": obj.entry, "guid": str(obj.guid),
                "position": list(position), "distance": round(math.dist(world.pos, position), 2),
            })
    return sorted(flags, key=lambda flag: (flag["distance"], flag["guid"]))
