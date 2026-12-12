"""Read the active character's area flags and world map overlays."""

from wowcli.gameplay import location
from wowcli.session import emit_data


COMMANDS = {"area-info", "exploration"}
EXPLORED_WORDS = 200
USAGE = "usage: exploration [ZONE_ID] [missing=1] [map=ID] [chart=ID]"


def area_info(catalog, player, field, entry):
    area = catalog.lookup("area", entry)
    if not area:
        return None
    word, bit = divmod(area["exploration_bit"], 32)
    explored = bool(player.u32(field + word) & (1 << bit)) if word < EXPLORED_WORDS else None
    return {"area_id": entry, "name": area["name"], "map_id": area["map"],
            "parent_area_id": area["parent_area_id"], "area_level": area["area_level"],
            "explored": explored}


def _options(args):
    zone = map_id = chart_id = None
    missing = False
    for arg in args:
        if arg.isdecimal() and zone is None:
            zone = int(arg)
        elif arg == "missing=1" and not missing:
            missing = True
        elif arg.startswith("map=") and arg[4:].isdecimal() and map_id is None:
            map_id = int(arg[4:])
        elif arg.startswith("chart=") and arg[6:].isdecimal() and chart_id is None:
            chart_id = int(arg[6:])
        else:
            raise ValueError(USAGE)
    if zone is None and map_id is not None:
        raise ValueError(USAGE)
    return zone, map_id, chart_id, missing


def report(world, player, field, args):
    zone, map_id, chart_id, missing = _options(args)
    if zone is None:
        zone = location.current(world)["zone_id"]
        if not zone:
            raise ValueError("wait for the current zone or specify a zone ID")
        map_id = world.map_id
    catalog = world.client_catalog
    chart = location.select_chart(world, zone, map_id)
    choices = chart["chart_ids"]
    if chart_id is None:
        chart_id = chart["world_map_area_id"]
    if chart_id not in choices:
        raise ValueError("available charts: " + ", ".join(map(str, choices)))
    overlays = catalog.zone_overlays.get(chart_id, ())
    rows = []
    revealed = unknown = 0
    for overlay, entries in overlays:
        areas = []
        for entry in entries:
            info = area_info(catalog, player, field, entry)
            # Build 18414 references absent area 6374 in overlay 3336.
            if info is None:
                areas.append({"area_id": entry, "name": None, "explored": None})
                break
            areas.append({key: info[key] for key in ("area_id", "name", "explored")})
        states = [a["explored"] for a in areas]
        visible = any(states)
        if not visible and None in states:
            visible = None
        revealed += visible is True
        unknown += visible is None
        if not missing or visible is False:
            rows.append({"overlay_id": overlay, "revealed": visible, "areas": areas})
    return dict(location.chart_summary(catalog, chart), status="ok" if overlays else "no_overlays",
                world_map_area_id=chart_id, available_charts=choices, total=len(overlays),
                revealed=revealed, missing=len(overlays) - revealed - unknown,
                unknown=unknown, overlays=rows)


def execute(world, field, verb, args):
    player = world.play.me()
    if player is None:
        raise ValueError("wait for the character")
    if verb == "area-info":
        if len(args) != 1 or not args[0].isdecimal():
            raise ValueError("usage: area-info AREA_ID")
        result = area_info(world.client_catalog, player, field, int(args[0]))
        if result is None:
            raise ValueError(f"area {args[0]} is missing from AreaTable.dbc")
        emit_data(world, "area_info", result)
    else:
        emit_data(world, "exploration", report(world, player, field, args))
