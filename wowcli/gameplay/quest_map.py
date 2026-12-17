"""Summarize the realm's active quest markers without moving the character."""

import math

from wowcli.gameplay import quest_navigation


USAGE = "usage: quest-map [map=current|all|ID] [state=all|incomplete|complete|failed] [kind=all|objective|turn-in]"


def _state(world, state):
    active = {quest: world.play.quest_status(quest) for quest in sorted(world.play.quest_log())}
    return {quest: status for quest, status in active.items() if state in ("all", status)}


def describe_marker(marker, map_id, pos):
    center, points = quest_navigation.marker_geometry(marker)
    if center is None:
        return None
    index = marker["objective_index"]
    kind = "turn-in" if index == -1 else ("objective" if index >= 0 else "guidance")
    distance = math.dist(pos[:2], center) if pos is not None and marker["map"] == map_id else None
    return {"kind": kind, "blob": marker["blob"], "objective_index": index,
            "objective_id": marker["objective"] or None, "map": marker["map"],
            "area": marker["area"], "floor": marker["floor"], "point_count": len(points),
            "center": [round(value, 2) for value in center],
            "distance_yards": round(distance, 2) if distance is not None else None}


def _distance(marker):
    distance = marker["distance_yards"]
    return distance if distance is not None else math.inf


def overview(world, discovery, writer, args):
    options = {}
    for token in args:
        key, separator, value = token.partition("=")
        if key not in ("map", "state", "kind") or key in options or not separator:
            raise ValueError(USAGE)
        options[key] = value
    selected_map = options.get("map", "current")
    if selected_map not in ("current", "all"):
        if not selected_map.isdecimal() or len(selected_map) > 10 or int(selected_map) > 0xFFFFFFFF:
            raise ValueError(USAGE)
        selected_map = int(selected_map)
    state, kind = options.get("state", "all"), options.get("kind", "all")
    if state not in ("all", "incomplete", "complete", "failed") or kind not in ("all", "objective", "turn-in"):
        raise ValueError(USAGE)
    if world.map_id is None or world.play.me() is None:
        raise ValueError("wait for the player and map to load")

    discovery.prime_quests(world, _state(world, state))
    requested = _state(world, state)
    responses = discovery.lookup_marker_batch(world, writer, requested)
    active = _state(world, state)
    map_id = world.map_id
    pos = world.pos
    displayed_map = map_id if selected_map == "current" else selected_map
    rows, unresolved = [], []
    for quest in requested:
        if quest not in active:
            continue
        title = discovery.quests.get(quest, {}).get("title")
        markers = [describe_marker(blob, map_id, pos) for blob in responses.get(quest, ())]
        available = [marker for marker in markers if marker is not None]
        shown = [marker for marker in available if (displayed_map == "all" or displayed_map == marker["map"])
                 and kind in ("all", marker["kind"])]
        shown.sort(key=lambda marker: (_distance(marker), marker["map"], marker["floor"], marker["blob"]))
        if quest not in responses:
            unresolved.append(quest)
            marker_status = "unconfirmed"
        elif not available:
            marker_status = "no_markers"
        else:
            marker_status = "shown" if shown else "filtered"
        rows.append({"quest": quest, "title": title, "quest_status": active[quest],
                     "marker_status": marker_status, "marker_maps": sorted({m["map"] for m in available}),
                     "markers": shown})

    def rank(row):
        return min((_distance(marker) for marker in row["markers"]), default=math.inf), row["quest"]

    rows.sort(key=rank)
    return {"status": "partial" if unresolved else "ok", "current_map": map_id, "map": displayed_map,
            "state": state, "kind": kind, "requested_count": len(requested), "unconfirmed_quests": unresolved,
            "quests": rows}
