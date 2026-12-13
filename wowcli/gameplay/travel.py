"""Plan and follow ground routes through portals and scheduled transports."""

from collections import defaultdict
from functools import cache
from heapq import heappop, heappush
import math
import struct
import time

from wowcli import portal_visibility
from wowcli.creature_portals import CreaturePortal
from wowcli.factions import FACTION_BY_RACE
from wowcli.gameplay import (
    bastion, frozen_throne, game_error, gossip, portal_jump, spell_areas, taxi_ride, transport_ride, transports, vehicle_ride,
)
from wowcli.gameplay.world_view import interaction_blocks
from wowcli.gossip_portals import GossipPortal
from wowcli.portal_data import GameObjectPortal, Portal
from wowcli.session import emit_data


COMMANDS = {"travel-route", "travel-to"}
DEFAULT_TIMEOUT = transport_ride.DEFAULT_TIMEOUT
GROUND_SPEED_ESTIMATE = 7.0
GROUND_ALLOWANCE = 60.0
CHECKPOINT_ARRIVAL_RADIUS = 3.0
CHECKPOINT_INTERACTION_SECONDS = 2.0
NPC_GOSSIP_FLAG = 0x01
NPC_SPELLCLICK_FLAG = 0x01000000
INTERACTION_RANGE = 5.0


class TravelDeadline:
    # Reserve time once for each scheduled leg considered during a journey.

    def __init__(self, timeout, *, default=DEFAULT_TIMEOUT, allowance=GROUND_ALLOWANCE):
        self.started = time.monotonic()
        self.explicit = timeout
        self.default = default
        self.allowance = allowance
        self.scheduled = {}

    def include(self, route):
        if self.explicit is None:
            self.scheduled.update((edge.key, edge.schedule_budget) for edge in route
                                  if isinstance(edge, transport_ride.TransportLeg))

    @property
    def seconds(self):
        if self.explicit is not None:
            return self.explicit
        return max(self.default, self.allowance + sum(self.scheduled.values()))

    @property
    def expires(self):
        return self.started + self.seconds

    def remaining(self):
        return max(0.0, self.expires - time.monotonic())


def plan_route(edges, source_map, source, target_map, destination=None, excluded=(), *,
               walk_distance=math.dist, ride_time=None):
    if source_map == target_map and destination is None:
        return []
    departures = defaultdict(list)
    by_id = {}
    for edge in edges:
        if edge.key not in excluded:
            departures[edge.source_map].append(edge)
            by_id[edge.key] = edge

    origin, finish = ("origin", 0), ("finish", 0)
    best = {origin: (0, 0.0)}
    previous = {}
    pending = [(0, 0.0, origin, ())]

    def enqueue(node, parent, hops, arrival):
        edge = by_id.get(node)
        if isinstance(edge, transport_ride.TransportLeg):
            arrival += edge.estimated_seconds if ride_time is None else ride_time(edge, arrival)
        elif isinstance(edge, CreaturePortal) and edge.ride_seconds:
            arrival += edge.ride_seconds
        elif isinstance(edge, (GameObjectPortal, GossipPortal, CreaturePortal)) and edge.source_map == edge.target_map:
            arrival += CHECKPOINT_INTERACTION_SECONDS
        cost = (hops, arrival)
        if node not in best or cost < best[node]:
            best[node] = cost
            previous[node] = parent
            heappush(pending, (*cost, node, ()))

    def competitive(node, bound):
        return (node not in best or bound < best[node]) and (finish not in best or bound < best[finish])

    def offer_walk(parent, node, start, end, hops):
        # A mesh walk, including its two endpoints, cannot beat the straight line.
        # Delay the native query until this approach could be the next leg.
        earliest = best[parent][1] + math.dist(start, end) / GROUND_SPEED_ESTIMATE
        if not competitive(node, (hops, earliest)):
            return
        if walk_distance is math.dist:
            enqueue(node, parent, hops, earliest)
        else:
            heappush(pending, (hops, earliest, node, (parent, start, end)))

    while pending:
        hops, seconds, node, walk = heappop(pending)
        if walk:
            if competitive(node, (hops, seconds)):
                parent, start, end = walk
                distance = walk_distance(start, end)
                if math.isfinite(distance):
                    enqueue(node, parent, hops, best[parent][1] + distance / GROUND_SPEED_ESTIMATE)
            continue
        if (hops, seconds) != best[node]:
            continue
        if node == finish:
            route = []
            node = previous[finish]
            while node != origin:
                route.append(by_id[node])
                node = previous[node]
            return list(reversed(route))
        previous_edge = by_id.get(node)
        map_id, position = (previous_edge.target_map, previous_edge.destination) if previous_edge else (source_map, source)
        if map_id == target_map:
            if destination is None:
                enqueue(finish, node, hops, seconds)
                continue
            offer_walk(node, finish, position[:len(destination)], destination, hops)
        for edge in departures[map_id]:
            changes_map = edge.target_map != map_id
            if map_id == target_map and changes_map:
                continue
            entrance = getattr(edge, "approach_point", None) or edge.entrance
            offer_walk(node, edge.key, position, entrance, hops + changes_map)
    return None


def _visible_interactive(play, portal, kind, npc_flag=0):
    return play.nearest(portal.entry, (kind,), pred=lambda obj:
                        (not npc_flag or obj.npc_flags & npc_flag)
                        and math.dist(obj.position(), portal.entrance) <= 6.0)


def _below_level(world, edge):
    if not isinstance(edge, GameObjectPortal) or edge.required_level is None:
        return False
    level = world.play.player_level()
    return bool(level and level < edge.required_level)


