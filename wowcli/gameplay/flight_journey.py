"""Join mounted flight to game-native portal and scheduled transport routes."""

import math

from wowcli.gameplay import acherus_roof, flight_launch, flight_route, mounts, travel


APPROACH_MIN_DISTANCE = 100.0
APPROACH_DISTANCE = 15.0


def arguments(verb, args):
    usage = f"usage: {verb} [MAP_ID] X,Y"
    if verb == "fly-travel":
        usage += " [mount=SPELL_ID] [timeout=SECONDS]"
    positional, options = [], {}
    for arg in args:
        key, separator, value = arg.partition("=")
        if not separator:
            if options:
                raise ValueError(usage)
            positional.append(arg)
        elif verb != "fly-travel" or key not in ("mount", "timeout") or key in options:
            raise ValueError(usage)
        else:
            options[key] = value
    if len(positional) not in (1, 2) or (len(positional) == 2 and not positional[0].isdecimal()):
        raise ValueError(usage)
    target_map = int(positional[0]) if len(positional) == 2 else None
    if target_map is not None and target_map > 0xFFFFFFFF:
        raise ValueError("map ID is out of range")
    destination = tuple(map(float, positional[-1].split(",")))
    if len(destination) != 2 or not all(math.isfinite(point) for point in destination):
        raise ValueError("destination must contain finite X,Y coordinates")
    if any(abs(point) > flight_route.MAP_COORD_LIMIT for point in destination):
        raise ValueError("destination is outside the map bounds")
    timeout = float(options["timeout"]) if "timeout" in options else None
    if timeout is not None and (not math.isfinite(timeout) or timeout <= 0):
        raise ValueError("timeout must be positive")
    mount = options.get("mount")
    if mount is not None:
        if not mount.isdecimal() or not 1 <= int(mount) <= 0xFFFFFFFF:
            raise ValueError("mount spell ID is out of range")
        mount = int(mount)
    return target_map, destination, mount, timeout


def plan_local(terrain, map_id, start, destination, collision, *, airborne=False):
    if terrain is None:
        return {"status": "terrain_unavailable"}
    try:
        return flight_route.plan_flight(terrain, map_id, start, destination, collision, airborne=airborne)
    except (OSError, RuntimeError, ValueError):
        return {"status": "terrain_unavailable"}


def preview(world, target_map, destination, terrain, collision):
    report = {"from_map_id": world.map_id, "target_map_id": target_map, "destination": destination}
    if world.map_id is None or world.pos is None or world.play.pending_worldport is not None:
        return dict(report, status="position_unavailable")
    edges = travel.available_edges(world.client_catalog, world.char_race)
    if not edges:
        return dict(report, status="portal_data_unavailable")
    route = travel.plan_ground_route(world, edges, target_map, destination)
    if not route:
        return dict(report, status="route_unavailable")
    report["legs"] = [travel.describe_leg(edge) for edge in route]
    if failure := travel._route_failure(world, route, target_map, destination):
        return dict(report, **failure)
    return dict(report, status="planned",
                arrival_preview=plan_local(terrain, target_map, route[-1].destination, destination, collision))


def _approach_plan(world, edge, terrain, collision, *, airborne):
    x, y, _ = world.pos
    ex, ey, ez = edge.entrance
    distance = math.hypot(x - ex, y - ey)
    if distance < APPROACH_MIN_DISTANCE:
        return None
    trigger = getattr(edge, "trigger", None)
    offset = APPROACH_DISTANCE
    if trigger is not None:
        radius = math.hypot(*trigger.box[:2]) / 2 if trigger.shape == 1 else trigger.radius
        offset = max(offset, radius + 8)
    for extra in (0, 15, 35, 55):
        radius = offset + extra
        if distance - radius < 45:
            break
        dx, dy = (x - ex) * radius / distance, (y - ey) * radius / distance
        staging = ex + dx, ey + dy
        plan = plan_local(terrain, world.map_id, world.pos, staging, collision, airborne=airborne)
        if plan["status"] != "planned":
            continue
        landing = plan["waypoints"][-1]
        if trigger is not None:
            usable = travel.reachable_trigger(world, trigger, landing) is not None
        else:
            path, _ = world.play.nav_path(landing, (ex, ey, ez), allow_partial=False)
            usable = bool(path and math.dist(path[-1], edge.entrance) <= 5.0)
        if usable:
            return plan
    return None


def departure(world, airborne, destination, terrain, collision, remaining=None):
    """Preview both the approach and flight before summoning a mount or walking."""
    if world.map_id is None or world.pos is None or world.play.pending_worldport is not None:
        return {"status": "position_unavailable"}
    if acherus_roof.applies(world, destination, airborne):
        return acherus_roof.preview(world, destination, terrain, collision)
    direct = plan_local(terrain, world.map_id, world.pos, destination, collision, airborne=airborne)
    if airborne:
        return direct
    return flight_launch.nearby(
        world, direct, lambda p: plan_local(terrain, world.map_id, p, destination, collision), remaining)


