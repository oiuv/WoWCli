"""Zangarmarsh beacon, standard and graveyard observations for build 18414."""

SLUG = "zangarmarsh"
MAP_ID = 530
ZONE_ID = 3521
INITIAL_FIELD = 2653

_OWNERS = ("alliance", "horde", "neutral")
_BEACONS = {
    "east_beacon": ((2650, 2651, 2652), (2533, 2534, 2535)),
    "west_beacon": ((2644, 2645, 2646), (2527, 2528, 2529)),
}
_GRAVEYARD = (2648, 2649, 2647)
_SCOUT_FLAGS = {"alliance": (2655, 2656), "horde": (2658, 2657)}
_STANDARDS = {32430: "alliance", 32431: "horde"}
OBSERVED_FIELDS = {
    INITIAL_FIELD, *_GRAVEYARD, *(field for group in _BEACONS.values() for fields in group for field in fields),
    *(field for fields in _SCOUT_FLAGS.values() for field in fields),
}


def _owner(states, fields):
    return next((team for field, team in zip(fields, _OWNERS) if states.get(field) == 1), None)


def describe(states):
    if states.get(INITIAL_FIELD) != 1:
        return {}
    result = {"twin_spire_graveyard": _owner(states, _GRAVEYARD)}
    for name, (icons, bar) in _BEACONS.items():
        result[name] = _owner(states, icons)
        if bar[0] in states:
            result[name + "_capture_bar_visible"] = states[bar[0]]
        if states.get(bar[0]) == 1:
            result[name + "_capture_progress"] = states.get(bar[1])
            result[name + "_neutral_percent"] = states.get(bar[2])
    for team, (ready, unready) in _SCOUT_FLAGS.items():
        result[team + "_scout_flag_ready"] = True if states.get(ready) == 1 else (
            False if states.get(unready) == 1 else None
        )

    # The realm's fallback packet supplies Horde icons with both scouts inactive
    # and all six slider fields zero. Active snapshots leave the sliders local.
    if (all(result[point] == "horde" for point in (*_BEACONS, "twin_spire_graveyard"))
            and all(result[team + "_scout_flag_ready"] is False for team in _SCOUT_FLAGS)
            and all(states.get(field) == 0 for _, bar in _BEACONS.values() for field in bar)):
        return {}
    # A zone exit clears the map icons and scout fields entirely.
    if all(value is None for key, value in result.items() if "_capture_" not in key):
        return {}
    return result


def personal_standard(combat, guid):
    for _, aura in combat.auras.get(guid, {}).values():
        spell = aura["spell_id"]
        if spell in _STANDARDS:
            return {"status": "carrying", "faction": _STANDARDS[spell], "spell_id": spell}
    status = "not_active" if guid in combat.complete_auras else "unobserved"
    return {"status": status, "faction": None, "spell_id": None}
