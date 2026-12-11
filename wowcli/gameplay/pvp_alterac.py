"""Alterac Valley objectives, army strength, and mine captures."""

import math

from wowcli.gameplay import pvp_banners


MAP_ID = 30
DEFAULT_MINE_TIMEOUT = 420
_MINE_ENGAGE_RANGE = 3.0
_MINE_CONFIRM_WAIT = 6.0
# The realm spawns the current owner's chief at the same position after each capture.
MINES = {
    "irondeep_mine": ((865.554, -438.735, 50.7333),
                     {"neutral": 11657, "alliance_controlled": 13078, "horde_controlled": 13079}),
    "coldtooth_mine": ((-848.902, -92.931, 68.6325),
                      {"neutral": 11677, "alliance_controlled": 13086, "horde_controlled": 13088}),
}
# Static battleground spawns from BG_AV_StaticCreaturePos.
_COMMANDERS = {
    11949: ("balinda_stonehearth", "alliance", "captain", (-57.7891, -286.597, 15.6479)),
    11947: ("captain_galvangar", "horde", "captain", (-545.23, -165.35, 57.7886)),
    11948: ("vanndar_stormpike", "alliance", "general", (722.43, -10.9982, 50.7046)),
    11946: ("drek_thar", "horde", "general", (-1370.9, -219.793, 98.4258)),
}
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