def _missing_quests(world, edge):
    if isinstance(edge, GameObjectPortal) and edge.required_quest is not None:
        return not portal_visibility.QuestState(edge.required_quest, edge.quest_states).allows(world)
    if not isinstance(edge, (CreaturePortal, GossipPortal)) or not edge.visibility:
        return False
    if any(all(condition.allows(world) for condition in option) for option in edge.visibility):
        return False
    if isinstance(edge, GossipPortal):
        return True  # Seeing an NPC does not prove the menu choice is available.
    # A clickable spawn in view takes precedence over the exported phase rules.
    return (world.map_id != edge.source_map
            or _visible_interactive(world.play, edge, "unit", NPC_SPELLCLICK_FLAG) is None)


def _object_block(play, portal, obj):
    # Naxxramas can clear NOT_SELECTABLE as soon as a wing boss engages.
    if portal.source_map == 533 and portal.entry in (181575, 181576, 181577, 181578) and play.in_combat():
        return {"status": "in_combat"}
    if obj is not None and (blocks := interaction_blocks(obj.go_flags)):
        return {"status": "portal_locked", "go_flags": obj.go_flags, "interaction_blocks": blocks}
    return {}


def _direct_landing(edge, target_map, destination):
    return (destination is not None and edge.target_map == target_map
            and math.dist(destination, edge.destination[:len(destination)]) <= CHECKPOINT_ARRIVAL_RADIUS)


def _route_failure(world, route, target_map, destination):
    for edge in route:
        if _below_level(world, edge):
            return {"status": "level_required", "level": world.play.player_level(), "blocked_leg": describe_leg(edge)}
        if _missing_quests(world, edge):
            failure = {"status": "quest_required", "blocked_leg": describe_leg(edge)}
            if isinstance(edge, GameObjectPortal):
                failure["quest_status"] = world.play.quest_status(edge.required_quest)
            return failure
    if route and frozen_throne.is_entrance(route[0]) and world.map_id == frozen_throne.MAP:
        if block := frozen_throne.blocked(world, route[0]):
            return dict(block, blocked_leg=describe_leg(route[0]))
    if route and isinstance(route[0], GameObjectPortal) and _direct_landing(route[0], target_map, destination):
        obj = _visible_interactive(world.play, route[0], "go")
        if block := _object_block(world.play, route[0], obj):
            return dict(block, blocked_leg=describe_leg(route[0]))
    return {}


def _blocked_gate_keys(world, edges, target_map, destination):
    # Keep a blocked landing only if no gate to it is known to be usable.
    # Otherwise a nearer portal in a different phase could hide the right one.
    blocked, blocked_direct = set(), set()
    open_direct = False
    for edge in edges:
        phase_gate = isinstance(edge, (CreaturePortal, GossipPortal)) and edge.visibility
        object_gate = isinstance(edge, GameObjectPortal) and (
            edge.required_level is not None or edge.required_quest is not None)
        if not phase_gate and not object_gate:
            continue
        direct = _direct_landing(edge, target_map, destination)
        if _below_level(world, edge) or _missing_quests(world, edge):
            (blocked_direct if direct else blocked).add(edge.key)
        elif direct:
            open_direct = True
    if open_direct:
        blocked.update(blocked_direct)
    return blocked


def _player_edges(world, edges):
    for edge in edges:
        if isinstance(edge, GameObjectPortal):
            edge = edge.for_player(world.play)
            if edge is None:
                continue
        elif isinstance(edge, CreaturePortal) and edge.spawn_id is None:
            flag = NPC_SPELLCLICK_FLAG if edge.interaction == "spellclick" else NPC_GOSSIP_FLAG
            if edge.source_map != world.map_id or not _visible_interactive(world.play, edge, "unit", flag):
                continue
        yield edge


def plan_ground_route(world, edges, target_map, destination, excluded=()):
    """Compare walkable routes around local portals, transports and vehicle rides."""
    edges = list(_player_edges(world, edges))
    blocked = _blocked_gate_keys(world, edges, target_map, destination)
    retrying = bool(excluded)
    if blocked:
        excluded = blocked.union(excluded)
    source = world.pos
    args = edges, world.map_id, source, target_map, destination, excluded
    if world.map_id != target_map or destination is None or len(destination) != 3:
        route = plan_route(*args)
        if route is None and blocked and not retrying and world.map_id != target_map:
            # Diagnose prerequisites on the initial plan. A locked alternative
            # must not hide a failed approach after a real attempt.
            return plan_route(edges, world.map_id, source, target_map, destination)
        return route

    local_npcs = [edge for edge in edges if isinstance(edge, CreaturePortal) and edge.source_map == target_map]
    devices = {edge.entrance for edge in edges if isinstance(edge, GameObjectPortal)
               and edge.source_map == edge.target_map == target_map}
    # A short line between two portals can cross a gap, as at Baleroc's bridge.
    scripted_links = any(edge.interaction in {"vehicle_ride", "spell_area", "proximity", "taxi_ride", "spellclick"}
                         for edge in local_npcs)
    nearby_transport = abs(source[2] - destination[2]) >= 20 and any(
        isinstance(edge, transport_ride.TransportLeg)
        and edge.source_map == edge.target_map == target_map and edge.key not in excluded
        and abs(edge.entrance[2] - edge.destination[2]) >= 20
        and math.dist(source, edge.entrance) <= 100 and math.dist(destination, edge.destination) <= 100
        for edge in edges
    )
    local_triggers = {edge.entrance: edge.trigger for edge in edges if isinstance(edge, Portal)
                      and edge.source_map == edge.target_map == target_map}
    if not scripted_links and not devices and not nearby_transport and not local_triggers:
        return plan_route(*args)
    interactions = {edge.approach_point or edge.entrance for edge in local_npcs} if scripted_links else set()
    if devices:
        interactions.update(devices)
        interactions.update(edge.entrance for edge in edges if isinstance(edge, GossipPortal)
                            and edge.source_map == edge.target_map == target_map)

    @cache
    def walking_distance(start, end):
        direct = math.dist(start, end)
        if direct <= 1.0:
            return direct
        path, status = world.play.nav_path(start, end, allow_partial=False)
        if status in {"nonav", "error"}:
            return direct
        tolerance = INTERACTION_RANGE if end in interactions else 2.0
        if not path:
            return math.inf
        if math.dist(path[-1], end) > tolerance:
            # The mesh can reach the entrance floor well below a tall trigger's centre.
            if end not in local_triggers or not local_triggers[end].contains(path[-1]):
                return math.inf
        points = (start, *path, end)
        return sum(math.dist(a, b) for a, b in zip(points, points[1:]))

    now = time.monotonic()

    @cache
    def observed_phase(route):
        return transports._observation(world, route, now).get("estimated_progress_ms")

    def ride_time(leg, ready_seconds):
        phase = observed_phase(leg.route)
        if phase is None:
            return leg.estimated_seconds
        return transport_ride.observed_ride_seconds(leg, phase, ready_seconds, world.play.run_speed())

    return plan_route(*args, walk_distance=walking_distance, ride_time=ride_time if nearby_transport else None)


