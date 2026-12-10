"""Hellfire Peninsula tower observations from build 18414 world states."""

SLUG = "hellfire_peninsula"
MAP_ID = 530
ZONE_ID = 3483
INITIAL_FIELD = 2478
_ALLIANCE_DISPLAY = 2490
_HORDE_DISPLAY = 2489
_ALLIANCE_COUNT = 2476
_HORDE_COUNT = INITIAL_FIELD
_CAPTURE_BAR_VISIBLE = 2473
_CAPTURE_BAR_PROGRESS = 2474
_CAPTURE_BAR_NEUTRAL_PERCENT = 2475

_TOWERS = {
    "broken_hill": (2483, 2484, 2485),
    "the_overlook": (2480, 2481, 2482),
    "the_stadium": (2471, 2470, 2472),
}
_OWNERS = ("alliance", "horde", "neutral")
OBSERVED_FIELDS = {
    _ALLIANCE_DISPLAY, _HORDE_DISPLAY, _ALLIANCE_COUNT, _HORDE_COUNT,
    _CAPTURE_BAR_VISIBLE, _CAPTURE_BAR_PROGRESS, _CAPTURE_BAR_NEUTRAL_PERCENT,
    *(field for fields in _TOWERS.values() for field in fields),
}


def describe(states):
    if INITIAL_FIELD not in states or states.get(_ALLIANCE_DISPLAY) == 0 or states.get(_HORDE_DISPLAY) == 0:
        return {}
    result = {
        "alliance_towers": states.get(_ALLIANCE_COUNT),
        "horde_towers": states.get(_HORDE_COUNT),
    }
    for name, fields in _TOWERS.items():
        result[name] = next((owner for field, owner in zip(fields, _OWNERS) if states.get(field) == 1), None)

    # Without the outdoor PvP script the realm sends three Horde icons and zero towers.
    if (result["alliance_towers"] == result["horde_towers"] == 0
            and all(result[tower] == "horde" for tower in _TOWERS)
            and states.get(_CAPTURE_BAR_VISIBLE) == 0):
        return {}

    if _CAPTURE_BAR_VISIBLE in states:
        result["capture_bar_visible"] = states[_CAPTURE_BAR_VISIBLE]
    if states.get(_CAPTURE_BAR_VISIBLE) == 1:
        result["capture_bar_progress"] = states.get(_CAPTURE_BAR_PROGRESS)
        result["capture_bar_neutral_percent"] = states.get(_CAPTURE_BAR_NEUTRAL_PERCENT)
    return result
