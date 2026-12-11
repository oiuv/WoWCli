"""Board an Isle of Conquest gunship through a controlled hangar."""

import time

from wowcli.gameplay import pvp_conquest, pvp_objects, pvp_scoreboard, transport_ride, transports
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 60
_INTERACT_RANGE = 3.0
_CONFIRM_WAIT = 10.0


def _matches_ship(world, guid, entry):
    if not guid or not transports.is_world_transport(guid):
        return False
    obj = world.play.objs.get(guid)
    return obj is not None and obj.kind == "go" and obj.entry == entry


def _board(world, timeout):
    if world.map_id != pvp_conquest.MAP_ID:
        return {"status": "outside_isle_of_conquest"}
    play = world.play
    match = world.pvp_match
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def match_error():
        if world.map_id != pvp_conquest.MAP_ID:
            return "character_unavailable"
        if match.scoreboard and match.scoreboard["finished"]:
            return "match_finished"
        return None

    if error := match_error():
        return {"status": error}
    player = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if error := match_error():
        return {"status": error}
    if player is None:
        return {"status": "scoreboard_unconfirmed"}
    team = player["team"]
    entry, boarding_offset = pvp_conquest.GUNSHIPS[team]
    details = {"team": team, "gunship_entry": entry}
    if world.on_transport and _matches_ship(world, world.transport_guid, entry):
        return dict(details, status="already_aboard", gunship_guid=str(world.transport_guid))

    def blocked():
        if error := match_error() or pvp_objects.unavailable(world, pvp_conquest.MAP_ID):
            return error
        if match.objective_icons.get("hangar") != team + "_controlled":
            return "hangar_not_controlled"
        return None

    def portal():
        return next((row for row in pvp_conquest.visible_portals(world) if row["team"] == team), None)

    if error := blocked():
        return dict(details, status=error)
    play._wait(lambda: blocked() or portal() is not None, min(4, remaining()))
    if error := blocked():
        return dict(details, status=error)
    target = portal()
    if target is None:
        return dict(details, status="portal_unavailable")

    if target["distance"] > _INTERACT_RANGE:
        reached = play.walk_to(lambda: target["position"], _INTERACT_RANGE, "pvp-gunship", ["board"],
                               timeout=remaining(), abort_fn=blocked, fail="return", require_path=True)
        if error := blocked():
            return dict(details, status=error)
        if reached != "ok":
            return dict(details, status="timed_out" if not remaining() else "portal_unreachable")

    target = portal()
    if target is None or target["distance"] > _INTERACT_RANGE + 1:
        return dict(details, status="portal_unreachable")
    if not remaining():
        return dict(details, status="timed_out")

    previous = play.teleport_arrival
    details["portal_guid"] = target["guid"]
    world.gameobject_use(int(target["guid"]))

    def attached_guid():
        if world.on_transport and _matches_ship(world, world.transport_guid, entry):
            return world.transport_guid
        arrival = play.teleport_arrival
        if arrival is None or arrival is previous or arrival["map_id"] != pvp_conquest.MAP_ID:
            return None
        guid = arrival.get("transport_guid")
        return guid if _matches_ship(world, guid, entry) else None

    play._wait(lambda: match_error() or attached_guid() is not None, min(_CONFIRM_WAIT, remaining()))
    if error := match_error():
        return dict(details, status=error)
    guid = attached_guid()
    if guid is None:
        return dict(details, status=blocked() or "boarding_unconfirmed")
    if world.transport_guid != guid or world.transport_local is None:
        # The near-teleport names the transport. The portal supplies the fixed deck offset.
        transport_ride.observe_self(world, {"transport": guid, "transport_local": boarding_offset,
                                            "transport_seat": -1})
    return dict(details, status="boarded", gunship_guid=str(guid), deck_position=list(world.transport_local))


def execute(world, args):
    if (not args or args[0] != "board" or len(args) > 2 or
            (len(args) == 2 and not args[1].startswith("timeout="))):
        raise ValueError("usage: pvp-gunship board [timeout=SECONDS]")
    timeout = int(args[1].partition("=")[2]) if len(args) == 2 else DEFAULT_TIMEOUT
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    map_id = world.map_id
    emit_data(world, "pvp_gunship_result", dict(_board(world, timeout), map_id=map_id, action="board"))