def describe_leg(portal):
    result = {"kind": portal.key[0], "name": portal.name, "from_map_id": portal.source_map,
              "entrance": portal.entrance, "to_map_id": portal.target_map, "expected_arrival": portal.destination}
    if isinstance(portal, transport_ride.TransportLeg):
        if portal.origin.station and portal.target.station:
            result.update(departure_station=portal.origin.station, arrival_station=portal.target.station)
        return dict(result, entry=portal.route.entry, spawn_id=portal.route.spawn_id,
                    departure_node=portal.origin.node.index, arrival_node=portal.target.node.index,
                    estimated_seconds=round(portal.estimated_seconds, 1),
                    schedule_budget_seconds=portal.schedule_budget)
    if isinstance(portal, (CreaturePortal, GossipPortal)) and portal.visibility:
        result["quest_options"] = portal_visibility.describe(portal.visibility)
    if isinstance(portal, (GameObjectPortal, GossipPortal)) and portal.required_faction is not None:
        result["required_faction"] = portal.required_faction
    if isinstance(portal, GameObjectPortal):
        result.update(entry=portal.entry, spawn_id=portal.spawn_id, spell_id=portal.spell_id)
        if portal.teleport_spell_id is not None:
            result["teleport_spell_id"] = portal.teleport_spell_id
        if portal.landing:
            result["landing_quest_id"] = portal.landing.quest
            result["landing"] = "ship" if portal.destination == portal.landing.ship else "base"
        if portal.required_level is not None:
            result["required_level"] = portal.required_level
        if portal.required_quest is not None:
            result.update(required_quest_id=portal.required_quest, allowed_quest_states=portal.quest_states)
        return result
    if isinstance(portal, CreaturePortal):
        result.update(entry=portal.entry, spawn_id=portal.spawn_id)
        if portal.activation_spell is not None:
            result["spell_id"] = portal.activation_spell
        if portal.taxi_path_id is not None:
            result["taxi_path_id"] = portal.taxi_path_id
        if portal.required_quest is not None:
            result["required_quest_id"] = portal.required_quest
        if portal.required_class is not None:
            result["required_class_id"] = portal.required_class
        if portal.ride_seconds:
            result["estimated_seconds"] = portal.ride_seconds
            if portal.ride_trigger == "spellclick":
                result["trigger"] = "spellclick"
        if portal.approach_point is not None:
            result["approach_point"] = portal.approach_point
        if portal.possible_arrivals:
            result["possible_arrivals"] = portal.possible_arrivals
        return result
    if isinstance(portal, GossipPortal):
        choices = []
        for menu, option in portal.choices:
            choice = {"option_text": option} if isinstance(option, str) else {"option_id": option}
            if menu is not None:
                choice["menu_id"] = menu
            choices.append(choice)
        result.update(entry=portal.entry, spawn_id=portal.spawn_id, source_kind=portal.source_kind, choices=choices)
        if portal.approach_detour is not None:
            trigger_id, waypoint = portal.approach_detour
            result["approach_detour"] = {"avoid_trigger_id": trigger_id, "waypoint": waypoint}
        if portal.required_race is not None:
            result["required_race"] = portal.required_race
        if portal.possible_arrivals:
            result["possible_arrivals"] = portal.possible_arrivals
        return result
    result["trigger_id"] = portal.trigger.id
    if portal_jump.required(portal):
        result["movement"] = "jump"
        if portal.approach_point:
            result["approach_point"] = portal.approach_point
    elif portal.transfer_on_exit:
        result["movement"] = "enter_then_leave"
    if portal.spell_id is not None:
        result["spell_id"] = portal.spell_id
    if portal.required_faction is not None:
        result["required_faction"] = portal.required_faction
    if portal.required_quest is not None:
        result["required_quest_id"] = portal.required_quest
    return result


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


def _trigger_pathfinder(world, trigger):
    play = world.play
    if trigger.map_id == 571 and trigger.id in (5340, 5341):
        # Naxxanar's narrow upper portals are side by side. Approaching one
        # diagonally from the landing can activate the other floor first.
        other_id = 5341 if trigger.id == 5340 else 5340
        other = next((t for t in world.client_catalog.area_triggers()
                      if t.map_id == trigger.map_id and t.id == other_id), None)
        if other is not None:
            x, y, z = trigger.center
            waypoint = (x, y - trigger.box[1] / 2 - 2, z)
            return lambda start, end: _path_around_trigger(play.nav_path, other, start, end, waypoint)
    if trigger.shape != 1 or not 0 < trigger.box[2] < 1.0:
        return None
    # A regular navigation lift can place the character above a shallow trigger.
    lift = trigger.box[2] / 4
    return lambda start, end: play.nav_path(start, end, allow_partial=False, z_lift=lift)


