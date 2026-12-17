"""Walk to a reachable point of a server quest marker."""

import math

from navpath.nav import NavTimeout

from wowcli.gameplay import ground_walk


GO_USAGE = "usage: quest-go QUEST_ID [OBJECTIVE_INDEX] [preview=1] [z=HEIGHT] [timeout=SECONDS] [blob=ID]"
DEFAULT_TIMEOUT = 180.0
PREVIEW_TIMEOUT = 12.0
ARRIVAL_RANGE = 4.0


def arguments(args):
    positionals, options = [], {}
    for token in args:
        key, sep, value = token.partition("=")
        if not sep:
            positionals.append(token)
        elif key not in {"z", "timeout", "preview", "blob"} or key in options:
            raise ValueError(GO_USAGE)
        else:
            options[key] = value
    if not 1 <= len(positionals) <= 2:
        raise ValueError(GO_USAGE)
    quest = int(positionals[0])
    objective_index = int(positionals[1]) if len(positionals) == 2 else -1
    if not 0 < quest <= 0xFFFFFFFF:
        raise ValueError("quest ID is out of range")
    height = float(options["z"]) if "z" in options else None
    preview = options.get("preview", "0")
    timeout = float(options.get("timeout", PREVIEW_TIMEOUT if preview == "1" else DEFAULT_TIMEOUT))
    if (preview not in ("0", "1") or (height is not None and not math.isfinite(height))
            or not math.isfinite(timeout) or timeout <= 0):
        raise ValueError(GO_USAGE)
    blob = int(options["blob"]) if "blob" in options else None
    if blob is not None and not 0 <= blob <= 0xFFFFFFFF:
        raise ValueError(GO_USAGE)
    return quest, objective_index, height, timeout, preview == "1", blob


def marker_geometry(marker):
    points = list(dict.fromkeys(tuple(point) for point in marker["points"]))
    center = tuple(sum(axis) / len(points) for axis in zip(*points)) if points else None
    return center, points


def marker_regions(markers, map_id, objective_index):
    for marker in markers:
        if marker["map"] != map_id or marker["objective_index"] != objective_index:
            continue
        center, points = marker_geometry(marker)
        if center is not None:
            yield marker, center, points


def find_destination(world, navigation, regions, objective_index, height, start):

    def order(region):
        _, center, points = region
        # A polygon shows the objective area. A lone pin can be guidance along the way.
        point_only = objective_index >= 0 and len(points) < 3
        return point_only, math.dist(start[:2], center)

    for marker, center, points in sorted(regions, key=order):
        around_center = sorted(points, key=lambda point: math.dist(point, center))
        for x, y in dict.fromkeys([center, *around_center]):
            levels = navigation.height(world.map_id, x, y, all_levels=True)
            reference = start[2] if height is None else height
            for z in sorted(levels, key=lambda level: abs(level - reference)):
                if height is not None and abs(z - height) > ARRIVAL_RANGE:
                    continue
                target = x, y, z
                selection = {"destination": target, "marker_blob": marker["blob"],
                             "marker_floor": marker.get("floor"),
                             "point_source": "center" if (x, y) == center else "boundary"}
                if ground_walk.within_range(start, target, ARRIVAL_RANGE):
                    return dict(selection, status="in_range", path_length=0.0, waypoint_count=0, path_end=start,
                                partial=False, gap=math.dist(start, target))
                info = {}
                route, status = ground_walk.checked_route(world.play, start, target, ARRIVAL_RANGE, info)
                if status == "navigation_timeout":
                    raise NavTimeout("navigation timed out while checking quest marker candidates")
                if route:
                    return dict(selection, status="route_available", waypoint_count=len(route), **info)
    return None


def route_result(world, quest, objective_index, preview, **data):
    return {"quest": quest, "objective_index": objective_index, "preview": preview,
            "map_id": world.map_id, "position": world.pos, **data}


def walk(world, navigation, markers, quest, objective_index, height, timeout, preview=False):
    regions = list(marker_regions(markers, world.map_id, objective_index))
    if not regions:
        if preview:
            return route_result(world, quest, objective_index, preview, status="no_matching_marker",
                                marker_maps=sorted({marker["map"] for marker in markers
                                                    if marker["objective_index"] == objective_index and marker["points"]}))
        raise ValueError("no matching quest marker on the current map")
    selection = find_destination(world, navigation, regions, objective_index, height, world.pos)
    if selection is None:
        if preview:
            return route_result(world, quest, objective_index, preview, status="no_reachable_surface")
        raise ValueError("no reachable surface at the quest marker")
    if preview:
        return route_result(world, quest, objective_index, preview, **selection)

    target = selection["destination"]

    def pathfinder(start, goal):
        return ground_walk.checked_route(world.play, start, goal, ARRIVAL_RANGE, {})

    status = world.play.walk_to(
        lambda: target, ARRIVAL_RANGE, "quest-go", [str(quest), str(objective_index)],
        timeout=timeout, stuck_s=15.0, require_path=True, pathfinder=pathfinder, stop_on_transfer=True,
    )
    if status != "ok":
        raise ValueError(f"could not reach quest marker ({status})")
    selection["status"] = "arrived"
    return route_result(world, quest, objective_index, preview, **selection)
