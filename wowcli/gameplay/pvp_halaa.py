"""Nagrand Halaa observations from build 18414 world states."""

SLUG = "halaa"
MAP_ID = 530
ZONE_ID = 3518
INITIAL_FIELD = 2493
_GUARDS_REMAINING = 2491
_GUARD_FACTIONS = {2502: "alliance", 2503: "horde"}
_CAPTURE_BAR_VISIBLE = 2495
_CAPTURE_BAR_PROGRESS = 2494
_CAPTURE_BAR_NEUTRAL_PERCENT = 2497

_HALAA = {
    2673: "alliance",
    2672: "horde",
    2676: "alliance_contested",
    2677: "horde_contested",
    2671: "neutral",
}
_ROOSTS = {
    "north_roost": (2664, 2663, 2662, 2762),
    "south_roost": (2669, 2668, 2670, 2760),
    "west_roost": (2666, 2665, 2667, 2761),
    "east_roost": (2661, 2660, 2659, 2763),
}
_ROOST_STATES = ("alliance_ready", "horde_ready", "alliance_destroyed", "horde_destroyed")
OBSERVED_FIELDS = {
    INITIAL_FIELD, _GUARDS_REMAINING, _CAPTURE_BAR_VISIBLE, _CAPTURE_BAR_PROGRESS, _CAPTURE_BAR_NEUTRAL_PERCENT,
    *_GUARD_FACTIONS, *_HALAA, *(field for fields in _ROOSTS.values() for field in fields),
}


def _icon(states, fields, labels):
    return next((label for field, label in zip(fields, labels) if states.get(field) == 1), None)


def describe(states):
    # The non-PvP fallback and zone exit both set the guard limit to zero.
    if states.get(INITIAL_FIELD, 0) <= 0:
        return {}
    ownership = _icon(states, _HALAA, _HALAA.values())
    defending = ownership if ownership in ("alliance", "horde") else _icon(
        states, _GUARD_FACTIONS, _GUARD_FACTIONS.values()
    )
    result = {
        "halaa": ownership,
        "defending_team": defending,
        "guards_remaining": states.get(_GUARDS_REMAINING) if defending else None,
        "guard_limit": states[INITIAL_FIELD],
    }
    result.update((name, _icon(states, fields, _ROOST_STATES)) for name, fields in _ROOSTS.items())
    if _CAPTURE_BAR_VISIBLE in states:
        result["capture_bar_visible"] = states[_CAPTURE_BAR_VISIBLE]
    if states.get(_CAPTURE_BAR_VISIBLE) == 1:
        result["capture_bar_progress"] = states.get(_CAPTURE_BAR_PROGRESS)
        result["capture_bar_neutral_percent"] = states.get(_CAPTURE_BAR_NEUTRAL_PERCENT)
    return result