def _trigger_goals(trigger, position):
    for x, y in dict.fromkeys((_near_side(trigger, position), trigger.center[:2])):
        for height in dict.fromkeys((position[2], trigger.center[2])):
            yield x, y, height
    if trigger.shape == 1:
        # A doorway can extend past the mesh edge (Deadmines 78). Probe the
        # middle of each face from inside the box, keeping its rotation.
        inset = min(1.0, min(trigger.box[:2]) / 10)
        points = trigger.exit_points(trigger.center, -inset)
        yield from sorted(points, key=lambda point: math.dist(point, position))


def reachable_trigger(world, trigger, position):
    pathfinder = _trigger_pathfinder(world, trigger)
    for goal in _trigger_goals(trigger, position):
        path, _ = (pathfinder(position, goal) if pathfinder else
                   world.play.nav_path(position, goal, allow_partial=False))
        if path and trigger.contains(path[-1]):
            return path[-1]
    return None


def _retry_exit(play, trigger, position):
    # The edge of the volume can fall between mesh polygons. Try a second
    # ring before giving up. Avoid partial paths and long detours.
    for clearance in (1.5, 4.5):
        for point in trigger.exit_points(position, clearance):
            path, _ = play.nav_path(position, point, allow_partial=False)
            if (path and not trigger.contains(path[-1]) and math.dist(point[:2], path[-1][:2]) <= 2
                    and sum(math.dist(a, b) for a, b in zip(path, path[1:])) <= math.dist(position, point) + INTERACTION_RANGE):
                return path[-1]
    return None


def _portal_arrival(play, portal):
    if portal.source_map == portal.target_map:
        return play.teleport_arrival
    return play.cross_map_arrival


def _portal_snapshot(play, portal):
    error = getattr(play, "entry_error", None) if portal.target_map != portal.source_map else None
    denial = getattr(play, "trigger_denials", {}).get(portal.trigger.id) if isinstance(portal, Portal) else None
    return _portal_arrival(play, portal), play.transfer_aborts.get(portal.target_map), error, denial


def _portal_response(play, portal, previous):
    current = _portal_snapshot(play, portal)
    return tuple(value if value is not old else None for value, old in zip(current, previous))


def _wait_arrival(world, portal, previous, remaining):
    play = world.play

    def resolved():
        return any(_portal_response(play, portal, previous))

    if not resolved() and remaining() > 0:
        play._wait(resolved, min(12.0, remaining()))
    arrival, abort, error, denial = _portal_response(play, portal, previous)
    if arrival is None:
        extra = {"trigger_denial": denial} if denial else {}
        if abort is not None:
            return {"status": "transfer_aborted", "transfer_abort": abort, **extra}
        if error is not None:
            return {"status": game_error.ENTRY_ERRORS[error["error_code"]], "game_error": error, **extra}
        if denial:
            return {"status": "area_trigger_denied", **extra}
        return {"status": "portal_unconfirmed" if remaining() else "timed_out"}
    expected = arrival["map_id"] == world.map_id == portal.target_map
    if portal.source_map == portal.target_map:
        same_map = expected and arrival["kind"] == "same_map"
        blocked = getattr(portal, "blocked_destination", None)
        if same_map and blocked is not None and math.dist(arrival["position"], blocked) <= CHECKPOINT_ARRIVAL_RADIUS:
            return {"status": "destination_locked", "arrival": arrival}
        expected = same_map and math.dist(arrival["position"], portal.destination) <= CHECKPOINT_ARRIVAL_RADIUS
        if same_map and not expected and isinstance(portal, (GossipPortal, CreaturePortal)):
            if any(math.dist(arrival["position"], point) <= CHECKPOINT_ARRIVAL_RADIUS for point in portal.possible_arrivals):
                return {"status": "arrived", "arrival": arrival, "alternate_landing": True}
    elif expected and (portal_jump.is_window(portal)
                       or isinstance(portal, GameObjectPortal) and portal.teleport_spell_id is not None):
        expected = math.dist(arrival["position"], portal.destination) <= CHECKPOINT_ARRIVAL_RADIUS
    return {"status": "arrived" if expected else "unexpected_arrival", "arrival": arrival}


def _walk_failure(play, outcome, remaining, fallback="entrance_unreachable"):
    if not remaining():
        return "timed_out"
    if outcome == "stuck" and play.rooted:
        return "movement_locked"
    return fallback


def corpse_entrance(world, corpse, remaining, *, preview=False):
    """Resolve a displayed corpse marker to a direct walk-in gate on this map."""
    target = corpse.corpse_map_id
    if world.map_id != corpse.map_id or target == world.map_id:
        return {"status": "no_local_entrance"}
    try:
        portals = world.client_catalog.travel_portals
    except (OSError, ValueError, struct.error):
        portals = ()
    if not portals:
        return {"status": "portal_data_unavailable"}
    faction = FACTION_BY_RACE.get(world.char_race)
    choices = [edge for edge in portals
               if isinstance(edge, Portal) and edge.source_map == world.map_id and edge.target_map == target
               and edge.required_faction in (None, faction) and edge.spell_id is None
               and not portal_jump.required(edge)]
    if not choices:
        return {"status": "no_local_entrance"}
    # Map.dbc supplies a map pin, sometimes hundreds of yards from a real trigger.
    for gate in sorted(choices, key=lambda edge: math.dist(edge.entrance[:2], corpse.position[:2])):
        if not remaining():
            return {"status": "timed_out"}
        inside = gate.trigger.contains(world.pos)
        point = world.pos if inside else reachable_trigger(world, gate.trigger, world.pos)
        if point is None:
            continue
        leg = dict(describe_leg(gate), walk_to=point)
        if not remaining():
            return dict(leg, status="timed_out")
        if preview and gate.required_quest is not None and world.quest_progress.completed(gate.required_quest) is False:
            return dict(leg, status="quest_required")
        if preview:
            return dict(leg, status="route_available")
        return dict(leg, **_cross(world, gate, remaining, ghost=True, approach=None if inside else point))
    return {"status": "entrance_unreachable"}


