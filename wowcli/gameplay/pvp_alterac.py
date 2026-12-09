"""Alterac Valley reinforcement counters and named objective icons."""

MAP_ID = 30
WORLD_FIELDS = {
    3127: "alliance_reinforcements", 3128: "horde_reinforcements",
    3134: "alliance_reinforcements_visible", 3133: "horde_reinforcements_visible",
}

_GRAVEYARDS = {
    "stormpike_aid_station": (1325, 1326, 1327, 1328),
    "stormpike_graveyard": (1333, 1335, 1334, 1336),
    "stoneheart_graveyard": (1302, 1304, 1301, 1303),
    "snowfall_graveyard": (1341, 1343, 1342, 1344),
    "iceblood_graveyard": (1346, 1348, 1347, 1349),
    "frostwolf_graveyard": (1337, 1339, 1338, 1340),
    "frostwolf_relief_hut": (1329, 1331, 1330, 1332),
}
_GRAVEYARD_STATES = ("alliance_controlled", "alliance_contested", "horde_controlled", "horde_contested")

# A tower's opposing-faction control icon means the tower was destroyed.
_TOWERS = {
    "dun_baldar_south_bunker": (1361, 1378, 1370, "alliance", "horde"),
    "dun_baldar_north_bunker": (1362, 1379, 1371, "alliance", "horde"),
    "icewing_bunker": (1363, 1380, 1372, "alliance", "horde"),
    "stoneheart_bunker": (1364, 1381, 1373, "alliance", "horde"),
    "iceblood_tower": (1385, 1390, 1368, "horde", "alliance"),
    "tower_point": (1384, 1389, 1367, "horde", "alliance"),
    "frostwolf_east_tower": (1383, 1388, 1366, "horde", "alliance"),
    "frostwolf_west_tower": (1382, 1387, 1365, "horde", "alliance"),
}

ICON_FIELDS = {
    (field, 1): (graveyard, state)
    for graveyard, fields in _GRAVEYARDS.items()
    for field, state in zip(fields, _GRAVEYARD_STATES)
}
for tower, (standing, contested, destroyed, owner, attacker) in _TOWERS.items():
    ICON_FIELDS[(standing, 1)] = (tower, owner + "_controlled")
    ICON_FIELDS[(contested, 1)] = (tower, attacker + "_contested")
    ICON_FIELDS[(destroyed, 1)] = (tower, "destroyed")

ICON_FIELDS.update({
    (1966, 1): ("snowfall_graveyard", "neutral"),
    (1358, 1): ("irondeep_mine", "alliance_controlled"),
    (1359, 1): ("irondeep_mine", "horde_controlled"),
    (1360, 1): ("irondeep_mine", "neutral"),
    (1355, 1): ("coldtooth_mine", "alliance_controlled"),
    (1356, 1): ("coldtooth_mine", "horde_controlled"),
    (1357, 1): ("coldtooth_mine", "neutral"),
})
