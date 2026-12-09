"""Strand of the Ancients sides, objectives and round clock."""

import time

MAP_ID = 607
WORLD_FIELDS = {3564: "round_timer_visible", 3557: "round_ends_at"}
OTHER_TEAM = {"alliance": "horde", "horde": "alliance"}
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