def _cross(world, portal, remaining, *, ghost=False, approach=None):
    if portal.required_quest is not None and world.quest_progress.completed(portal.required_quest) is False:
        return {"status": "quest_required"}
    play = world.play
    previous = _portal_snapshot(play, portal)
    trigger = portal.trigger

    def resolved():
        return any(_portal_response(play, portal, previous))

    def unavailable():
        if ghost:
            return not play.is_ghost() and play.pending_worldport is None and not resolved()
        return play.is_dead()

    def leave_trigger():
        goal = _retry_exit(play, trigger, world.pos)
        if not remaining():
            return {"status": "timed_out"}
        if goal is None:
            return {"status": "trigger_exit_unreachable"}
        outcome = play.walk_to(lambda: goal, 0.2, "corpse-return" if ghost else "travel-to", [], timeout=remaining(),
                               abort_fn=lambda: resolved() or unavailable() or play.pending_worldport is not None or not remaining(),
                               fail="return", require_path=True, allow_ground_links=False)
        if unavailable():
            return {"status": "character_unavailable"}
        if not resolved() and play.pending_worldport is None and trigger.contains(world.pos):
            return {"status": _walk_failure(play, outcome, remaining, "trigger_exit_unreachable")}
        if ghost and world.map_id == trigger.map_id and not resolved() and play.pending_worldport is None:
            world._observe_walk_area_triggers(ghost_entrance=trigger.id)
        return None

    tracker = getattr(world, "_walk_trigger_tracker", None)
    retry = (tracker is not None and tracker.map_id == trigger.map_id and trigger.id in tracker.inside
             and portal.source_map != portal.target_map and trigger.contains(world.pos))
    if retry:
        # Some realms transfer on the leave packet itself. Check before walking back.
        if failure := leave_trigger():
            return failure
        if not resolved() and remaining():
            play._wait(resolved, min(1.0, remaining()))
        if resolved() or play.pending_worldport is not None or not remaining():
            return _wait_arrival(world, portal, previous, remaining)

    if not trigger.contains(world.pos):
        if portal_jump.required(portal):
            failure = portal_jump.jump(world, trigger, remaining)
            if failure and play.pending_worldport is None and not resolved():
                return {"status": failure}
            return _wait_arrival(world, portal, previous, remaining)
        goal = approach or reachable_trigger(world, trigger, world.pos)
        if not remaining():
            return {"status": "timed_out"}
        if goal is None:
            return {"status": "entrance_unreachable"}
        pathfinder = _trigger_pathfinder(world, trigger)
        options = {"pathfinder": pathfinder, "allow_ground_links": False} if pathfinder else {}
        if portal.spell_id is not None:
            options["defer_area_trigger"] = trigger.id
        outcome = play.walk_to(lambda: goal, 0.2, "corpse-return" if ghost else "travel-to", [], timeout=remaining(),
                               abort_fn=lambda: resolved() or unavailable() or play.pending_worldport is not None or not remaining(),
                               fail="return", require_path=True, **options)
        if (outcome == "stuck" and not resolved() and play.pending_worldport is None
                and not unavailable() and not trigger.contains(world.pos)):
            return {"status": _walk_failure(play, outcome, remaining)}
        if portal.spell_id is not None and remaining() and world.map_id == trigger.map_id and trigger.contains(world.pos):
            # Movement and area triggers run on separate update queues. Let the stop reach the map thread first.
            world.pump(min(0.25, remaining()))
    if unavailable():
        return {"status": "character_unavailable"}
    if frozen_throne.is_entrance(portal) and world.map_id == trigger.map_id and not resolved() and remaining():
        if block := frozen_throne.blocked(world, portal):
            return block
    if remaining() and world.map_id == trigger.map_id and not resolved() and play.pending_worldport is None:
        if ghost:
            world._observe_walk_area_triggers(ghost_entrance=trigger.id)
        else:
            world._observe_walk_area_triggers()
        if portal.transfer_on_exit and trigger.contains(world.pos):
            # Walk back out only if the entry script left the character inside.
            world.pump(min(0.25, remaining()))
            if not resolved() and play.pending_worldport is None and remaining() and trigger.contains(world.pos):
                if failure := leave_trigger():
                    return failure
    return _wait_arrival(world, portal, previous, remaining)


def _path_around_trigger(nav_path, trigger, start, end, waypoint):
    def clear_path(origin, destination):
        path, _ = nav_path(origin, destination, allow_partial=False)
        if path and not trigger.crosses_path([origin, *path]):
            return path
        return None

    direct = clear_path(start, end)
    if direct:
        return direct, "ok"
    first = clear_path(start, waypoint)
    last = clear_path(first[-1], end) if first else None
    return ([*first, *last], "ok") if last else (None, "nopath")


