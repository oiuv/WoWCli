"""Plan and walk cross-map routes through area triggers and fixed portal objects."""

from collections import defaultdict
from heapq import heappop, heappush
import math
import struct
import time

from wowcli.portal_data import GameObjectPortal
from wowcli.session import emit_data


COMMANDS = {"travel-route", "travel-to"}


def plan_route(portals, source_map, source, target_map, destination=None, excluded=()):
    if source_map == target_map:
        return []
    departures = defaultdict(list)
    by_id = {}
    for portal in portals:
        if portal.key not in excluded:
            departures[portal.source_map].append(portal)
            by_id[portal.key] = portal

    origin, finish = ("origin", 0), ("finish", 0)
    best = {origin: (0, 0.0)}
    previous = {}
    pending = [(0, 0.0, origin)]

    def enqueue(node, parent, cost):
        if node not in best or cost < best[node]:
            best[node] = cost
            previous[node] = parent
            heappush(pending, (*cost, node))

    while pending:
        hops, distance, node = heappop(pending)
        if (hops, distance) != best[node]:
            continue
        if node == finish:
            route = []
            node = previous[finish]
            while node != origin:
                route.append(by_id[node])
                node = previous[node]
            return list(reversed(route))
        portal = by_id.get(node)
        map_id, position = (portal.target_map, portal.destination) if portal else (source_map, source)
        if map_id == target_map:
            tail = math.dist(position, destination) if destination is not None else 0.0
            enqueue(finish, node, (hops, distance + tail))
            continue
        for edge in departures[map_id]:
            enqueue(edge.key, node, (hops + 1, distance + math.dist(position, edge.entrance)))
    return None


def _describe(portal):
    result = {"kind": portal.key[0], "name": portal.name, "from_map_id": portal.source_map,
              "entrance": portal.entrance, "to_map_id": portal.target_map, "expected_arrival": portal.destination}
    if isinstance(portal, GameObjectPortal):
        return dict(result, entry=portal.entry, spawn_id=portal.spawn_id, spell_id=portal.spell_id)
    return dict(result, trigger_id=portal.trigger.id)


def _near_side(trigger, position):
    x, y, _ = trigger.center
    dx, dy = position[0] - x, position[1] - y
    if trigger.shape == 1:
        cosine, sine = math.cos(trigger.yaw), math.sin(trigger.yaw)
        length, width = (axis * 0.4 for axis in trigger.box[:2])
        along = min(length, max(-length, dx * cosine + dy * sine))
        across = min(width, max(-width, dy * cosine - dx * sine))
        return x + along * cosine - across * sine, y + along * sine + across * cosine
    distance = math.hypot(dx, dy)
    ratio = min(1.0, trigger.radius * 0.75 / distance) if distance else 0.0
    return x + dx * ratio, y + dy * ratio


def _entrance(world, trigger):
    position = world.pos
    for x, y in dict.fromkeys((_near_side(trigger, position), trigger.center[:2])):
        for height in dict.fromkeys((position[2], trigger.center[2])):
            path, _ = world.play.nav_path(position, (x, y, height), allow_partial=False)
            if path and trigger.contains(path[-1]):
                return path[-1]
    return None


def _wait_arrival(world, portal, previous, remaining):
    play = world.play

    def arrived():
        return play.teleport_arrival is not None and play.teleport_arrival is not previous

    if not arrived() and remaining() > 0:
        play._wait(arrived, min(12.0, remaining()))
    if not arrived():
        return {"status": "portal_unconfirmed"}
    arrival = play.teleport_arrival
    status = "arrived" if (arrival["kind"] == "cross_map" and arrival["map_id"] == portal.target_map
                           and world.map_id == portal.target_map) else "unexpected_arrival"
    return {"status": status, "arrival": arrival}


def _cross(world, portal, remaining):
    play = world.play
    previous = play.teleport_arrival
    trigger = portal.trigger

    def arrived():
        record = play.teleport_arrival
        return record is not None and record is not previous

    if not trigger.contains(world.pos):
        goal = _entrance(world, trigger)
        if goal is None:
            return {"status": "entrance_unreachable"}
        play.walk_to(lambda: goal, 0.2, "travel-to", [], timeout=remaining(),
                     abort_fn=lambda: arrived() or play.is_dead() or play.pending_worldport is not None or not remaining(),
                     fail="return", require_path=True)
    if play.is_dead():
        return {"status": "character_unavailable"}
    if world.map_id == trigger.map_id and play.pending_worldport is None:
        world._observe_walk_area_triggers()
    return _wait_arrival(world, portal, previous, remaining)


