"""Check where a party stands after a failed dungeon pull."""

import math
import time

from wowcli.gameplay import location, playerbots
from wowcli.session import emit_data


COMMAND = "instance-regroup"
USAGE = "usage: instance-regroup [MAP_ID] [range=YARDS]"
REMOTE_BUDGET = 8.0


def _arguments(world, args):
    map_id = radius = None
    for arg in args:
        if arg.isdecimal() and map_id is None and 0 < int(arg) <= 0xFFFFFFFF:
            map_id = int(arg)
        elif arg.startswith("range=") and radius is None:
            radius = float(arg[6:])
            if not math.isfinite(radius) or not 1 <= radius <= 100:
                raise ValueError(USAGE)
        else:
            raise ValueError(USAGE)
    map_id = world.map_id if map_id is None else map_id
    try:
        info = world.client_catalog.lookup("map", map_id) if map_id is not None else None
    except location.DATA_ERRORS as exc:
        raise ValueError("instance-regroup requires the build 18414 map data") from exc
    if not info or info["instance_type"] not in {1, 2}:
        raise ValueError("choose a dungeon or raid map ID")
    return map_id, 30.0 if radius is None else radius


def _remote(world, row, member, target_map, deadline):
    timeout = min(3.0, deadline - time.monotonic())
    if timeout <= 0:
        return row
    stats = world.party.stats.query(world, world.party, member["guid"], timeout=timeout)
    if stats["status"] == "offline":
        return dict(row, life="offline", source="party_stats")
    if stats["status"] != "online":
        return row
    area_id = stats.get("area_id")
    try:
        area = world.client_catalog.lookup("area", area_id) if area_id else None
    except location.DATA_ERRORS:
        area = None
    member_map = area["map"] if area else None
    presence = ("outside_map" if member_map != target_map else "same_map_unverified") if area else "unconfirmed"
    return dict(row, life="ghost" if stats["ghost"] else "dead" if stats["dead"] else "alive",
                presence=presence, area_id=area_id, reported_area_map_id=member_map, source="party_stats")


def _member(world, member, map_id, radius, combat_flag, deadline):
    guid = int(member["guid"])
    row = {"guid": member["guid"], "name": member["name"], "roles": member["role_names"],
           "life": "unknown", "presence": "unconfirmed", "distance": None, "in_combat": None, "source": "roster"}
    if not member["online"]:
        return dict(row, life="offline")
    if guid == world.char_guid:
        unit = world.play.me()
        return dict(row, life=world.play.death.state(world), source="self", distance=0.0,
                    in_combat=bool(unit.unit_flags & combat_flag),
                    presence="nearby" if world.map_id == map_id else "outside_map")
    unit = world.play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return _remote(world, row, member, map_id, deadline)
    pos = unit.position()
    distance = math.dist(world.pos, pos) if pos is not None and world.pos is not None else None
    if world.map_id != map_id:
        presence = "outside_map"
    elif distance is None:
        presence = "visible_distance_unknown"
    else:
        presence = "nearby" if distance <= radius else "visible_far"
    life = "ghost" if unit.is_ghost() else ("alive" if unit.alive() else "dead") if unit.max_health else "unknown"
    return dict(row, life=life, presence=presence, distance=round(distance, 2) if distance is not None else None,
                in_combat=bool(unit.unit_flags & combat_flag), source="visible_unit")


def report(world, combat_flag, args):
    if world.play.me() is None or world.play.pending_worldport is not None:
        raise ValueError("wait for the character and current map")
    map_id, radius = _arguments(world, args)
    start_map = world.map_id
    group = world.party.group
    group_guid = group["guid"] if group else None
    bot_report = playerbots.roster_report(world) if group else {"status": "not_grouped", "bots": []}
    bot_guids = {row["guid"] for row in bot_report["bots"] if row["in_group"]}

    def unchanged():
        current = world.party.group
        return (current["guid"] if current else None) == group_guid and current == group and (
            world.map_id == start_map and world.play.pending_worldport is None)

    own = {"guid": str(world.char_guid), "name": world.char_name, "role_names": [], "online": True}
    members = []
    deadline = time.monotonic() + REMOTE_BUDGET
    for member in group["members"] if group else [own]:
        if not unchanged():
            break
        row = _member(world, member, map_id, radius, combat_flag, deadline)
        if row["guid"] in bot_guids:
            row["playerbot"] = True
        elif row["guid"] == own["guid"] or row["life"] != "offline" and bot_report["status"] == "ok":
            row["playerbot"] = False
        else:
            row["playerbot"] = None
        members.append(row)
    if not unchanged():
        return {"status": "context_changed", "map_id": map_id, "group_guid": group_guid, "members": []}

    activity = world.instance_encounters
    active = list(activity.active.values()) if start_map == map_id else []
    attempt = next((row for row in reversed(activity.attempts.closed) if row.map_id == map_id), None)
    names = world.quest_discovery.creatures
    last = attempt.describe(names, time.monotonic()) if attempt is not None else None
    life = world.play.death.state(world)
    commands = []
    if life == "dead":
        commands.append("release-spirit")
    elif life == "ghost":
        corpse_route = "corpse-return" if start_map == map_id else "corpse-return via=entrance preview=1"
        commands.extend(("corpse-location", corpse_route))
    elif start_map != map_id:
        commands.append(f"travel-route {map_id}")
    if life == "alive" and bot_guids:
        commands.append("bot-order follow")
    if group:
        commands.append("ready-check status")
    status = "not_grouped" if group is None else "regrouped" if (
        len(members) > 1 and all(row["life"] == "alive" and row["presence"] == "nearby"
                                and row["in_combat"] is False for row in members) and not active) else "recovering"
    return {"status": status, "map_id": map_id, "current_map_id": start_map, "range_yards": radius,
            "group_guid": group_guid, "members": members, "bot_roster_status": bot_report["status"],
            "boss": {"state": "engaged" if active else "no_active_frame" if start_map == map_id and
                     activity.last_update is not None else "unobserved", "active": active,
                     "last_attempt_this_session": last}, "suggested_commands": commands}


def execute(world, combat_flag, args):
    emit_data(world, "instance_regroup", report(world, combat_flag, args))
