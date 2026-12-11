"""Strand of the Ancients sides, objectives and round clock."""

import math
import time

from wowcli.gameplay import pvp_banners


MAP_ID = 607
TITAN_RELIC_ENTRY = 192834
SEAFORIUM_PILE_ENTRY = 190753
GATE_ENTRIES = {
    "green_gate": 190722, "yellow_gate": 190727, "blue_gate": 190724,
    "red_gate": 190726, "purple_gate": 190723, "ancient_gate": 192549,
}
TIMER_VISIBLE_FIELD = 3564
ROUND_END_FIELD = 3557
WORLD_FIELDS = {TIMER_VISIBLE_FIELD: "round_timer_visible", ROUND_END_FIELD: "round_ends_at"}
OTHER_TEAM = {"alliance": "horde", "horde": "alliance"}
BANNER_ENTRIES = {
    "left_graveyard": (191308, 191307),
    "right_graveyard": (191306, 191305),
    "central_graveyard": (191310, 191309),
}
_BANNERS = {
    entry: (point, owner)
    for point, entries in BANNER_ENTRIES.items()
    for entry, owner in zip(entries, ("alliance", "horde"))
}
_GATE_FIELDS = {
    3623: "green_gate", 3620: "blue_gate", 3617: "red_gate",
    3614: "purple_gate", 3638: "yellow_gate", 3849: "ancient_gate",
}
_GATE_STATES = {1: "intact", 2: "damaged", 3: "destroyed"}

ICON_FIELDS = {
    (4352, 1): ("attacking_team", "alliance"),
    (4353, 1): ("attacking_team", "horde"),
    (3635, 1): ("left_graveyard", "alliance"),
    (3633, 1): ("left_graveyard", "horde"),
    (3636, 1): ("right_graveyard", "alliance"),
    (3632, 1): ("right_graveyard", "horde"),
    (3637, 1): ("central_graveyard", "alliance"),
    (3634, 1): ("central_graveyard", "horde"),
}
ICON_FIELDS.update({
    (field, value): (gate, status)
    for field, gate in _GATE_FIELDS.items()
    for value, status in _GATE_STATES.items()
})


def banner_locked(point, objectives):
    outer_breached = any(objectives.get(gate) == "destroyed" for gate in ("green_gate", "blue_gate"))
    if not outer_breached:
        return True
    return point == "central_graveyard" and not any(
        objectives.get(gate) == "destroyed" for gate in ("red_gate", "purple_gate")
    )


def visible_banners(world, objectives):
    return pvp_banners.visible(world, objectives, _BANNERS, banner_locked)


def unavailable(world):
    play = world.play
    if (world.map_id != MAP_ID or world.pos is None or play.is_dead()
            or play.vehicle or play.flight.airborne or world.on_transport):
        return "character_unavailable"
    return None


def round_block(world, attacker):
    if error := unavailable(world):
        return error
    match = world.pvp_match
    if match.scoreboard and match.scoreboard["finished"]:
        return "match_finished"
    if match.objective_icons.get("attacking_team") != attacker:
        return "round_changed"
    if match.world_states.get(TIMER_VISIBLE_FIELD) != 1:
        return "round_inactive"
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


def visible_relic(world, objectives):
    relic = next(iter(visible_objects(world, {TITAN_RELIC_ENTRY})), None)
    if relic is not None:
        del relic["entry"]
        relic["locked"] = objectives.get("ancient_gate") != "destroyed"
    return relic


def describe_round(objectives):
    attacker = objectives.get("attacking_team")
    if attacker is not None:
        objectives["defending_team"] = OTHER_TEAM[attacker]

    visible = objectives.setdefault("round_timer_visible", 0)
    ends_at = objectives.get("round_ends_at", 0)
    if visible == 1 and ends_at > 0:
        objectives["round_seconds_remaining"] = max(0, ends_at - int(time.time()))
    else:
        objectives.pop("round_ends_at", None)
