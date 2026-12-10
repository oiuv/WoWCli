"""Wintergrasp battlefield observations from build 18414 world states."""

SLUG = "wintergrasp"
MAP_ID = 571
ZONE_ID = 4197
BATTLE = 3710
INITIAL_FIELD = BATTLE
DEADLINE = 3781
DEFENDER = 3802
ATTACKER = 3803
CAPTURE_BAR_VISIBLE = 3501
CAPTURE_BAR_PROGRESS = 3502
CAPTURE_BAR_NEUTRAL_PERCENT = 3508

_TEAMS = {0: "alliance", 1: "horde"}
_VEHICLES = {
    3490: "horde_vehicles",
    3491: "horde_vehicle_limit",
    3680: "alliance_vehicles",
    3681: "alliance_vehicle_limit",
}
_WORKSHOPS = {
    3698: "keep_west_workshop",
    3699: "keep_east_workshop",
    3700: "broken_temple_workshop",
    3701: "sunken_ring_workshop",
    3702: "westpark_workshop",
    3703: "eastpark_workshop",
}
_WORKSHOP_OWNERS = {1: "neutral", 4: "horde", 7: "alliance"}
_BUILDINGS = {
    3704: "west_tower",
    3705: "south_tower",
    3706: "east_tower",
    3711: "keep_northwest_tower",
    3712: "keep_northeast_tower",
    3713: "keep_southwest_tower",
    3714: "keep_southeast_tower",
    3763: "fortress_gate",
    3773: "vault_gate",
}
_BUILDING_STATES = {
    1: "neutral_intact", 2: "neutral_damaged", 3: "neutral_destroyed",
    4: "horde_intact", 5: "horde_damaged", 6: "horde_destroyed",
    7: "alliance_intact", 8: "alliance_damaged", 9: "alliance_destroyed",
}
OBSERVED_FIELDS = {
    BATTLE, DEADLINE, DEFENDER, ATTACKER, CAPTURE_BAR_VISIBLE, CAPTURE_BAR_PROGRESS, CAPTURE_BAR_NEUTRAL_PERCENT,
    *_VEHICLES, *_WORKSHOPS, *_BUILDINGS,
}


def describe(states):
    if BATTLE not in states:
        return {}
    fighting = states[BATTLE] == 1
    deadline = states.get(DEADLINE) or None
    result = {
        "phase": "battle" if fighting else "peace",
        "defending_team": _TEAMS.get(states.get(DEFENDER)),
        "attacking_team": _TEAMS.get(states.get(ATTACKER)) if fighting else None,
        "next_battle_at": None if fighting else deadline,
        "battle_ends_at": deadline if fighting else None,
    }
    result.update((name, states[field]) for field, name in _VEHICLES.items() if field in states)
    result.update((name, _WORKSHOP_OWNERS.get(states[field])) for field, name in _WORKSHOPS.items() if field in states)
    result.update((name, _BUILDING_STATES.get(states[field])) for field, name in _BUILDINGS.items() if field in states)
    if CAPTURE_BAR_VISIBLE in states:
        result["capture_bar_visible"] = states[CAPTURE_BAR_VISIBLE]
    if states.get(CAPTURE_BAR_VISIBLE) == 1:
        result["capture_bar_progress"] = states.get(CAPTURE_BAR_PROGRESS)
        result["capture_bar_neutral_percent"] = states.get(CAPTURE_BAR_NEUTRAL_PERCENT)
    return result
