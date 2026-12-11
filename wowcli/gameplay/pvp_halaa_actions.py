"""Repair and fly Halaa's wyvern roosts through native player interactions."""

from dataclasses import dataclass
import math
import time

from wowcli.factions import FACTION_BY_RACE
from wowcli.gameplay import pvp_halaa, pvp_objects
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 85
FIRE_BOMB = 24538
_OPENING = 21651
_INTERACT_RANGE = 4.0
_LANDING_RANGE = 8.0
_USAGE = "usage: pvp-halaa status|land | repair|fly|sabotage north|south|east|west [timeout=SECONDS]"


@dataclass(frozen=True)
class RoostObjects:
    destroyed: int
    restored: int
    wagon: int


@dataclass(frozen=True)
class Roost:
    taxi_path: int
    landing: tuple[float, float, float]
    objects: dict[str, RoostObjects]


# TaxiPath/TaxiPathNode endpoints and OutdoorPvPNA.h gameobjects, by attacking faction.
_ROOSTS = {
    "north": Roost(522, (-1376.25, 7771.01, -7.11),
                   {"alliance": RoostObjects(182276, 182281, 182273),
                    "horde": RoostObjects(182299, 182303, 182307)}),
    "south": Roost(520, (-1826.53, 8046.11, -21.83),
                   {"alliance": RoostObjects(182266, 182267, 182222),
                    "horde": RoostObjects(182297, 182301, 182305)}),
    "east": Roost(524, (-1659.28, 7724.22, -11.82),
                  {"alliance": RoostObjects(182277, 182282, 182274),
                   "horde": RoostObjects(182300, 182304, 182308)}),
    "west": Roost(523, (-1511.27, 8149.72, -15.27),
                  {"alliance": RoostObjects(182275, 182280, 182272),
                   "horde": RoostObjects(182298, 182302, 182306)}),
}
_OTHER_FACTION = {"alliance": "horde", "horde": "alliance"}


def _in_nagrand(world):
    return world.map_id == pvp_halaa.MAP_ID and world.pvp_match.outdoor_zone == pvp_halaa.ZONE_ID


def _objectives(world):
    return pvp_halaa.describe(world.pvp_match.world_states) if _in_nagrand(world) else {}


def _flight(world):
    spline = world.play.taxi_spline
    if spline is None or spline[1] != pvp_halaa.MAP_ID or not world.play.on_taxi():
        return None
    ends_at, _, spline_id, destination = spline
    for direction, roost in _ROOSTS.items():
        if math.dist(destination, roost.landing) <= _LANDING_RANGE:
            me = world.play.me()
            return {"direction": direction, "taxi_path": roost.taxi_path, "spline_id": spline_id,
                    "position": me.position() if me is not None else None, "destination": destination,
                    "seconds_remaining": round(max(0.0, ends_at - time.time()), 1)}
    return None


def _land(world, timeout):
    route = _flight(world)
    if route is None:
        return {"status": "halaa_flight_unconfirmed" if world.play.on_taxi() else "grounded"}
    world.play._wait(lambda: not world.play.on_taxi() or world.map_id != pvp_halaa.MAP_ID, timeout)
    landed = (world.map_id == pvp_halaa.MAP_ID and not world.play.on_taxi()
              and world.pos is not None and math.dist(world.pos, route["destination"]) <= _LANDING_RANGE)
    return {"status": "landed" if landed else "landing_unconfirmed",
            "direction": route["direction"], "taxi_path": route["taxi_path"],
            "spline_id": route["spline_id"], "position": world.pos}


