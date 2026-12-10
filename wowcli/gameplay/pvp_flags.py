"""Interactable flag objects from the character's current battleground view."""

import math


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
