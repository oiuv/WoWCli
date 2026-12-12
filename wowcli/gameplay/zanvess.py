"""Board a scenario aircraft and follow its server-driven flight over Zan'vess."""

import math
import time

from wowcli.gameplay import vehicle_ride, vehicles
from wowcli.session import emit_data


MAP = 1050
AIRCRAFT = (67275, 68849)
BOARD_TIMEOUT = 75.
SPELLCLICK = 0x01000000
NOT_SELECTABLE = 0x02000000
# Server flight paths in assault_on_zanvess.h. Each patrol wanders up to
# 80 yards along either axis around the end of its approach.
PATROLS = {
    "quarry": (-1784.78, 4540.19, 118.87),
    "stones": (-1637.30, 4875.82, 142.73),
    "pits": (-1249.85, 4863.99, 127.20),
}
WAIT_TIMEOUT = 60.


def _unavailable(world):
    return vehicle_ride.scenario_unavailable(world, MAP)


def _pilot(world):
    play = world.play
    unit = play.objs.get(play.vehicle_guid)
    if (play.vehicle and unit and unit.entry in AIRCRAFT and play.vehicle_seat == 0
            and play.vehicle_control_guid == unit.guid):
        return unit
    return None


def _patrol(point):
    for name, center in PATROLS.items():
        if all(abs(a - b) <= margin for a, b, margin in zip(point, center, (85., 85., 3.))):
            return name
    return None


def _stationary(unit):
    return (unit.alive() and unit.spline is None and unit.npc_flags & SPELLCLICK
            and not unit.unit_flags & NOT_SELECTABLE)


def _reachable(world, point):
    if math.dist(world.pos, point) <= vehicles.BOARDING_RANGE:
        return True
    path, status = world.play.nav_path(world.pos, point, allow_partial=False)
    return bool(path and status == "ok" and math.dist(path[0], world.pos) <= 2.
                and math.dist(path[-1], point) <= vehicles.BOARDING_RANGE)


def _launches(world):
    play = world.play
    occupied = {obj.seated_transport[0] for obj in play.objs.values() if obj.seated_transport}
    rows = []
    for entry in AIRCRAFT:
        for unit in play.objects_of(entry, ("unit",)):
            if unit.guid in occupied or unit.guid == play.vehicle_guid or not _stationary(unit):
                continue
            point = unit.position()
            rows.append({"guid": str(unit.guid), "entry": entry, "position": point,
                         "distance_yards": round(math.dist(world.pos, point), 2),
                         "reachable": not vehicle_ride.movement_busy(world) and _reachable(world, point)})
    return sorted(rows, key=lambda row: row["distance_yards"])


def _board(world, guid, deadline, result):
    play = world.play
    if vehicle_ride.movement_busy(world):
        return "movement_unavailable"
    rows = _launches(world)
    if guid is not None:
        rows = [row for row in rows if int(row["guid"]) == guid]
    if not rows:
        return "aircraft_unavailable"
    target = next((row for row in rows if row["reachable"]), None)
    if not target:
        return "deck_unreachable"
    result["target"] = target
    guid = int(target["guid"])

    def remaining():
        return max(0., deadline - time.monotonic())

    def destination():
        obj = play.objs.get(guid)
        if obj and obj.entry == target["entry"] and _stationary(obj):
            return obj.position()
        return None

    if math.dist(world.pos, target["position"]) > vehicles.BOARDING_RANGE:
        outcome = play.walk_to(destination, vehicles.BOARDING_RANGE, "zanvess", ["board"],
                               timeout=remaining(), fail="return", require_path=True, allow_ground_links=False,
                               abort_fn=lambda: _unavailable(world) or vehicle_ride.movement_busy(world))
        if error := _unavailable(world):
            return error
        if vehicle_ride.movement_busy(world):
            return "movement_unavailable"
        if outcome != "ok":
            return "approach_failed" if remaining() else "timed_out"
    point = destination()
    if not point:
        return "aircraft_unavailable"
    if math.dist(world.pos, point) > vehicles.BOARDING_RANGE + .5:
        return "out_of_range"
    if not remaining():
        return "timed_out"

    # OnSpellClick creates a separate vehicle at the chosen aircraft.
    play.face(point)
    world.spellclick(guid)
    play._wait(lambda: _unavailable(world) or _pilot(world),
               min(vehicle_ride.BOARDING_WINDOW, remaining()), step=.1)
    if error := _unavailable(world):
        return error
    pilot = _pilot(world)
    if not pilot or pilot.guid == guid or pilot.entry != target["entry"]:
        return "boarding_unconfirmed"
    emit_data(world, "zanvess_progress", {
        "status": "boarded", "guid": str(guid), "vehicle_guid": str(pilot.guid),
        "vehicle_entry": pilot.entry, "seat": play.vehicle_seat,
    })

    return _wait_patrol(world, "quarry", remaining())


def _wait_patrol(world, destination, timeout):
    pilot = _pilot(world)
    if not pilot:
        return "not_piloting"

    def same_flight():
        current = _pilot(world)
        return current and current.guid == pilot.guid

    def reached():
        return _patrol(world.pos) == destination

    world.play._wait(lambda: _unavailable(world) or not same_flight() or reached(), timeout, step=.2)
    if error := _unavailable(world):
        return error
    if not same_flight():
        return "flight_interrupted"
    return "arrived" if reached() else "flight_pending"


def _parse(args):
    if args == ["status"]:
        return "status", None, 0.
    parts = list(args)
    timeout = WAIT_TIMEOUT if parts[:1] == ["wait"] else BOARD_TIMEOUT
    if parts and parts[-1].startswith("timeout="):
        timeout = float(parts.pop().partition("=")[2])
        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("timeout must be finite and positive")
    if len(parts) == 2 and parts[0] == "wait" and parts[1] in PATROLS:
        return "wait", parts[1], timeout
    if not (1 <= len(parts) <= 2 and parts[0] == "board"):
        raise ValueError("usage: zanvess status | board [GUID] [timeout=SECONDS] | wait quarry|stones|pits [timeout=SECONDS]")
    guid = None
    if len(parts) == 2:
        guid = int(parts[1], 0)
        if not 0 < guid < 1 << 64:
            raise ValueError("aircraft GUID is out of range")
    return "board", guid, timeout


def execute(world, args):
    action, target, timeout = _parse(args)
    result = {"action": action}
    status = _unavailable(world)
    if not status:
        if action == "status":
            result["aircraft"] = _launches(world)
            status = "observed"
        elif action == "wait":
            result["destination"] = target
            status = _wait_patrol(world, target, timeout)
        else:
            status = _board(world, target, time.monotonic() + timeout, result)
        if not _unavailable(world):
            result["vehicle"] = vehicles.snapshot(world)
            result["patrol"] = _patrol(world.pos) if _pilot(world) else None
    emit_data(world, "zanvess_result", dict(result, status=status, map_id=world.map_id, position=world.pos))
