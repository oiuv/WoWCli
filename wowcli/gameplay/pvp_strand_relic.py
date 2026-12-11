"""Claim the Titan Relic and observe the outcome of the current Strand round."""

import struct
import time

from wowcli.gameplay import flight_route, pvp_objects, pvp_scoreboard, pvp_strand
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 60
_INTERACT_RANGE = 3.0
_CONFIRM_WAIT = 7.0
_OBJECT_SCALE = 0x007
_GAMEOBJECT_DISPLAY_ID = 0x00A
_EYE_HEIGHT = 1.55
_SURFACE_REACH = 5.0
_APPROACH_RANGE = 0.35


def _surface_access(world, target, collision, position):
    obj = world.play.objs.get(int(target["guid"]))
    if collision is None or obj is None:
        return False
    x, y, z = position
    eye = (x, y, z + _EYE_HEIGHT)
    center = target["position"]
    try:
        scale = struct.unpack("<f", struct.pack("<I", obj.u32(_OBJECT_SCALE)))[0]
        distance = collision.object_surface_hit(obj.u32(_GAMEOBJECT_DISPLAY_ID), center, obj.o, scale, eye, center)
        return (distance is not None and distance <= _SURFACE_REACH
                and collision.first_hit(world.map_id, eye, center) is None)
    except flight_route.COLLISION_ERRORS:
        return False


def _ground_approach(world, target, terrain, collision):
    if collision is None or terrain is None:
        return None
    x, y, z = target["position"]
    try:
        levels = terrain.height(world.map_id, x, y, all_levels=True)
    except (OSError, ValueError, RuntimeError):
        return None
    for level in sorted(levels, key=lambda level: abs(level - z)):
        if level < z and _surface_access(world, target, collision, (x, y, level)):
            return x, y, level
    return None


def _capture(world, timeout, terrain):
    if world.map_id != pvp_strand.MAP_ID:
        return {"status": "outside_strand"}

    play = world.play
    match = world.pvp_match
    deadline = time.monotonic() + timeout
    original_attacker = match.objective_icons.get("attacking_team")

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def blocked():
        return pvp_strand.round_block(world, original_attacker)

    if error := blocked():
        return {"status": error}
    baseline = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if error := blocked():
        return {"status": error}
    if baseline is None:
        return {"status": "scoreboard_unconfirmed"}

    details = {"team": baseline["team"]}
    if original_attacker is None:
        return dict(details, status="round_unconfirmed")
    if baseline["team"] != original_attacker:
        return dict(details, status="not_attacking_team")
    if match.objective_icons.get("ancient_gate") != "destroyed":
        return dict(details, status="relic_locked")

    def relic():
        return pvp_strand.visible_relic(world, match.objective_icons)

    play._wait(lambda: blocked() or relic() is not None, min(3, remaining()))
    if error := blocked():
        return dict(details, status=error)
    target = relic()
    if target is None:
        return dict(details, status="relic_unavailable")
    collision = flight_route.model_data(terrain) if terrain is not None else None
    if target["distance"] > _INTERACT_RANGE and not _surface_access(world, target, collision, world.pos):
        approach = _ground_approach(world, target, terrain, collision)
        destination = approach or target["position"]
        radius = _APPROACH_RANGE if approach is not None else _INTERACT_RANGE
        reached = play.walk_to(lambda: destination, radius, "pvp-relic", [],
                               timeout=remaining(), abort_fn=blocked, fail="return", require_path=True)
        if error := blocked():
            return dict(details, status=error)
        if reached != "ok":
            return dict(details, status="timed_out" if not remaining() else "relic_unreachable")

    target = relic()
    if target is None:
        return dict(details, status="relic_unreachable")
    if target["distance"] > _INTERACT_RANGE + 1:
        if not _surface_access(world, target, collision, world.pos):
            return dict(details, status="relic_unreachable")
        details["interaction_position"] = list(world.pos)
    if not remaining():
        return dict(details, status="timed_out")

    round_ends_at = match.world_states.get(pvp_strand.ROUND_END_FIELD, 0)
    # A timer expiry also changes sides or sends the final scoreboard.
    confirm_until = min(deadline, time.monotonic() + max(0, round_ends_at - time.time() - 1))
    details["relic_guid"] = target["guid"]
    world.gameobject_use(int(target["guid"]))

    def outcome():
        if error := pvp_objects.unavailable(world, pvp_strand.MAP_ID):
            return dict(details, status=error)
        if match.scoreboard and match.scoreboard["finished"]:
            winner = match.scoreboard["winner"]
            status = "captured" if winner == original_attacker and time.monotonic() < confirm_until else "capture_unconfirmed"
            return dict(details, status=status, outcome="match_finished", winner=winner)
        attacker = match.objective_icons.get("attacking_team")
        if attacker == pvp_strand.OTHER_TEAM[original_attacker]:
            status = "captured" if time.monotonic() < confirm_until else "capture_unconfirmed"
            return dict(details, status=status, outcome="sides_swapped", next_attacker=attacker)
        return None

    play._wait(outcome, min(_CONFIRM_WAIT, remaining()))
    return outcome() or dict(details, status="capture_unconfirmed")


def execute(world, args, terrain=None):
    if len(args) > 1 or (args and not args[0].startswith("timeout=")):
        raise ValueError("usage: pvp-relic [timeout=SECONDS]")
    timeout = int(args[0].partition("=")[2]) if args else DEFAULT_TIMEOUT
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")

    map_id = world.map_id
    emit_data(world, "pvp_relic_result", dict(_capture(world, timeout, terrain), map_id=map_id))