# Each capture point keeps its position when its banner is replaced.
BANNER_POSITIONS = {
    "stormpike_aid_station": (638.592, -32.422, 46.0608),
    "stormpike_graveyard": (669.007, -294.078, 30.2909),
    "stoneheart_graveyard": (77.8013, -404.7, 46.7549),
    "snowfall_graveyard": (-202.581, -112.73, 78.4876),
    "iceblood_graveyard": (-611.962, -396.17, 60.8351),
    "frostwolf_graveyard": (-1082.45, -346.823, 54.9219),
    "frostwolf_relief_hut": (-1402.21, -307.431, 89.4424),
    "dun_baldar_south_bunker": (553.779, -78.6566, 51.9378),
    "dun_baldar_north_bunker": (674.001, -143.125, 63.6615),
    "icewing_bunker": (203.281, -360.366, 56.3869),
    "stoneheart_bunker": (-152.437, -441.758, 40.3982),
    "iceblood_tower": (-571.88, -262.777, 75.0087),
    "tower_point": (-768.907, -363.71, 90.8949),
    "frostwolf_east_tower": (-1302.9, -316.981, 113.867),
    "frostwolf_west_tower": (-1297.5, -266.767, 114.15),
}
_BANNER_STATES = {
    178364: "horde_controlled", 178365: "alliance_controlled",
    179286: "alliance_contested", 179287: "horde_contested",
    178925: "alliance_controlled", 178943: "horde_controlled",
    178940: "alliance_contested", 179435: "horde_contested",
    180418: "neutral",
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


def visible_banners(world, objectives):
    return pvp_banners.visible_by_position(world, objectives, BANNER_POSITIONS, _BANNER_STATES)


def capture_counter(point):
    return "towers" if point in _TOWERS else "graveyards"


def _chief(world, entry, anchor):
    if entry is None:
        return None
    return min((obj for obj in world.play.objs.values()
                if obj.kind == "unit" and obj.entry == entry and obj.alive() and obj.position() is not None),
               key=lambda obj: math.dist(obj.position(), anchor), default=None)


def mines_snapshot(world, objectives):
    result = []
    for point, (anchor, entries) in MINES.items():
        state = objectives.get(point)
        entry = entries.get(state)
        chief = _chief(world, entry, anchor)
        row = {"point": point, "state": state, "position": anchor,
               "chief_entry": entry, "chief_guid": str(chief.guid) if chief else None}
        if chief:
            row["chief_position"] = chief.position()
            if world.pos is not None:
                row["chief_distance"] = round(math.dist(world.pos, chief.position()), 2)
        result.append(row)
    return result


def commanders_snapshot(world):
    visible = {obj.entry: obj for obj in world.play.objs.values()
               if obj.kind == "unit" and obj.entry in _COMMANDERS and obj.max_health > 0}
    result = []
    for entry, (name, team, role, position) in _COMMANDERS.items():
        row = {"name": name, "entry": entry, "team": team, "role": role,
               "spawn_position": position, "state": "unobserved"}
        obj = visible.get(entry)
        if obj:
            observed_position = obj.position()
            row.update(state="alive" if obj.alive() else "dead", guid=str(obj.guid),
                       position=observed_position, health=obj.health, max_health=obj.max_health)
            if world.pos is not None and observed_position is not None:
                row["distance"] = round(math.dist(world.pos, observed_position), 2)
        result.append(row)
    return result


def capture_mine(world, point, team, remaining, availability_error):
    play = world.play
    match = world.pvp_match
    anchor, entries = MINES[point]
    held = team + "_controlled"

    def owner():
        return match.objective_icons.get(point)

    def blocked():
        if play.is_dead() and world.map_id == MAP_ID:
            return "character_died"
        if error := availability_error():
            return error
        if play.pending_worldport is not None or world.pos is None:
            return "character_unavailable"
        if match.scoreboard and match.scoreboard["finished"]:
            return "match_finished"
        if not remaining():
            return "timed_out"
        return None

    def current_chief():
        return _chief(world, entries.get(owner()), anchor)

    def destination():
        chief = current_chief()
        return chief.position() if chief else anchor

    if error := blocked():
        return {"status": error, "team": team}
    play._wait(lambda: blocked() or owner() in entries, min(3, remaining()))
    result = {"team": team, "previous_state": owner()}
    if error := blocked():
        return dict(result, status=error)
    if owner() not in entries:
        return dict(result, status="mine_state_unconfirmed")

    def stop_approach():
        return blocked() or owner() == held

    walked = play.walk_to(destination, _MINE_ENGAGE_RANGE, "pvp-capture", [point], timeout=remaining(),
                          abort_fn=stop_approach, fail="return", require_path=True)
    if error := blocked():
        return dict(result, status=error, state=owner())
    if owner() == held:
        return dict(result, status="already_held", state=held)
    if walked != "ok":
        return dict(result, status="mine_chief_unreachable", state=owner())

    play._wait(lambda: stop_approach() or current_chief() is not None, min(3, remaining()))
    if error := blocked():
        return dict(result, status=error, state=owner())
    before = owner()
    if before == held:
        return dict(result, status="already_held", state=held)
    chief = current_chief()
    if chief is None or not chief.attackable():
        return dict(result, status="mine_chief_unavailable", state=before)
    if math.dist(world.pos, chief.position()) > _MINE_ENGAGE_RANGE + 1:
        return dict(result, status="mine_chief_unreachable", state=before)

    result.update(previous_state=before, chief_guid=str(chief.guid), chief_entry=chief.entry)
    combat = play.fight("pvp-capture", [point], chief.guid, min(20, remaining()),
                       abort_fn=lambda: blocked() or owner() != before)
    if world.map_id == MAP_ID and not play.is_dead():
        world.attack_stop()
        if chief.guid in play.auto_shot:
            world.cancel_auto_repeat()
            play.auto_shot.discard(chief.guid)
    play._wait(lambda: blocked() or owner() != before, min(_MINE_CONFIRM_WAIT, remaining()))
    state = owner()
    result["state"] = state
    if state == held and world.map_id == MAP_ID:
        # HandleKillUnit changes the team world state. The 18414 core does not update MinesCaptured here.
        return dict(result, status="captured")
    result["combat_result"] = combat
    if error := blocked():
        return dict(result, status=error)
    if state != before:
        return dict(result, status="mine_owner_changed")
    return dict(result, status="objective_unconfirmed")
