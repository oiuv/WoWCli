"""Named capture points and team resource fields for Arathi Basin and Gilneas."""

TEAM_FIELDS = {
    1776: "alliance_resources", 1777: "horde_resources",
    1779: "alliance_bases", 1778: "horde_bases",
    1780: "resource_limit", 1955: "near_victory_threshold",
}

# Both maps use the same icon slots for differently named points.
# Each tuple holds the neutral icon and the first of four faction icons.
POINTS_BY_MAP = {
    529: {
        "stables": (1842, 1767),
        "blacksmith": (1846, 1782),
        "farm": (1845, 1772),
        "lumber_mill": (1844, 1792),
        "gold_mine": (1843, 1787),
    },
    761: {
        "lighthouse": (1842, 1767),
        "waterworks": (1846, 1782),
        "mine": (1845, 1772),
    },
}
FACTION_ICONS = ("alliance_controlled", "horde_controlled", "alliance_contested", "horde_contested")

POINT_FIELDS = {}
for map_id, points in POINTS_BY_MAP.items():
    fields = {}
    for name, (neutral, first_faction_icon) in points.items():
        fields[neutral] = (name, "neutral")
        for offset, state in enumerate(FACTION_ICONS):
            fields[first_faction_icon + offset] = (name, state)
    POINT_FIELDS[map_id] = fields