def _readiness(world, flight, observe_mount, remaining):
    if flight._readiness(world, observe_mount) == "flight_unavailable" and remaining():
        world.play._wait(lambda: flight._readiness(world, observe_mount) != "flight_unavailable",
                         min(2.0, remaining()))
    return flight._readiness(world, observe_mount)


def follow(world, flight, target_map, destination, spell, budget, observe_mount, terrain, collision):
    report = {"from_map_id": world.map_id, "target_map_id": target_map, "destination": destination, "legs": []}
    if not flight.available(world):
        return dict(report, status="character_unavailable")
    if terrain is None:
        return dict(report, status="terrain_unavailable")

    remaining = budget.remaining

    def approach(edge, budget):
        if not flight.available(world):
            return {"status": "character_unavailable"}
        plan = None
        if flight._readiness(world, observe_mount) is None:
            plan = _approach_plan(world, edge, terrain, collision, airborne=flight.airborne)
        if plan is not None and budget():
            status = flight._follow_plan(world, plan, budget())
            if status != "insufficient_time":
                return {"status": "ready" if status == "landed" else status,
                        "mode": "flight", "landing": world.pos}
        if flight.airborne:
            status = flight._flight(world, "fly-land", None, budget(), terrain, collision)
            if status != "landed":
                return {"status": status}
        return {"status": "ready", "mode": "ground"}

    if world.map_id != target_map:
        edges = travel.available_edges(world.client_catalog, world.char_race)
        if not edges:
            return dict(report, status="portal_data_unavailable")
        if spell is None and observe_mount()["mounted"]:
            spell = mounts.active_spell(world)
        crossing = travel.follow_route(world, edges, target_map, None, budget,
                                       routing_destination=destination, approach=approach)
        report.update(crossing)
        if crossing["status"] != "arrived":
            return dict(report, stage="crossing")

    report["stage"] = "destination_flight"
    report["flight_start"] = world.pos
    if not remaining():
        return dict(report, status="timed_out")
    if observe_mount()["mounted"] is None:
        world.play._wait(lambda: observe_mount()["mounted"] is not None, min(2.0, remaining()))
    if world.map_id != target_map or not flight.available(world):
        return dict(report, status="character_unavailable")
    current = observe_mount()
    mounted = current["mounted"]
    if mounted is None:
        return dict(report, status="character_unavailable")
    if mounted:
        if reason := _readiness(world, flight, observe_mount, remaining):
            return dict(report, status=reason)
    elif spell is None:
        return dict(report, status="not_mounted")
    elif world.play.spellbook_seen and spell not in world.play.known_spells:
        return dict(report, status="not_mounted", mount_result=dict(current, spell_id=spell, status="not_known"))

    plan = departure(world, flight.airborne, destination, terrain, collision, remaining)
    if plan["status"] != "planned":
        return dict(report, status=plan["status"], flight_plan=plan)
    if "ground_takeoff" in plan:
        if not mounted:
            if not world.play.spellbook_seen:
                return dict(report, status="spellbook_unavailable")
            catalog = mounts.collection(world)
            if not catalog["catalog_error"] and not any(row["spell_id"] == spell for row in catalog["mounts"]):
                return dict(report, status="not_mounted", mount_result=dict(current, spell_id=spell, status="not_mount"))
        if reason := flight_launch.approach(world, flight, plan, remaining):
            return dict(report, status=reason, stage="ground_takeoff")
        report.update(ground_start=plan["ground_start"], ground_takeoff=world.pos,
                      ground_distance=plan["ground_distance"], flight_start=world.pos)

    if not remaining():
        return dict(report, status="timed_out")
    if observe_mount()["mounted"] is False and spell is not None:
        # A transport arrival can delay the first mount spell confirmation after disembarking.
        boarded = any(leg["kind"] == "transport" for leg in report["legs"])
        mount_timeout = min(30.0 if boarded else 10.0, remaining())
        report["mount_result"] = mounts.summon(world, spell, observe_mount, mount_timeout)
    readiness = _readiness(world, flight, observe_mount, remaining)
    if world.map_id != target_map or world.play.pending_worldport is not None:
        return dict(report, status="unexpected_arrival")
    if readiness is not None:
        return dict(report, status=readiness)
    if "ground_takeoff" in report or world.pos != report["flight_start"]:
        plan = plan_local(terrain, target_map, world.pos, destination, collision, airborne=flight.airborne)
    report["flight_plan"] = plan
    if plan["status"] != "planned":
        return dict(report, status=plan["status"])
    if not remaining():
        return dict(report, status="timed_out")
    return dict(report, status=flight._follow_plan(world, plan, remaining()))