def _approach_interactive(world, portal, kind, remaining, *, stop_at_contact=False, npc_flag=0):
    play = world.play
    ground_point = getattr(portal, "approach_point", None)

    def visible():
        return _visible_interactive(play, portal, kind, npc_flag)

    def goal():
        if ground_point is not None:
            return ground_point
        obj = visible()
        return obj.position() if obj else portal.entrance

    def contact_range(obj):
        if ground_point is None:
            return INTERACTION_RANGE
        # Native NPC interaction includes both units' combat reach.
        player = play.me()
        return INTERACTION_RANGE + obj.combat_reach + (player.combat_reach if player else 0)

    def changed_maps():
        return world.map_id != portal.source_map or play.pending_worldport is not None

    def in_contact():
        if not stop_at_contact:
            return False
        obj = visible()
        return obj is not None and math.dist(world.pos, obj.position()) <= contact_range(obj)

    stop_range = 0.3 if ground_point is not None else 3.0
    if math.dist(world.pos, goal()) > stop_range and not in_contact():
        path_options = {}
        detour = getattr(portal, "approach_detour", None)
        if detour is not None:
            trigger_id, waypoint = detour
            trigger = next((area for area in world.client_catalog.area_triggers()
                            if area.id == trigger_id and area.map_id == portal.source_map), None)
            if trigger is None:
                return None, {"status": "entrance_unreachable"}
            path_options = {"pathfinder": lambda start, end: _path_around_trigger(play.nav_path, trigger, start, end, waypoint),
                            "allow_ground_links": False}
        outcome = play.walk_to(goal, stop_range, "travel-to", [], timeout=remaining(), fail="return",
                               abort_fn=lambda: changed_maps() or play.is_dead() or not remaining() or in_contact(),
                               require_path=True, **path_options)
        if changed_maps():
            return None, {"status": "unexpected_arrival", "arrival": play.teleport_arrival}
        if play.is_dead():
            return None, {"status": "character_unavailable"}
        if outcome != "ok" and not in_contact() and math.dist(world.pos, goal()) > INTERACTION_RANGE:
            return None, {"status": _walk_failure(play, outcome, remaining)}
    obj = visible()
    siege_docks = kind == "unit" and portal.source_map == 1136 and portal.entry == 73536
    # Siege portals appear after the event. At the garrison the quest's
    # detection aura can arrive after the first position update.
    if obj is None and (siege_docks or (isinstance(portal, GameObjectPortal) and portal.landing)):
        play._wait(lambda: visible() or changed_maps() or play.is_dead(), min(2.0 if siege_docks else 4.0, remaining()))
        if changed_maps():
            return None, {"status": "unexpected_arrival", "arrival": play.teleport_arrival}
        if play.is_dead():
            return None, {"status": "character_unavailable"}
        obj = visible()
        if siege_docks and obj is None and remaining():
            return None, {"status": "portal_unavailable", "unlock_event": "sha_of_pride_aftermath"}
    if not remaining():
        return None, {"status": "timed_out"}
    if obj is None or math.dist(world.pos, obj.position()) > contact_range(obj):
        return None, {"status": "portal_unavailable"}
    # Both Halls of Origination device scripts refuse to teleport in combat.
    if kind == "go" and portal.source_map == 644 and portal.entry in (204972, 204979) and play.in_combat():
        return None, {"status": "in_combat"}
    return obj, None


def _cross_click(world, portal, remaining):
    if isinstance(portal, GameObjectPortal) and _missing_quests(world, portal):
        return {"status": "quest_required", "quest_status": world.play.quest_status(portal.required_quest)}
    creature = isinstance(portal, CreaturePortal)
    ride = creature and portal.interaction == "vehicle_ride"
    flight = creature and portal.interaction == "taxi_ride"
    click_ride = flight or (ride and portal.ride_trigger == "spellclick")
    obj, failure = _approach_interactive(world, portal, "unit" if creature else "go", remaining,
                                         stop_at_contact=creature and portal.interaction != "spellclick",
                                         npc_flag=NPC_GOSSIP_FLAG if ride and not click_ride else 0)
    if failure is not None:
        return failure
    if not creature and (block := _object_block(world.play, portal, obj)):
        return block
    previous = _portal_snapshot(world.play, portal)
    if not creature:
        world.gameobject_use(obj.guid)
    elif portal.interaction == "spellclick" or click_ride:
        if (click_ride or portal.activation_spell is not None) and not obj.npc_flags & NPC_SPELLCLICK_FLAG:
            return {"status": "portal_locked"}
        if flight:
            return taxi_ride.take_flight(world, portal, obj.guid, remaining)
        world.spellclick(obj.guid)
    elif not obj.npc_flags & NPC_GOSSIP_FLAG:
        return {"status": "portal_locked"}
    else:
        world.gossip_hello(obj.guid)
    if ride:
        return vehicle_ride.wait_for_landing(world, portal, obj.guid, remaining)
    return _wait_arrival(world, portal, previous, remaining)


def _cross_spell_area(world, portal, remaining):
    play = world.play
    previous = _portal_snapshot(play, portal)

    def area():
        if portal.interaction == "proximity":
            return _visible_interactive(play, portal, "unit")
        return spell_areas.at(play, portal.activation_spell, portal.entrance)

    def destination():
        active = area()
        return active.position() if active is not None else portal.entrance

    def resolved():
        return any(_portal_response(play, portal, previous))

    def locked():
        return math.dist(world.pos, portal.entrance) <= 12.0 and area() is None

    def interrupted():
        return resolved() or play.is_dead() or play.pending_worldport is not None or world.map_id != portal.source_map

    if not locked():
        outcome = play.walk_to(destination, 0.5, "travel-to", [], timeout=remaining(), fail="return",
                               abort_fn=lambda: interrupted() or locked() or not remaining(), require_path=True)
        if resolved():
            return _wait_arrival(world, portal, previous, remaining)
        if play.is_dead():
            return {"status": "character_unavailable"}
        if play.pending_worldport is not None or world.map_id != portal.source_map:
            return {"status": "unexpected_arrival"}
        if not remaining():
            return {"status": "timed_out"}
        if outcome == "ok":
            return _wait_arrival(world, portal, previous, remaining)
        if not locked():
            return {"status": _walk_failure(play, outcome, remaining)}
    return {"status": "portal_locked"}


