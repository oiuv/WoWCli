"""Save real world positions and reuse the ordinary travel commands."""

import shlex

from wowcli.gameplay import location, play_notes
from wowcli.session import emit_data


COMMAND = "place"
USAGE = "usage: place list | save NAME [replace=1] | show NAME | go NAME [confirm=1] | delete NAME"


def _position(world):
    if world.on_transport or world.play.on_taxi() or world.play.vehicle or world.play.flight.airborne:
        raise ValueError("land or dismount from the transport before saving a place")
    view = location.current(world)
    return {key: view[key] for key in ("map_id", "map_name", "zone_id", "zone_name", "position")}


def execute(world, cli, line, dispatch):
    args = shlex.split(line)[1:]
    if args == ["list"]:
        saved = play_notes.access(world, cli, COMMAND, "list")
        emit_data(world, "place", {"status": "ok", "places": [
            dict(row["slots"], name=row["name"]) for row in saved["profiles"]]})
        return
    if not 2 <= len(args) <= 3 or args[0] not in {"save", "show", "go", "delete"}:
        raise ValueError(USAGE)
    action, name, *options = args
    if (not name.strip() or len(name) > 48 or not name.isprintable()
            or options and not (action == "save" and options == ["replace=1"]
                                or action == "go" and options == ["confirm=1"])):
        raise ValueError(USAGE)
    saved = play_notes.access(world, cli, COMMAND, "show" if action == "go" else action, name,
                              _position(world) if action == "save" else None, replace=bool(options))
    result = {key: value for key, value in saved.items() if key != "slots"}
    result.update(saved.get("slots", {}))
    if action != "go" or saved["status"] != "ok":
        emit_data(world, "place", result)
        return
    map_id = result["map_id"]
    if map_id == world.map_id and (world.on_transport or world.play.vehicle or world.play.flight.airborne):
        raise ValueError("land or leave the vehicle or transport before following a saved ground route")
    point = ",".join(str(value) for value in result["position"])
    if map_id == world.map_id:
        command = f"goto-path {point} map={map_id}" + ("" if options else " preview=1")
    else:
        command = f'{"travel-to" if options else "travel-route"} {map_id} {point}'
    emit_data(world, "place", dict(result, status="route_requested", command=command, preview=not options))
    dispatch(command)
