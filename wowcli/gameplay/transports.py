"""Observed transport schedules in a normal game session."""

import math
import struct
import time
from typing import NamedTuple

from wowcli.gameplay.vehicles import passenger_pose
from wowcli.session import emit_data
from wowcli.transport_data import (
    CAPTAIN_ELLIS, FILENAME, HORDE_SUBMARINE, HORDE_SUBMARINE_STOPS, MERCY_ISLAND, MERCY_PIER,
    DUROTAR_PIER, AIRSHIPS, SISTER_MERCY, SPEAR_OF_DUROTAR, STOLEN_ZEPPELIN, WESTGUARD_PIER, world_point,
)


MO_TRANSPORT_HIGH_GUID = 0x1FC


def is_world_transport(guid):
    return guid >> 52 == MO_TRANSPORT_HIGH_GUID


def phase_from_fields(progress, state, period, now):
    """Resolve a moving transport's sampled progress using its READY/ACTIVE state."""
    if progress is None or state not in (0, 1):
        return None
    fraction, sampled = progress
    elapsed_ms = max(0, now - sampled) * 1000 if state == 0 else 0
    return (fraction * period / 65535 + elapsed_ms) % period


def matches(route, obj):
    return (obj.kind == "go" and is_world_transport(obj.guid) and obj.entry == route.entry
            and (route.local or obj.guid & 0xFFFFFFFF == route.spawn_id))


def _observation(world, route, now):
    obj = next((item for item in world.play.objs.values()
                if matches(route, item) and item.transport_progress is not None), None)
    if obj is None:
        return {"status": "unobserved"}
    progress, seen_at = obj.transport_progress
    # A local transport's create block reports its stationary animation origin.
    sample_dock = next((dock for dock in route.docks if dock.node.map_id == world.map_id
                        and (route.local or (obj.pos and math.dist(obj.pos, dock.node.position) <= 1.0))
                        and dock.remaining_ms(progress, route.period_ms)), None)
    elapsed = max(0, now - seen_at)
    phase = (progress + int(elapsed * 1000)) % route.period_ms
    result = {"status": "observed", "guid": str(obj.guid), "sample_map_id": world.map_id,
              "sample_position": obj.pos, "sample_progress_ms": progress, "sample_age_seconds": round(elapsed, 2),
              "sample_dock_node": sample_dock.node.index if sample_dock else None, "estimated_progress_ms": phase}
    if route.track is not None:
        if route.entry == SPEAR_OF_DUROTAR or route.patrol_map is not None:
            result["estimated_map_id"] = route.track.map_at(phase)
        position, heading = route.track.pose(phase)
        result.update(estimated_position=position, estimated_heading=heading)
    return result


class PassengerFrame(NamedTuple):
    """One sample shared by the ship and everyone attached to it."""
    guid: int
    origin: tuple[float, float, float]
    heading: float

    def fields(self, offset):
        position, _ = passenger_pose(self.origin, self.heading, offset)
        return {"position": position, "position_source": "transport_estimate",
                "transport_guid": str(self.guid), "deck_position": offset[:3]}

    def project(self, obj):
        if obj.guid == self.guid:
            return {"position": self.origin, "position_source": "transport_estimate"}
        if obj.deck_attachment and obj.deck_attachment[0] == self.guid:
            return self.fields(obj.deck_attachment[1])
        return {}


def tracked_route(world, obj):
    try:
        routes = world.client_catalog.transport_routes
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        return None
    return next((r for r in routes if r.track is not None and matches(r, obj)), None)


def passenger_frame(world):
    if not getattr(world, "on_transport", False) or world.transport_local is None or world.play.vehicle:
        return None
    obj = world.play.objs.get(world.transport_guid)
    if obj is None or obj.transport_progress is None:
        return None
    route = tracked_route(world, obj)
    if route is None:
        return None
    observed = _observation(world, route, time.monotonic())
    if not route.on_map(world.map_id) or observed.get("estimated_map_id", world.map_id) != world.map_id:
        return None
    return PassengerFrame(obj.guid, observed["estimated_position"], observed["estimated_heading"])


def passenger_fields(world):
    """Project a current passenger position without changing the last movement sample."""
    frame = passenger_frame(world)
    return frame.fields(world.transport_local) if frame else {}


def snapshot(world, routes, entry=None):
    now = time.monotonic()
    result = []
    for route in routes:
        if entry is not None and route.entry != entry:
            continue
        if entry is None and not route.on_map(world.map_id):
            continue
        observed = _observation(world, route, now)
        phase = observed.get("estimated_progress_ms")
        docks = []
        for dock in route.docks:
            node = dock.node
            item = {"node": node.index, "map_id": node.map_id, "anchor": node.position,
                    "dwell_seconds": node.delay, "arrival_ms": dock.arrival_ms,
                    "departure_ms": dock.departure_ms}
            if dock.station is not None:
                item["station"] = dock.station
                if route.entry == SPEAR_OF_DUROTAR and route.track:
                    if node.index == 15:
                        item.update(boarding_position=world_point(dock, DUROTAR_PIER),
                                    exit_position=world_point(dock, DUROTAR_PIER))
                    elif node.index == 119:
                        item.update(exit_method="flying_mount", returns_on_arrival=True)
                if route.entry == STOLEN_ZEPPELIN and route.display_id == 3031:
                    role = "boarding_position" if node.index == 1 else "exit_position"
                    item[role] = world_point(dock, WESTGUARD_PIER)
                if route.entry == SISTER_MERCY and route.display_id == 7570 and node.index == MERCY_ISLAND:
                    item.update(boarding_position=world_point(dock, MERCY_PIER), onboard_npcs=[CAPTAIN_ELLIS])
                if route.entry == HORDE_SUBMARINE and route.display_id == 9583 and node.index in HORDE_SUBMARINE_STOPS:
                    board, exit_point = HORDE_SUBMARINE_STOPS[node.index]
                    item.update(boarding_position=world_point(dock, board), exit_position=world_point(dock, exit_point))
            if phase is not None:
                remaining = dock.remaining_ms(phase, route.period_ms)
                eta = 0.0 if remaining else ((dock.arrival_ms - phase) % route.period_ms) / 1000
                item.update(estimated_eta_seconds=eta,
                            estimated_departure_seconds=remaining / 1000 if remaining else None)
            docks.append(item)
        row = {"entry": route.entry, "spawn_id": route.spawn_id, "name": route.name,
               "ship_name": route.ship_name, "period_ms": route.period_ms,
               "observation": observed, "docks": docks}
        if route.patrol_map is not None:
            row.update(continuous=True, map_id=route.patrol_map)
        ship = AIRSHIPS.get(route.entry)
        if ship and route.track and route.display_id == ship.model:
            row.update(boarding_method="flying_mount", onboard_npcs=[d.npc for d in ship.decks],
                       cruise_z=ship.cruise_z)
            if ship.faction:
                row["required_faction"] = ship.faction
        result.append(row)
    return result


def execute(world, args):
    if len(args) > 1 or args and (not args[0].isdecimal() or not int(args[0])):
        raise ValueError("usage: transports [ENTRY]")
    entry = int(args[0]) if args else None
    try:
        routes = world.client_catalog.transport_routes
    except (OSError, ValueError, KeyError, TypeError, struct.error):
        routes = ()
    if not routes:
        emit_data(world, "transport_state", {"status": "transport_data_unavailable", "file": FILENAME})
        return
    emit_data(world, "transport_state", {"status": "ok", "map_id": world.map_id,
                                        "routes": snapshot(world, routes, entry)})