def _cross_gossip(world, portal, remaining):
    source, failure = _approach_interactive(world, portal, portal.source_kind, remaining)
    if failure is not None:
        return failure
    play = world.play

    def transferring():
        return play.pending_worldport is not None or world.map_id != portal.source_map

    previous = None
    world.gossip = None
    play.face(source.position())
    opener = world.gameobject_use if portal.source_kind == "go" else world.gossip_hello
    opener(source.guid)
    for menu_id, selector in portal.choices:
        def received():
            return world.gossip is not None and world.gossip is not previous

        if not received() and remaining():
            play._wait(lambda: received() or transferring() or play.is_dead(), min(6.0, remaining()))
        if transferring():
            return {"status": "unexpected_arrival", "arrival": play.teleport_arrival}
        if play.is_dead():
            return {"status": "character_unavailable"}
        if not remaining():
            return {"status": "timed_out"}
        menu = world.gossip if received() else None
        if menu is None or menu["guid"] != source.guid or (menu_id is not None and menu["menu"] != menu_id):
            return {"status": "gossip_option_unavailable", "observed_menu_id": menu["menu"] if menu else None}
        if isinstance(selector, str):
            option = gossip.free_text_option(menu, selector)
        else:
            options = [row for row in menu["options"] if row["id"] == selector]
            option = options[0] if len(options) == 1 else None
        if option is None or option["coded"] or option["money"]:
            outcome = {"status": "gossip_option_unavailable", "observed_menu_id": menu["menu"]}
            if portal.source_map == portal.target_map:
                field = "text" if isinstance(selector, str) else "id"
                offered_key = "offered_options" if field == "text" else "offered_option_ids"
                outcome[offered_key] = [item[field] for item in menu["options"] if not item["coded"] and not item["money"]]
            return outcome
        previous, last_transfer = menu, _portal_snapshot(play, portal)
        world.gossip_select(option["id"], source.guid, menu["menu"])
    return _wait_arrival(world, portal, last_transfer, remaining)


def _cross_transport(world, leg, deadline):
    status = transport_ride.ride(world, leg.route, leg.origin, leg.target, deadline)
    result = {"status": status}
    if status == "arrived":
        result["arrival"] = {"kind": "disembarked", "map_id": world.map_id, "position": world.pos}
    return result


def follow_route(world, edges, target_map, destination, budget, *, routing_destination=None, approach=None):
    """Follow the selected travel legs and optionally walk to the final position.

    Callers can rank arrivals by an XY destination and supply movement before a crossing.
    Portal interaction and boarding stay in this function.
    """
    report = {"legs": [], "unreachable_triggers": [], "unavailable_portal_spawns": [],
              "unavailable_gossip_spawns": [], "unavailable_transport_spawns": []}
    excluded = set()
    remaining = budget.remaining

    routing_destination = destination if routing_destination is None else routing_destination
    while world.map_id != target_map or routing_destination is not None:
        if not remaining():
            return dict(report, status="timed_out")
        route = plan_ground_route(world, edges, target_map, routing_destination, excluded)
        if route is None:
            return dict(report, status="route_unavailable" if remaining() else "timed_out")
        if not route:
            break
        budget.include(route)
        if not remaining():
            return dict(report, status="timed_out")
        if failure := _route_failure(world, route, target_map, routing_destination):
            return dict(report, **failure)
        for ride in route:
            if isinstance(ride, CreaturePortal) and ride.interaction == "taxi_ride":
                if reason := taxi_ride.requirement(world, ride):
                    return dict(report, status=reason, blocked_leg=describe_leg(ride))
        edge = route[0]
        leg = describe_leg(edge)
        if approach is not None:
            leg["approach"] = approach(edge, remaining)
            if leg["approach"]["status"] != "ready":
                status = leg["approach"]["status"]
                report["legs"].append(dict(leg, status=status))
                return dict(report, status=status)
            if not remaining():
                report["legs"].append(dict(leg, status="timed_out"))
                return dict(report, status="timed_out")
        if isinstance(edge, transport_ride.TransportLeg):
            outcome = _cross_transport(world, edge, budget.expires)
        elif isinstance(edge, CreaturePortal) and edge.interaction in {"spell_area", "proximity"}:
            outcome = _cross_spell_area(world, edge, remaining)
        elif isinstance(edge, (GameObjectPortal, CreaturePortal)):
            outcome = _cross_click(world, edge, remaining)
        elif isinstance(edge, GossipPortal):
            outcome = _cross_gossip(world, edge, remaining)
        else:
            outcome = _cross(world, edge, remaining)
        report["legs"].append(dict(leg, **outcome))
        status = outcome["status"]
        if outcome.get("alternate_landing"):
            excluded.add(edge.key)
        if outcome.get("unlock_event"):
            excluded.update(other.key for other in edges if isinstance(other, CreaturePortal)
                            and other.source_map == edge.source_map and other.entry == edge.entry)
        if outcome.get("interaction_blocks") or outcome.get("unlock_event"):
            if _direct_landing(edge, target_map, routing_destination):
                return dict(report, **outcome, blocked_leg=leg)
        if status in {"entrance_unreachable", "portal_unavailable", "portal_locked", "gossip_option_unavailable"}:
            excluded.add(edge.key)
            if isinstance(edge, (GameObjectPortal, CreaturePortal)):
                if edge.spawn_id is not None:
                    report["unavailable_portal_spawns"].append(edge.spawn_id)
            elif isinstance(edge, GossipPortal):
                report["unavailable_gossip_spawns"].append(edge.spawn_id)
                offered_options = outcome.get("offered_options", outcome.get("offered_option_ids"))
                if offered_options is not None:
                    offered = set(offered_options)
                    destination_locked = (routing_destination is not None and
                                          math.dist(edge.destination[:len(routing_destination)], routing_destination)
                                          <= CHECKPOINT_ARRIVAL_RADIUS)
                    excluded.update(checkpoint.key for checkpoint in edges
                                    if isinstance(checkpoint, GossipPortal)
                                    and checkpoint.source_map == checkpoint.target_map == edge.source_map
                                    and (checkpoint.spawn_id == edge.spawn_id or
                                         (edge.checkpoint_network and checkpoint.checkpoint_network == edge.checkpoint_network))
                                    and (destination_locked or checkpoint.choices[0][1] not in offered))
            else:
                report["unreachable_triggers"].append(edge.trigger.id)
        elif (status in {"pier_unreachable", "insufficient_time_for_voyage"} and not world.on_transport
              and world.map_id == edge.source_map and world.play.pending_worldport is None and not world.play.is_dead()):
            excluded.add(edge.key)
            report["unavailable_transport_spawns"].append(edge.route.spawn_id)
        elif status != "arrived":
            return dict(report, status=status)

    if destination is None:
        return dict(report, status="arrived")
    if not remaining():
        return dict(report, status="timed_out")
    start_map = world.map_id
    outcome = world.play.walk_to(lambda: destination, 1.0, "travel-to", [], timeout=remaining(),
                                 abort_fn=lambda: world.play.is_dead() or world.play.pending_worldport is not None or not remaining(),
                                 fail="return", require_path=True, stop_on_transfer=True)
    if outcome == "transfer" or world.map_id != start_map or world.play.pending_worldport is not None:
        status = "unexpected_arrival"
    elif world.play.is_dead():
        status = "character_unavailable"
    elif outcome == "ok":
        status = "arrived"
    else:
        status = _walk_failure(world.play, outcome, remaining, "destination_unreachable")
    return dict(report, status=status)


