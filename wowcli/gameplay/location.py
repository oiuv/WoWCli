"""Outdoor map coordinates for the active character and a guide's zone pin."""

import math
import struct
import time

from navpath import water
from wowcli.session import emit_data


COMMANDS = {"location", "map-zones", "map-point"}
USAGE = "usage: map-point ZONE_ID X,Y [map=ID]"
DATA_ERRORS = OSError, ValueError, struct.error


def _name(catalog, kind, key):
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
    return {"zone_id": chart["id"], "zone_name": _name(catalog, "area", chart["id"]),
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


def current(world):
    world.play.sync_driver_spline(time.time())
    map_id = world.map_id
    if world.pos is None or map_id is None or world.play.pending_worldport is not None:
        raise ValueError("wait for the character's map and position")
    x, y, _ = world.pos
    catalog = world.client_catalog
    area = _terrain(catalog, map_id, x, y)
    zone = world.zone_id
    source = "realm" if zone else None
    if not zone and area and area["parent_area_id"] is not None:
        zone = area["parent_area_id"] or area["id"]
        source = "terrain"
    result = {"map_id": map_id, "map_name": _name(catalog, "map", map_id), "position": world.pos,
              "zone_id": zone, "zone_name": _name(catalog, "area", zone), "zone_source": source,
              "terrain_area": area, "percent": None}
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
    choices = {m: chart for (z, m), chart in world.client_catalog.zone_maps.items() if z == zone}
    if not choices:
        raise ValueError("unknown map zone, use map-zones NAME_OR_ID")
    if map_id is None:
        map_id = next(iter(choices)) if len(choices) == 1 else world.map_id
    if map_id not in choices:
        raise ValueError("specify the physical map using " + " or ".join(f"map={m}" for m in sorted(choices)))
    return choices[map_id]


def point(world, args):
    if len(args) not in (2, 3) or not args[0].isdecimal():
        raise ValueError(USAGE)
    if len(args) == 3 and not (args[2].startswith("map=") and args[2][4:].isdecimal()):
        raise ValueError(USAGE)
    try:
        right, down = map(float, args[1].split(","))
    except ValueError:
        raise ValueError(USAGE) from None
    if not (0 <= right <= 100 and 0 <= down <= 100):
        raise ValueError("both zone percentages must be in 0..100")
    catalog = world.client_catalog
    chart = select_chart(world, int(args[0]), int(args[2][4:]) if len(args) == 3 else None)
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


def execute(world, verb, args):
    if verb == "location":
        if args:
            raise ValueError("usage: location")
        emit_data(world, "location", current(world))
    elif verb == "map-zones":
        emit_data(world, "map_zones", zones(world, args))
    else:
        emit_data(world, "map_point", point(world, args))
