"""Tol Barad battlefield observations from build 18414 world states."""

SLUG = "tol_barad"
MAP_ID = 732
ZONE_ID = 5095
BATTLE = 5344
INITIAL_FIELD = BATTLE
PREPARATIONS = 5684
NEXT_BATTLE_AT = 5332
BATTLE_ENDS_AT = 5333
CAPTURE_BAR_VISIBLE = 5376
DEFENDERS = {5470: "alliance", 5469: "horde"}
ATTACKERS = {5546: "alliance", 5547: "horde"}

COUNTERS = {5348: "captured_bases", 5347: "towers_destroyed", 5349: "captured_bases_visible",
            5350: "towers_destroyed_visible", CAPTURE_BAR_VISIBLE: "capture_bar_visible"}

# Prefer the live capturing icon over the neutral icon, which may remain set
# from the initial packet until the next full update.
_BASE_STATES = ("horde_controlled", "horde_capturing", "alliance_capturing", "alliance_controlled", "neutral")
_BASE_FIELDS = {
    "ironclad_garrison": (5418, 5419, 5421, 5422, 5420),
    "wardens_vigil": (5423, 5424, 5426, 5427, 5425),
    "slagworks": (5428, 5429, 5431, 5432, 5430),
}
_TOWER_STATES = ("destroyed", "horde_damaged", "alliance_damaged", "horde_intact", "alliance_intact")
_TOWER_FIELDS = {
    "west_spire": (5435, 5434, 5437, 5433, 5436),
    "south_spire": (5440, 5439, 5442, 5438, 5441),
    "east_spire": (5445, 5444, 5447, 5443, 5446),
}
OBSERVED_FIELDS = {BATTLE, PREPARATIONS, NEXT_BATTLE_AT, BATTLE_ENDS_AT, 5377, 5378,
                   *COUNTERS, *DEFENDERS, *ATTACKERS}
OBSERVED_FIELDS.update(field for fields in (*_BASE_FIELDS.values(), *_TOWER_FIELDS.values()) for field in fields)


def _enabled(states, fields, labels):
    return next((label for field, label in zip(fields, labels) if states.get(field) == 1), None)


def describe(states):
    if BATTLE not in states:
        return {}
    fighting = states[BATTLE] == 1
    phase = "battle" if fighting else "preparations" if states.get(PREPARATIONS) == 1 else "peace"
    result = {label: states[field] for field, label in COUNTERS.items() if field in states}
    result.update({
        "phase": phase,
        "defending_team": _enabled(states, DEFENDERS, DEFENDERS.values()),
        "attacking_team": _enabled(states, ATTACKERS, ATTACKERS.values()) if fighting else None,
        "next_battle_at": (states.get(NEXT_BATTLE_AT) or None) if not fighting else None,
        "battle_ends_at": (states.get(BATTLE_ENDS_AT) or None) if fighting else None,
    })
    for fields, labels in ((_BASE_FIELDS, _BASE_STATES), (_TOWER_FIELDS, _TOWER_STATES)):
        result.update((objective, _enabled(states, icons, labels)) for objective, icons in fields.items())
    if states.get(CAPTURE_BAR_VISIBLE) == 1:
        result["capture_bar_progress"] = states.get(5377)
        result["capture_bar_neutral_percent"] = states.get(5378)
    return result