def available_edges(catalog, race=None, *, include_same_map=False):
    faction = FACTION_BY_RACE.get(race)
    try:
        portals = [portal for portal in catalog.travel_portals
                   if (include_same_map or portal.source_map != portal.target_map)
                   and getattr(portal, "required_race", None) in (None, race)
                   and getattr(portal, "required_faction", None) in (None, faction)]
    except (OSError, ValueError, struct.error):
        portals = []
    legs = transport_ride.ride_legs if include_same_map else transport_ride.cross_map_legs
    return [*portals, *legs(transport_ride.available_routes(catalog))]


def execute(world, verb, args):
    usage = f"usage: {verb} MAP_ID [X,Y,Z|checkpoint|window|throne]" + (" [timeout=SECONDS]" if verb == "travel-to" else "")
    positional = list(args)
    timeout = None
    if positional and verb == "travel-to" and positional[-1].startswith("timeout="):
        timeout = float(positional.pop().partition("=")[2])
    if (len(positional) not in (1, 2) or not positional[0].isdecimal()
            or timeout is not None and (not math.isfinite(timeout) or timeout <= 0)):
        raise ValueError(usage)
    checkpoint = positional[1:] == ["checkpoint"]
    if checkpoint and int(positional[0]) != bastion.MAP_ID:
        raise ValueError("checkpoint requires the Bastion of Twilight (map 671)")
    window = positional[1:] == ["window"]
    if window and int(positional[0]) != portal_jump.MOLTEN_CORE:
        raise ValueError("window requires Molten Core (map 409)")
    throne = positional[1:] == ["throne"]
    if throne and int(positional[0]) != frozen_throne.MAP:
        raise ValueError("throne requires Icecrown Citadel (map 631)")
    destination = None
    if len(positional) == 2 and not (checkpoint or window or throne):
        destination = tuple(map(float, positional[1].split(",")))
    if destination is not None and (len(destination) != 3 or not all(math.isfinite(point) for point in destination)):
        raise ValueError(usage)
    target_map = int(positional[0])
    result = {"target_map_id": target_map, "destination": destination}
    event = "travel_plan" if verb == "travel-route" else "travel_result"

    if world.map_id is None or world.pos is None or world.play.pending_worldport is not None:
        emit_data(world, event, dict(result, status="position_unavailable"))
        return
    edges = []
    if throne and world.map_id != target_map:
        emit_data(world, event, dict(result, status="outside_instance"))
        return
    if world.map_id != target_map or destination is not None or throne:
        edges = available_edges(world.client_catalog, world.char_race, include_same_map=True)
    if throne:
        gate = next((edge for edge in edges if frozen_throne.is_entrance(edge)), None)
        if gate is None:
            emit_data(world, event, dict(result, status="portal_data_unavailable"))
            return
        destination = result["destination"] = gate.destination
    if world.map_id != target_map and not edges:
        emit_data(world, event, dict(result, status="portal_data_unavailable"))
        return

    if window and world.map_id != target_map:
        edges = [edge for edge in edges if portal_jump.is_window(edge)]
    budget = TravelDeadline(timeout)
    if checkpoint or (world.map_id == target_map == bastion.MAP_ID and destination is not None
                      and world.play.objects_of(bastion.PORTAL, ("unit",))):
        info = bastion.checkpoint(world, budget.remaining)
        if checkpoint or info["status"] in ("context_changed", "timed_out"):
            result["checkpoint"] = info
            if info["status"] != "available":
                emit_data(world, event, dict(result, status=info["status"]))
                return
            destination = result["destination"] = info["destination"]
        if info["status"] == "available":
            portals = bastion.portals(world, info["destination"], NPC_SPELLCLICK_FLAG)
            if checkpoint and not portals and math.dist(world.pos, destination) > CHECKPOINT_ARRIVAL_RADIUS:
                emit_data(world, event, dict(result, status="portal_unavailable"))
                return
            edges.extend(portals)

    if verb == "travel-route":
        route = plan_ground_route(world, edges, target_map, destination)
        legs = [describe_leg(edge) for edge in route or ()]
        result.update(status="planned" if route is not None else "route_unavailable", from_map_id=world.map_id,
                      legs=legs, portals=[leg for leg in legs if leg["kind"] != "transport"])
        if route is not None:
            result.update(_route_failure(world, route, target_map, destination))
            budget.include(route)
            result["timeout_seconds"] = budget.seconds
    elif world.play.is_dead() or world.play.on_taxi() or world.on_transport or world.play.vehicle:
        result.update(status="character_unavailable")
    else:
        result.update(follow_route(world, edges, target_map, destination, budget),
                      map_id=world.map_id, position=world.pos, timeout_seconds=budget.seconds)
    if verb == "travel-to":
        result["rooted"] = world.play.rooted
    emit_data(world, event, result)
