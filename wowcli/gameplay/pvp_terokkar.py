"""Terokkar Forest towers and lock state from build 18414 world states."""

SLUG = "terokkar_forest"
MAP_ID = 530
ZONE_ID = 3519
INITIAL_FIELD = 2620
_ALLIANCE_COUNT = 2621
_HORDE_COUNT = 2622
_CAPTURE_BAR_VISIBLE = 2623
_CAPTURE_BAR_NEUTRAL_PERCENT = 2624
_CAPTURE_BAR_PROGRESS = 2625
LOCK_HOURS = 2509
_LOCK_MINUTES_TENS = 2512
_LOCK_MINUTES_ONES = 2510
LOCK_TIME_FIELDS = {LOCK_HOURS, _LOCK_MINUTES_TENS, _LOCK_MINUTES_ONES}

_LOCKED_TEAMS = {2767: "alliance", 2768: "horde", 2508: "neutral"}
_TOWERS = {
    "northwest_tower": (2683, 2682, 2681),
    "north_tower": (2684, 2685, 2686),
    "northeast_tower": (2688, 2689, 2690),
    "southeast_tower": (2694, 2695, 2696),
    "south_tower": (2691, 2692, 2693),
}
_OWNERS = ("alliance", "horde", "neutral")
OBSERVED_FIELDS = {
    INITIAL_FIELD, _ALLIANCE_COUNT, _HORDE_COUNT, _CAPTURE_BAR_VISIBLE, _CAPTURE_BAR_NEUTRAL_PERCENT,
    _CAPTURE_BAR_PROGRESS, *LOCK_TIME_FIELDS, *_LOCKED_TEAMS,
    *(field for fields in _TOWERS.values() for field in fields),
}


def describe(states):
    if INITIAL_FIELD not in states:
        return {}
    locked_by = next((name for field, name in _LOCKED_TEAMS.items() if states.get(field) == 1), None)
    towers = {tower: next((owner for field, owner in zip(fields, _OWNERS) if states.get(field) == 1), None)
              for tower, fields in _TOWERS.items()}
    if not any(towers.values()) or (locked_by is None and states[INITIAL_FIELD] != 1):
        return {}
    result = {
        "phase": "locked" if locked_by is not None else "contesting",
        "locked_by": locked_by,
        "alliance_towers": states.get(_ALLIANCE_COUNT),
        "horde_towers": states.get(_HORDE_COUNT),
        **towers,
    }
    if locked_by is not None and LOCK_TIME_FIELDS <= states.keys():
        hours, tens, ones = (states[field] for field in (LOCK_HOURS, _LOCK_MINUTES_TENS, _LOCK_MINUTES_ONES))
        if 0 <= tens <= 5 and 0 <= ones <= 9 and 0 <= hours * 60 + tens * 10 + ones <= 360:
            result["lock_remaining_minutes"] = hours * 60 + tens * 10 + ones
    if _CAPTURE_BAR_VISIBLE in states:
        result["capture_bar_visible"] = states[_CAPTURE_BAR_VISIBLE]
    if states.get(_CAPTURE_BAR_VISIBLE) == 1:
        result["capture_bar_progress"] = states.get(_CAPTURE_BAR_PROGRESS)
        result["capture_bar_neutral_percent"] = states.get(_CAPTURE_BAR_NEUTRAL_PERCENT)
    return result
