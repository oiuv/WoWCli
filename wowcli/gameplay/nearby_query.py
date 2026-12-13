"""Distance and template lookups shared by NPC service and quest giver searches."""

import math

from wowcli.gameplay import transports


def parse(args, usage, filter_key, choices):
    radius = selected = limit = None
    for arg in args:
        key, sep, value = arg.partition("=")
        if not sep and radius is None:
            try:
                radius = float(arg)
            except ValueError:
                raise ValueError(usage) from None
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError("radius must be positive")
        elif sep and key == filter_key and selected is None:
            selected = value.casefold().replace("-", "_")
            if selected not in choices:
                raise ValueError(f"{filter_key} must be one of " + ", ".join(choices))
        elif sep and key == "limit" and limit is None:
            if not value.isdecimal() or int(value) < 1:
                raise ValueError("limit must be a positive whole number")
            limit = int(value)
        else:
            raise ValueError(usage)
    return radius or 100.0, selected, limit


def closest(world, candidates, radius, limit):
    """Measure one snapshot, then request names only for the returned rows."""
    frame = transports.passenger_frame(world)
    observer = frame.fields(world.transport_local) if frame else {}
    origin = observer.get("position", world.pos)
    matches = []
    for obj, details in candidates:
        projected = frame.project(obj) if frame else {}
        position = projected.get("position") or obj.position()
        if position is None:
            continue
        distance = math.dist(origin, position)
        if not math.isfinite(distance) or distance > radius:
            continue
        row = {"guid": str(obj.guid), "entry": obj.entry, "position": position, **projected,
               "distance": round(distance, 1), **details}
        matches.append((distance, obj.guid, (obj.kind, obj.entry), row))

    matches.sort(key=lambda match: match[:2])
    selected = matches[:limit]
    summary = {"map": world.map_id, **observer, "radius": radius, "matched": len(matches)}
    names = world.quest_discovery.template_names(world, (key for _, _, key, _ in selected))
    return summary, [dict(row, name=names[key]) for _, _, key, row in selected]
