"""Join mounted flight to game-native portal and scheduled transport routes."""

import math

from wowcli.gameplay import acherus_roof, flight_route, mounts, travel


APPROACH_MIN_DISTANCE = 100.0
APPROACH_DISTANCE = 15.0
LAUNCH_RADII = (12.0, 24.0, 48.0, 72.0)
LAUNCH_TURNS = (0, math.pi / 4, -math.pi / 4, math.pi / 2, -math.pi / 2, math.pi)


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


def _walk_to_launch(world, flight, target_map, destination, terrain, collision, remaining, direct):
    """Leave a roofed or obstructed arrival using only a complete ground path."""
    if flight.airborne or direct["status"] not in {"takeoff_surface_unavailable", "model_clearance"}:
        return None, direct
    start = world.pos
    heading = math.atan2(destination[1] - start[1], destination[0] - start[0])
    for radius in LAUNCH_RADII:
        for turn in LAUNCH_TURNS:
            if not remaining():
                return None, {"status": "timed_out"}
            angle = heading + turn
            x, y = start[0] + radius * math.cos(angle), start[1] + radius * math.sin(angle)
            if max(abs(x), abs(y)) > flight_route.MAP_COORD_LIMIT:
                continue
            path, _ = world.play.nav_path(start, (x, y, start[2]), allow_partial=False)
            if not path or math.hypot(x - path[-1][0], y - path[-1][1]) > 2.0:
                continue
            goal = path[-1]
            candidate = plan_local(terrain, target_map, goal, destination, collision)
            if candidate["status"] != "planned":
                continue
            if not remaining():
                return None, {"status": "timed_out"}
            outcome = world.play.walk_to(lambda: goal, 0.3, "fly-travel", [], timeout=remaining(),
                                         abort_fn=lambda: not remaining() or not flight.available(world),
                                         fail="return", require_path=True)
            if world.map_id != target_map or world.play.pending_worldport is not None:
                return None, {"status": "unexpected_arrival"}
            if outcome != "ok":
                return None, {"status": "launch_unreachable" if remaining() else "timed_out"}
            return world.pos, plan_local(terrain, target_map, world.pos, destination, collision)
    return None, direct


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
    # In the Heart of Acherus, leave the covered wing before summoning.
    if acherus_roof.applies(world, destination, flight.airborne):
        current = observe_mount()
        mounted = current["mounted"]
        if mounted is None:
            return dict(report, status="character_unavailable")
        if not mounted and spell is None:
            return dict(report, status="not_mounted")
        if not mounted and not world.play.spellbook_seen:
            return dict(report, status="spellbook_unavailable")
        if not mounted and spell not in world.play.known_spells:
            return dict(report, status="not_mounted", mount_result=dict(current, spell_id=spell, status="not_known"))
        if mounted and (reason := flight._readiness(world, observe_mount)):
            return dict(report, status=reason)
        plan = acherus_roof.preview(world, destination, terrain, collision)
        if plan["status"] != "planned":
            return dict(report, status=plan["status"], flight_plan=plan)
        if reason := acherus_roof.approach(world, flight, plan["ground_takeoff"], remaining):
            return dict(report, status=reason, stage="ground_takeoff")
        report.update(ground_start=plan["ground_start"], ground_takeoff=world.pos,
                      ground_distance=plan["ground_distance"], flight_start=world.pos)
    if observe_mount()["mounted"] is False and spell is not None:
        # A transport arrival can delay the first mount spell confirmation after disembarking.
        boarded = any(leg["kind"] == "transport" for leg in report["legs"])
        mount_timeout = min(30.0 if boarded else 10.0, remaining())
        report["mount_result"] = mounts.summon(world, spell, observe_mount, mount_timeout)
    if flight._readiness(world, observe_mount) == "flight_unavailable" and remaining():
        world.play._wait(lambda: flight._readiness(world, observe_mount) != "flight_unavailable",
                         min(2.0, remaining()))
    if world.map_id != target_map:
        return dict(report, status="unexpected_arrival")
    readiness = flight._readiness(world, observe_mount)
    if readiness is not None:
        return dict(report, status=readiness)
    plan = plan_local(terrain, target_map, world.pos, destination, collision, airborne=flight.airborne)
    if plan["status"] != "planned" and "ground_takeoff" not in report:
        moved, plan = _walk_to_launch(world, flight, target_map, destination, terrain, collision, remaining, plan)
        if moved is not None:
            report["ground_takeoff"] = moved
    report["flight_plan"] = plan
    if plan["status"] != "planned":
        return dict(report, status=plan["status"])
    if not remaining():
        return dict(report, status="timed_out")
    readiness = flight._readiness(world, observe_mount)
    if readiness is not None:
        return dict(report, status=readiness)
    return dict(report, status=flight._follow_plan(world, plan, remaining()))
