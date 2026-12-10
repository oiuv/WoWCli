"""Observations of the flags that players can interact with in battlegrounds."""

import math


def _visible(world, objectives, lookup, banner_locked=None):
    banners = []
    for obj in world.play.objs.values():
        if obj.kind != "go":
            continue
        position = obj.position()
        if position is None:
            continue
        banner = lookup(obj.entry, position)
        if banner is None:
            continue
        point, state = banner
        if objectives.get(point, state) != state:
            continue
        row = {"point": point, "state": state, "guid": str(obj.guid), "position": list(position),
               "distance": round(math.dist(world.pos, position), 2)}
        if banner_locked is not None:
            row["locked"] = banner_locked(point, objectives)
        banners.append(row)
    return sorted(banners, key=lambda row: (row["distance"], row["point"], row["guid"]))


def visible(world, objectives, entries, banner_locked):
    return _visible(world, objectives, lambda entry, _position: entries.get(entry), banner_locked)


def visible_by_position(world, objectives, anchors, states):
    def lookup(entry, position):
        state = states.get(entry)
        if state is None:
            return None
        return next(((point, state) for point, anchor in anchors.items()
                     if math.dist(anchor, position) <= 1), None)

    return _visible(world, objectives, lookup)
