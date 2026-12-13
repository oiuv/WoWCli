"""Follow one visible party or raid member on foot for a bounded interval."""

import math
import time

from wowcli.gameplay import ground_walk
from wowcli.session import emit_data


def _member(world, guid):
    group = world.party.group
    if group:
        return next((row for row in group["members"] if row["guid"] == str(guid)), None)
    return None


def _position(world, guid, group_id, map_id):
    play = world.play
    if world.map_id != map_id or play.pending_worldport is not None:
        return None, "transfer"
    if not world.party.group or world.party.group["guid"] != group_id:
        return None, "group_changed"
    member = _member(world, guid)
    if not member:
        return None, "left_group"
    if not member["online"]:
        return None, "offline"
    if play.is_dead():
        return None, "dead"
    if play.in_combat():
        return None, "in_combat"
    if play.rooted:
        return None, "rooted"
    if play.vehicle or world.on_transport or play.on_taxi() or play.flight.airborne:
        return None, "not_on_foot"
    unit = play.objs.get(guid)
    position = unit.position() if unit and unit.kind == "player" else None
    if position is None:
        return None, "not_visible"
    if not unit.alive():
        return None, "member_dead"
    if unit.seated_transport is not None or unit.deck_attachment:
        return None, "member_on_transport"
    return position, None


def follow(world, args, member, radius, seconds):
    play = world.play
    guid = int(member["guid"])
    group_id, map_id = world.party.group["guid"], world.map_id
    start = time.monotonic()
    deadline = start + (seconds if seconds is not None else 30.0)
    info = {}
    walks = 0

    def locate():
        return _position(world, guid, group_id, map_id)

    def pathfinder(position, goal):
        return ground_walk.checked_route(play, position, goal, radius, info)

    while True:
        position, status = locate()
        if status:
            break
        close = ground_walk.within_range(world.pos, position, radius)
        remaining = deadline - time.monotonic()
        if close and seconds is None:
            status = "arrived"
            break
        if remaining <= 0:
            status = "followed" if close else "timeout"
            break
        if close:
            world.pump(min(0.25, remaining))
            continue

        walks += 1
        outcome = play.walk_to(lambda: locate()[0], radius, "follow-member", args,
                               timeout=remaining, stuck_s=10.0, repath=2.0, fail="return",
                               stop_on_transfer=True, require_path=True, allow_ground_links=False,
                               pathfinder=pathfinder)
        if outcome != "ok":
            position, status = locate()
            if status is None:
                status = "timeout" if outcome == "stuck" and time.monotonic() >= deadline else outcome
            break

    result = {"status": status, "member_guid": str(guid), "name": member["name"], "range": radius,
              "map_id": world.map_id, "position": world.pos, "member_position": position,
              "distance": round(math.dist(world.pos, position), 2) if position else None,
              "walks": walks, "elapsed_seconds": round(time.monotonic() - start, 2)}
    if status == "no_path":
        result.update(info)
    return result


def execute(world, args, positional, options):
    if len(positional) != 1 or set(options) - {"range", "seconds"}:
        raise ValueError("usage: follow-member NAME_OR_GUID [range=YARDS] [seconds=N]")
    radius = float(options.get("range", 4))
    seconds = float(options["seconds"]) if "seconds" in options else None
    if any(not math.isfinite(value) or value <= 0 for value in (radius, seconds) if value is not None):
        raise ValueError("range and seconds must be finite and positive")

    guid = world.resolve_target(positional[0])
    member = _member(world, guid)
    if guid == world.char_guid:
        result = {"status": "self"}
    elif not member:
        result = {"status": "not_member" if world.party.group else "not_grouped"}
    else:
        result = follow(world, args, member, radius, seconds)
    emit_data(world, "follow_member", result)