def _cross_object(world, portal, remaining):
    play = world.play
    previous = play.teleport_arrival

    def visible():
        return play.nearest(portal.entry, ("go",),
                            pred=lambda obj: math.dist(obj.position(), portal.entrance) <= 6.0)

    def goal():
        obj = visible()
        return obj.position() if obj else portal.entrance

    def changed_maps():
        return world.map_id != portal.source_map or play.pending_worldport is not None

    if math.dist(world.pos, goal()) > 3.0:
        outcome = play.walk_to(goal, 3.0, "travel-to", [], timeout=remaining(), fail="return",
                               abort_fn=lambda: changed_maps() or play.is_dead() or not remaining(),
                               require_path=True)
        if changed_maps():
            return {"status": "unexpected_arrival", "arrival": play.teleport_arrival}
        if play.is_dead():
            return {"status": "character_unavailable"}
        if outcome != "ok" and math.dist(world.pos, goal()) > 5.0:
            return {"status": "entrance_unreachable"}
    obj = visible()
    if obj is None or math.dist(world.pos, obj.position()) > 5.0:
        return {"status": "portal_unavailable"}
    if not remaining():
        return {"status": "timed_out"}
    world.gameobject_use(obj.guid)
    return _wait_arrival(world, portal, previous, remaining)


def _travel(world, portals, target_map, destination, timeout):
    report = {"legs": [], "unreachable_triggers": [], "unavailable_portal_spawns": []}
    excluded = set()
    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    while world.map_id != target_map:
        if not remaining():
            return dict(report, status="timed_out")
        route = plan_route(portals, world.map_id, world.pos, target_map, destination, excluded)
        if not route:
            return dict(report, status="route_unavailable")
        edge = route[0]
        is_object = isinstance(edge, GameObjectPortal)
        outcome = _cross_object(world, edge, remaining) if is_object else _cross(world, edge, remaining)
        report["legs"].append(dict(_describe(edge), **outcome))
        if outcome["status"] in {"entrance_unreachable", "portal_unavailable"}:
            excluded.add(edge.key)
            if is_object:
                report["unavailable_portal_spawns"].append(edge.spawn_id)
            else:
                report["unreachable_triggers"].append(edge.trigger.id)
        elif outcome["status"] != "arrived":
            return dict(report, status=outcome["status"])

    if destination is None:
        return dict(report, status="arrived")
    if not remaining():
        return dict(report, status="timed_out")
    start_map = world.map_id
    outcome = world.play.walk_to(lambda: destination, 1.0, "travel-to", [], timeout=remaining(),
                                 abort_fn=lambda: world.play.is_dead() or world.play.pending_worldport is not None or not remaining(),
                                 fail="return", require_path=True)
    if world.map_id != start_map or world.play.pending_worldport is not None:
        status = "unexpected_arrival"
    elif outcome == "ok":
        status = "arrived"
    else:
        status = "destination_unreachable"
    return dict(report, status=status)


def execute(world, verb, args):
    usage = f"usage: {verb} MAP_ID [X,Y,Z]" + (" [timeout=SECONDS]" if verb == "travel-to" else "")
    positional = list(args)
    timeout = 180.0
    if positional and verb == "travel-to" and positional[-1].startswith("timeout="):
        timeout = float(positional.pop().partition("=")[2])
    if len(positional) not in (1, 2) or not positional[0].isdecimal() or not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(usage)
    destination = tuple(map(float, positional[1].split(","))) if len(positional) == 2 else None
    if destination is not None and (len(destination) != 3 or not all(math.isfinite(point) for point in destination)):
        raise ValueError(usage)
    target_map = int(positional[0])
    result = {"target_map_id": target_map, "destination": destination}
    event = "travel_plan" if verb == "travel-route" else "travel_result"

    if world.map_id is None or world.pos is None or world.play.pending_worldport is not None:
        emit_data(world, event, dict(result, status="position_unavailable"))
        return
    try:
        portals = world.client_catalog.travel_portals if world.map_id != target_map else []
    except (OSError, ValueError, struct.error):
        portals = []
    if world.map_id != target_map and not portals:
        emit_data(world, event, dict(result, status="portal_data_unavailable"))
        return

    if verb == "travel-route":
        route = plan_route(portals, world.map_id, world.pos, target_map, destination)
        result.update(status="planned" if route is not None else "route_unavailable", from_map_id=world.map_id,
                      portals=[_describe(portal) for portal in route] if route is not None else [])
    elif world.play.is_dead() or world.play.on_taxi() or world.on_transport or world.play.vehicle:
        result.update(status="character_unavailable")
    else:
        result.update(_travel(world, portals, target_map, destination, timeout),
                      map_id=world.map_id, position=world.pos)
    emit_data(world, event, result)