def _interact(world, action, direction, team, timeout):
    objectives = _objectives(world)
    if not objectives:
        return {"status": "awaiting_world_states" if _in_nagrand(world) else "outside_halaa"}
    defender = objectives["defending_team"]
    if defender not in _OTHER_FACTION:
        return {"status": "no_defending_team"}
    if team is None:
        return {"status": "faction_unconfirmed"}
    if action == "sabotage" and team != defender:
        return {"status": "not_defending_team"}
    if action != "sabotage" and team == defender:
        return {"status": "not_attacking_team"}

    attacker = _OTHER_FACTION[defender]
    destroyed, ready = f"{attacker}_destroyed", f"{attacker}_ready"
    state_key = f"{direction}_roost"
    before = objectives[state_key]
    if before not in (destroyed, ready):
        return {"status": "roost_state_unconfirmed"}
    if action == "repair" and before == ready:
        return {"status": "already_ready", "roost_state": before}
    if action == "sabotage" and before == destroyed:
        return {"status": "already_destroyed", "roost_state": before}
    if action == "fly" and before == destroyed:
        return {"status": "roost_destroyed", "roost_state": before}

    objects = _ROOSTS[direction].objects[attacker]
    entry = {"repair": objects.destroyed, "fly": objects.restored, "sabotage": objects.wagon}[action]
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    play = world.play

    def approach_block():
        if pvp_objects.unavailable(world, pvp_halaa.MAP_ID) or play.on_taxi():
            return "character_unavailable"
        current = _objectives(world)
        if current.get("defending_team") != defender or current.get(state_key) != before:
            return "roost_changed"
        return None

    if error := approach_block():
        return {"status": error}
    target = next(iter(pvp_objects.visible_objects(world, {entry})), None)
    if target is None:
        return {"status": "roost_object_unavailable", "object_entry": entry}
    guid = target["guid"]

    def visible_target():
        return next((row for row in pvp_objects.visible_objects(world, {entry}) if row["guid"] == guid), None)

    def goal():
        current = visible_target()
        return current["position"] if current else None

    if target["distance"] > _INTERACT_RANGE:
        reached = play.walk_to(goal, _INTERACT_RANGE, "pvp-halaa", [action, direction],
                               timeout=remaining(), abort_fn=approach_block, fail="return", require_path=True)
        if error := approach_block():
            return {"status": error}
        if reached != "ok":
            return {"status": "timed_out" if not remaining() else "roost_unreachable"}

    target = visible_target()
    if target is None or target["distance"] > _INTERACT_RANGE + 0.5:
        return {"status": "roost_unreachable", "object_entry": entry}
    if not remaining():
        return {"status": "timed_out"}

    details = {"object_entry": entry, "object_guid": guid, "previous_state": before}
    if action == "fly":
        starting_bombs = play.item_count(FIRE_BOMB)
        world.gameobject_use(int(guid))
        play._wait(lambda: _flight(world), min(6, remaining()))
        route = _flight(world)
        if route is None or route["direction"] != direction:
            return dict(details, status="takeoff_unconfirmed", flight=route)
        play._wait(lambda: play.item_count(FIRE_BOMB) > starting_bombs, min(1.5, remaining()))
        bombs = play.item_count(FIRE_BOMB)
        return dict(details, status="flying", flight=_flight(world) or route,
                    fire_bombs=bombs, fire_bombs_received=max(0, bombs - starting_bombs))

    expected = ready if action == "repair" else destroyed
    cast = world.casts.run(world, _OPENING, int(guid), min(8, remaining()))
    if cast["status"] == "executed":
        play._wait(lambda: _objectives(world).get(state_key) == expected, min(5, remaining()))
    after = _objectives(world).get(state_key)
    status = "interaction_unconfirmed"
    if cast["status"] == "executed" and after == expected:
        status = "repaired" if action == "repair" else "sabotaged"
    return dict(details, status=status, roost_state=after, opening=cast)


def execute(world, args):
    parts = list(args)
    timeout = DEFAULT_TIMEOUT
    if parts and parts[-1].startswith("timeout="):
        timeout = float(parts.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
    if not parts:
        raise ValueError(_USAGE)
    action, *options = parts
    team = FACTION_BY_RACE.get(world.char_race)

    if action == "status" and not options:
        objectives = _objectives(world)
        status = "inside" if objectives else ("awaiting_world_states" if _in_nagrand(world) else "outside_halaa")
        result = {"status": status, "objectives": objectives, "flight": _flight(world),
                  "fire_bombs": world.play.item_count(FIRE_BOMB)}
    elif action == "land" and not options:
        result = _land(world, timeout)
    elif action in ("repair", "sabotage", "fly") and len(options) == 1 and options[0] in _ROOSTS:
        direction = options[0]
        result = dict(_interact(world, action, direction, team, timeout), direction=direction)
    else:
        raise ValueError(_USAGE)

    emit_data(world, "pvp_halaa_result", dict(result, action=action, faction=team, map_id=world.map_id))
