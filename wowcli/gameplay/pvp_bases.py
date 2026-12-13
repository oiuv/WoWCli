"""Named capture points and team resource fields for Arathi Basin and Gilneas."""

import math

from wowcli.gameplay import pvp_banners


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
# The server reuses the same four faction banner entries at every node.
BANNER_POSITIONS = {
    529: {
        "stables": (1166.785, 1200.132, -56.70859),
        "blacksmith": (977.0156, 1046.616, -44.80923),
        "farm": (806.1821, 874.2723, -55.99371),
        "lumber_mill": (856.1419, 1148.902, 11.18469),
        "gold_mine": (1146.923, 848.1782, -110.917),
    },
    761: {
        "lighthouse": (1057.790, 1278.285, 3.15),
        "waterworks": (980.0446, 948.7411, 12.65),
        "mine": (1251.010, 958.2685, 5.60),
    },
}
BANNER_STATES = {
    180058: "alliance_controlled", 180059: "alliance_contested",
    180060: "horde_controlled", 180061: "horde_contested",
    **dict.fromkeys(range(180087, 180092), "neutral"),
    **dict.fromkeys(range(208779, 208782), "neutral"),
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


def known_points(world, objectives, banners):
    """Map positions remain useful beyond the visibility of live game objects."""
    visible = {row["point"] for row in banners}
    points = [{"point": point, "position": list(anchor), "state": objectives.get(point),
               "distance": round(math.dist(world.pos, anchor), 2), "banner_visible": point in visible}
              for point, anchor in BANNER_POSITIONS[world.map_id].items()]
    return sorted(points, key=lambda row: (row["distance"], row["point"]))


def visible_banners(world, objectives):
    return pvp_banners.visible_by_position(world, objectives, BANNER_POSITIONS.get(world.map_id, {}), BANNER_STATES)
