"""Outdoor map coordinates for the active character and a guide's zone pin."""

import math
import struct
import time

from navpath import water
from wowcli.gameplay import ground_walk
from wowcli.packet import PacketGuid
from wowcli.session import ActionDeadlineExceeded, emit_data


PHASE_SHIFT = 0x02A2
COMMANDS = {"location", "map-zones", "map-point", "map-go"}
USAGE = "usage: map-point ZONE_ID X,Y [map=ID]"
GO_USAGE = "usage: map-go ZONE_ID X,Y [map=ID] [z=HEIGHT] [preview=1] [range=YARDS] [timeout=SECONDS]"
GO_TIMEOUT = 180.0
GO_PREVIEW_TIMEOUT = 12.0
DATA_ERRORS = OSError, ValueError, struct.error


def _phase_ids(reader):
    size = reader.read_u32()
    if size % 2 or size > reader.remaining():
        raise ValueError("invalid phase shift array size")
    return [reader.read_u16() for _ in range(size // 2)]


def receive_phase_shift(world, reader):
    """WorldSession::SendSetPhaseShift interleaves the GUID with array sizes in bytes."""
    guid = PacketGuid()
    guid.masks(reader, (0, 3, 1, 4, 6, 2, 7, 5))
    guid.seqs(reader, (4, 3, 2))
    phases = _phase_ids(reader)
    guid.seqs(reader, (0, 6))
    inactive = _phase_ids(reader)
    guid.seqs(reader, (1, 7))
    areas = _phase_ids(reader)
    swaps = _phase_ids(reader)
    guid.seqs(reader, (5,))
    flags = reader.read_u32()
    if reader.remaining():
        raise ValueError("unexpected phase shift data")
    if guid.value() == world.char_guid:
        world.phase_shift = {"character_guid": str(guid.value()), "phase_ids": phases,
                             "inactive_terrain_swaps": inactive, "world_map_area_ids": areas,
                             "terrain_swaps": swaps, "flags": flags}
        emit_data(world, "phase_shift", world.phase_shift)


def entry_name(catalog, kind, key):
    if key is not None:
        try:
            return (catalog.lookup(kind, key) or {}).get("name")
        except DATA_ERRORS:
            pass
    return None


def _terrain(catalog, map_id, x, y):
    try:
        area = water.area_at(catalog.directory, map_id, x, y)
    except DATA_ERRORS:
        return None
    if not area:
        return None
    try:
        record = catalog.lookup("area", area) or {}
    except DATA_ERRORS:
        record = {}
    return {"id": area, "name": record.get("name"), "parent_area_id": record.get("parent_area_id")}


def chart_summary(catalog, chart):
    return {"zone_id": chart["id"], "zone_name": entry_name(catalog, "area", chart["id"]),
            "map_id": chart["map_id"], "world_map_area_id": chart["world_map_area_id"]}


def zones(world, args):
    catalog = world.client_catalog
    search = " ".join(args).casefold()
    rows = []
    for (zone_id, map_id), chart in sorted(catalog.zone_maps.items()):
        if not search and map_id != world.map_id:
            continue
        row = chart_summary(catalog, chart)
        if search and str(zone_id) != search and search not in (row["zone_name"] or "").casefold():
            continue
        rows.append(row)
    return {"zones": rows}


def position_view(world):
    """Report an in-flight estimate without changing the movement position."""
    return {"position": world.pos, **world.play.taxi_position()}


def current(world):
    world.play.sync_driver_spline(time.time())
    map_id = world.map_id
    if world.pos is None or map_id is None or world.play.pending_worldport is not None:
        raise ValueError("wait for the character's map and position")
    view = position_view(world)
    x, y, _ = view["position"]
    catalog = world.client_catalog
    area = _terrain(catalog, map_id, x, y)
    zone = world.zone_id
    source = "realm" if zone else None
    if not zone and area and area["parent_area_id"] is not None:
        zone = area["parent_area_id"] or area["id"]
        source = "terrain"
    result = {"map_id": map_id, "map_name": entry_name(catalog, "map", map_id), **view,
              "zone_id": zone, "zone_name": entry_name(catalog, "area", zone), "zone_source": source,
              "terrain_area": area, "percent": None, "phase_shift": world.phase_shift}
    try:
        chart = catalog.zone_maps.get((zone, map_id))
    except DATA_ERRORS:
        chart = None
    if chart:
        result["world_map_area_id"] = chart["world_map_area_id"]
        # The chart's horizontal axis follows world Y. Its vertical axis follows world X.
        right = (y - chart["left"]) * 100 / (chart["right"] - chart["left"])
        down = (x - chart["top"]) * 100 / (chart["bottom"] - chart["top"])
        if 0 <= right <= 100 and 0 <= down <= 100:
            result["percent"] = [round(right, 4), round(down, 4)]
    return result


def select_chart(world, zone, map_id=None):
    try:
        charts = world.client_catalog.zone_maps
    except DATA_ERRORS as exc:
        raise ValueError(
            f"map charts unavailable ({exc}). Set WOWCLI_DATA to the parent of the extracted dbc directory."
        ) from None
    choices = {m: chart for (z, m), chart in charts.items() if z == zone}
    if not choices:
        raise ValueError("unknown map zone, use map-zones NAME_OR_ID")
    if map_id is None:
        map_id = next(iter(choices)) if len(choices) == 1 else world.map_id
    if map_id not in choices:
        raise ValueError("specify the physical map using " + " or ".join(f"map={m}" for m in sorted(choices)))
    return choices[map_id]


def _pin_arguments(args, usage, extra_options=()):
    if len(args) < 2 or not args[0].isdecimal():
        raise ValueError(usage)
    options = {}
    for token in args[2:]:
        key, sep, value = token.partition("=")
        if not sep or key not in ("map", *extra_options) or key in options:
            raise ValueError(usage)
        options[key] = value
    if "map" in options and not options["map"].isdecimal():
        raise ValueError(usage)
    try:
        right, down = map(float, args[1].split(","))
    except ValueError:
        raise ValueError(usage) from None
    if not (0 <= right <= 100 and 0 <= down <= 100):
        raise ValueError("both zone percentages must be in 0..100")
    return int(args[0]), right, down, options


def _point(world, zone, right, down, map_id):
    catalog = world.client_catalog
    chart = select_chart(world, zone, map_id)
    selected = chart["map_id"]
    x = chart["top"] + down * (chart["bottom"] - chart["top"]) / 100
    y = chart["left"] + right * (chart["right"] - chart["left"]) / 100
    if not math.isfinite(x) or not math.isfinite(y):
        raise ValueError("invalid world map bounds")
    try:
        z = water.ground_at(catalog.directory, selected, x, y)
    except DATA_ERRORS:
        z = None
    return dict(chart_summary(catalog, chart), percent=[right, down], world_xy=[x, y],
                terrain_z=z if z is not None and math.isfinite(z) else None,
                terrain_area=_terrain(catalog, selected, x, y))


def point(world, args):
    zone, right, down, options = _pin_arguments(args, USAGE)
    return _point(world, zone, right, down, int(options["map"]) if "map" in options else None)


def go(world, args):
    zone, right, down, options = _pin_arguments(args, GO_USAGE, ("z", "preview", "range", "timeout"))
    mode = options.get("preview", "0")
    if mode not in ("0", "1"):
        raise ValueError("expected preview=0 or preview=1")
    preview = mode == "1"
    height = float(options["z"]) if "z" in options else None
    radius = float(options.get("range", 3))
    timeout = float(options.get("timeout", GO_PREVIEW_TIMEOUT if preview else GO_TIMEOUT))
    if height is not None and not math.isfinite(height):
        raise ValueError("z must be a finite world elevation")
    if not math.isfinite(radius) or radius < 0:
        raise ValueError("range must be finite and nonnegative")
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")

    pin = _point(world, zone, right, down, int(options["map"]) if "map" in options else None)
    result = {"pin": pin, "preview": preview, "map_id": world.map_id, "position": world.pos}
    play = world.play
    if world.map_id is None or world.pos is None or play.pending_worldport is not None:
        return dict(result, status="position_unavailable")
    if pin["map_id"] != world.map_id:
        return dict(result, status="wrong_map")
    if play.on_taxi():
        return dict(result, status="on_taxi")
    if play.vehicle or play.flight.airborne or world.on_transport:
        return dict(result, status="ground_travel_required")
    if not preview and play.is_dead() and not play.is_ghost():
        return dict(result, status="character_dead")
    if height is None and pin["terrain_z"] is None:
        return dict(result, status="terrain_unavailable")

    goal = (*pin["world_xy"], pin["terrain_z"] if height is None else height)
    result["height_source"] = "terrain" if height is None else "specified"
    walk_options = {"range": radius, "preview": mode}
    try:
        with world.action_budget(timeout):
            travel = ground_walk.walk(world, goal, args, walk_options, timeout, min(30, timeout), verb="map-go")
    except ActionDeadlineExceeded:
        travel = {"status": "timeout", "destination": goal, "map_id": world.map_id, "position": world.pos}
    return {**result, **travel}


def execute(world, verb, args):
    if verb == "location":
        if args:
            raise ValueError("usage: location")
        emit_data(world, "location", current(world))
    elif verb == "map-zones":
        emit_data(world, "map_zones", zones(world, args))
    elif verb == "map-point":
        emit_data(world, "map_point", point(world, args))
    else:
        emit_data(world, "map_go", go(world, args))
