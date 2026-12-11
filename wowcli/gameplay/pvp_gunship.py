"""Board Isle of Conquest gunships and operate their cannons."""

import math
import struct
import time

from wowcli.gameplay import flight_route, pvp_conquest, pvp_objects, pvp_scoreboard, vehicles
from wowcli.gameplay import pvp_gunship_exit, transport_deck, transport_ride, transports
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 60
_INTERACT_RANGE = 3.0
_CONFIRM_WAIT = 10.0
_CANNONS = {"alliance": 34929, "horde": 34935}
_OBJECT_SCALE = 0x007
_GAMEOBJECT_DISPLAY_ID = 0x00A
_SPELLCLICK = 0x01000000
_NOT_SELECTABLE = 0x02000000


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



def _cannon(world, timeout, terrain, npc_flags_field):
    if world.map_id != pvp_conquest.MAP_ID:
        return {"status": "outside_isle_of_conquest"}
    play = world.play
    if play.vehicle:
        vehicle = vehicles.snapshot(world)
        if (vehicle["entry"] in _CANNONS.values() and vehicle["seat"] is not None
                and vehicle["action_bar_received"]):
            return {"status": "already_seated", "cannon_guid": vehicle["vehicle_guid"],
                    "cannon_entry": vehicle["entry"], "vehicle": vehicle}
        return {"status": "character_unavailable"}
    guid = world.transport_guid
    team = next((team for team, (entry, _) in pvp_conquest.GUNSHIPS.items()
                 if _matches_ship(world, guid, entry)), None)
    if not world.on_transport or world.transport_local is None or team is None:
        return {"status": "not_aboard_gunship"}

    deadline = time.monotonic() + timeout
    start = world.transport_local[:3]
    details = {"team": team, "gunship_guid": str(guid), "cannon_entry": _CANNONS[team]}

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def blocked():
        if world.map_id != pvp_conquest.MAP_ID or play.pending_worldport is not None or play.is_dead():
            return "character_unavailable"
        if world.pvp_match.scoreboard and world.pvp_match.scoreboard["finished"]:
            return "match_finished"
        if not world.on_transport or world.transport_guid != guid:
            return "left_gunship"
        if play.vehicle:
            return "character_unavailable"
        if play.rooted:
            return "movement_locked"
        if not remaining():
            return "timed_out"
        return None

    def available(obj):
        return (obj.kind == "unit" and obj.entry == _CANNONS[team] and obj.alive()
                and obj.pos is not None and obj.deck_attachment is not None
                and obj.deck_attachment[0] == guid and not (obj.unit_flags & _NOT_SELECTABLE)
                and bool(obj.u32(npc_flags_field) & _SPELLCLICK))

    def candidates():
        return sorted((o for o in play.objs.values() if available(o)),
                      key=lambda o: (math.dist(start, o.deck_attachment[1][:3]), o.guid))

    if error := blocked():
        return dict(details, status=error)
    play._wait(lambda: blocked() or candidates(), min(3, remaining()))
    if error := blocked():
        return dict(details, status=error)
    options = candidates()
    if not options:
        return dict(details, status="cannon_unavailable")

    ship = play.objs[guid]
    collision = flight_route.model_data(terrain) if terrain is not None else None
    scale = struct.unpack("<f", struct.pack("<I", ship.u32(_OBJECT_SCALE)))[0]
    display = ship.u32(_GAMEOBJECT_DISPLAY_ID)
    for target in options:
        _, offset = target.deck_attachment
        if math.dist(start, offset[:3]) <= _INTERACT_RANGE:
            points = ()
            break
        if collision is None:
            return dict(details, status="deck_data_unavailable")
        try:
            points = transport_deck.approach_path(collision, display, scale, start, offset[:3])
        except flight_route.COLLISION_ERRORS:
            return dict(details, status="deck_data_unavailable")
        if points is not None and math.dist(points[-1], offset[:3]) <= _INTERACT_RANGE:
            break
    else:
        return dict(details, status="cannon_unreachable")

    details.update(cannon_guid=str(target.guid), starting_deck_position=list(start))

    def approach_blocked():
        error = blocked()
        if error:
            return error
        current = play.objs.get(target.guid)
        return "cannon_unavailable" if current is None or not available(current) else None

    frame = transport_deck.world_frame(target.pos, target.o, offset)
    if error := transport_deck.walk(world, points, lambda: frame, approach_blocked):
        return dict(details, status=error)
    details["deck_position"] = list(world.transport_local[:3])
    world.spellclick(target.guid)

    def seated():
        return (play.vehicle and play.vehicle_guid == target.guid and play.vehicle_seat is not None
                and play.control_bar is not None and play.control_bar.owner == target.guid)

    play._wait(lambda: seated() or world.map_id != pvp_conquest.MAP_ID, min(_CONFIRM_WAIT, remaining()))
    if not seated():
        return dict(details, status="cannon_boarding_unconfirmed")
    return dict(details, status="seated", vehicle=vehicles.snapshot(world))


def execute(world, args, terrain=None, npc_flags_field=None):
    if (not args or args[0] not in ("board", "cannon", "jump") or len(args) > 2 or
            (len(args) == 2 and not args[1].startswith("timeout="))):
        raise ValueError("usage: pvp-gunship board|cannon|jump [timeout=SECONDS]")
    timeout = int(args[1].partition("=")[2]) if len(args) == 2 else DEFAULT_TIMEOUT
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    map_id = world.map_id
    action = args[0]
    if action == "board":
        result = _board(world, timeout)
    elif action == "cannon":
        result = _cannon(world, timeout, terrain, npc_flags_field)
    else:
        result = pvp_gunship_exit.jump(world, terrain, timeout, _GAMEOBJECT_DISPLAY_ID, _OBJECT_SCALE)
    emit_data(world, "pvp_gunship_result", dict(result, map_id=map_id, action=action))
