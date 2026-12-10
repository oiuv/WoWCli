"""Observations of battleground flags with unique gameobject entries."""

import math


def visible(world, objectives, entries, banner_locked):
    banners = []
    for obj in world.play.objs.values():
        banner = entries.get(obj.entry)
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
