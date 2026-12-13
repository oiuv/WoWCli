"""Contest a named battleground objective using its native interaction."""

import math
import time

from wowcli.gameplay import pvp_alterac, pvp_bases, pvp_conquest, pvp_deepwind, pvp_eye, pvp_scoreboard, pvp_strand
from wowcli.session import emit_data


OPENING = 21651
DEFAULT_TIMEOUT = 55
APPROACH_TIMEOUT = 180
APPROACH_RANGE = 20.0
BATTLEGROUND_PREPARATION = 44521
CAPTURE_RANGE = 3.0
TARGET_APPEARANCE_WAIT = 3
CAPTURE_CAST_TIMEOUT = 12
_BANNER_MAPS = {
    pvp_alterac.MAP_ID: (pvp_alterac.BANNER_POSITIONS, pvp_alterac.visible_banners),
    pvp_conquest.MAP_ID: (pvp_conquest.BANNER_ENTRIES, pvp_conquest.visible_banners),
    pvp_strand.MAP_ID: (pvp_strand.BANNER_ENTRIES, pvp_strand.visible_banners),
}
_BANNER_LOCKS = {pvp_conquest.MAP_ID: pvp_conquest.banner_locked, pvp_strand.MAP_ID: pvp_strand.banner_locked}


def default_timeout(point, approach=False):
    if approach:
        return APPROACH_TIMEOUT
    name = point.lower().replace("-", "_")
    if name in pvp_alterac.MINES:
        return pvp_alterac.DEFAULT_MINE_TIMEOUT
    return pvp_eye.DEFAULT_CAPTURE_TIMEOUT if name in pvp_eye.POINT_POSITIONS else DEFAULT_TIMEOUT


def _capture_target(world, point):
    icons = world.pvp_match.objective_icons
    if world.map_id == pvp_deepwind.MAP_ID:
        targets = pvp_deepwind.visible_mines(world, icons)
    elif world.map_id in _BANNER_MAPS:
        targets = _BANNER_MAPS[world.map_id][1](world, icons)
    else:
        targets = pvp_bases.visible_banners(world, icons)
    return next((row for row in targets if row["point"] == point), None)


def _capture(world, point, timeout, approach=False):
    play = world.play
    match = world.pvp_match
    starting_map = world.map_id
    mine = starting_map == pvp_deepwind.MAP_ID

    strand = starting_map == pvp_strand.MAP_ID
    banner_locked = _BANNER_LOCKS.get(starting_map)
    attacker = match.objective_icons.get("attacking_team") if strand else None

    def availability_error():
        if (world.map_id != starting_map or play.is_dead() or play.vehicle
                or play.flight.airborne or world.on_transport):
            return "character_unavailable"
        if strand and match.objective_icons.get("attacking_team") != attacker:
            return "round_changed"
        return None

    if error := availability_error():
        return {"status": error}
    if match.scoreboard and match.scoreboard["finished"]:
        return {"status": "match_finished"}

    if approach:
        timer = match.estimated_start_countdown(starting_map)
        auras = play.combat.auras.get(world.char_guid, {})
        if timer or any(aura["spell_id"] == BATTLEGROUND_PREPARATION for _, aura in auras.values()):
            return {"status": "preparing", "remaining_ms": timer["remaining_ms"] if timer else None}

    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    baseline = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if baseline is None:
        return {"status": "scoreboard_unconfirmed"}
    team = baseline["team"]
    state = match.objective_icons.get(point, "")
    if error := availability_error():
        return {"status": error}
    if strand and attacker is None:
        return {"status": "round_unconfirmed", "state": state, "team": team}
    if strand and team != attacker:
        return {"status": "not_attacking_team", "state": state, "team": team}
    held_states = (team,) if strand else (team + "_contested", team + "_controlled")
    if state in held_states:
        return {"status": "already_held", "state": state, "team": team}
    if starting_map == pvp_eye.MAP_ID:
        return pvp_eye.capture(world, point, team, remaining, availability_error)
    if starting_map == pvp_alterac.MAP_ID and point in pvp_alterac.MINES:
        return pvp_alterac.capture_mine(world, point, team, remaining, availability_error)
    if state == "destroyed":
        return {"status": "objective_destroyed", "state": state, "team": team}
    if banner_locked and banner_locked(point, match.objective_icons):
        return {"status": "banner_locked", "state": state, "team": team}

    def claimed():
        return match.objective_icons.get(point) in held_states

    def stop_approach():
        return availability_error() or claimed() or (match.scoreboard and match.scoreboard["finished"])

    def after_approach():
        if error := availability_error():
            return {"status": error}
        if match.scoreboard and match.scoreboard["finished"]:
            return {"status": "match_finished"}
        if claimed():
            return {"status": "already_held", "state": match.objective_icons[point], "team": team}
        if not remaining():
            return {"status": "timed_out"}
        return None

    if approach and _capture_target(world, point) is None:
        anchor = pvp_bases.BANNER_POSITIONS[starting_map][point]
        if math.dist(world.pos, anchor) > APPROACH_RANGE:
            emit_data(world, "pvp_capture_approach", {"map_id": starting_map, "point": point,
                                                      "position": anchor, "team": team})
            walked = play.walk_to(lambda: anchor, APPROACH_RANGE, "pvp-capture", [point],
                                  timeout=remaining(), abort_fn=stop_approach, fail="return", require_path=True)
            if result := after_approach():
                return result
            if walked != "ok":
                return {"status": "banner_unreachable"}

    def await_target():
        # The realm can publish the icon before the new banner appears.
        play._wait(lambda: availability_error() or _capture_target(world, point) is not None,
                   min(TARGET_APPEARANCE_WAIT, remaining()))
        return None if availability_error() else _capture_target(world, point)

    missing = "capture_point_unavailable" if mine else "banner_unavailable"
    unreachable = "capture_point_unreachable" if mine else "banner_unreachable"
    target = await_target()
    if error := availability_error():
        return {"status": error}
    if approach and (result := after_approach()):
        return result
    if target is None:
        return {"status": missing}
    if target["state"] in held_states:
        return {"status": "already_held", "state": target["state"], "team": team}

    walked = play.walk_to(lambda: target["position"], CAPTURE_RANGE, "pvp-capture", [point],
                          timeout=remaining(), abort_fn=stop_approach if approach else availability_error,
                          fail="return", require_path=True)
    if approach and (result := after_approach()):
        return result
    if walked != "ok":
        return {"status": availability_error() or unreachable}

    target = await_target()
    if approach and (result := after_approach()):
        return result
    if error := availability_error():
        return {"status": error}
    if target is None:
        return {"status": missing if mine else unreachable}
    if math.dist(world.pos, target["position"]) > CAPTURE_RANGE + 1:
        return {"status": unreachable}
    before = target["state"]
    guid_field = "target_guid" if mine else "banner_guid"
    result = {"team": team, "previous_state": before, guid_field: target["guid"]}
    if before in held_states:
        return dict(result, status="already_held", state=before)
    if not remaining():
        return dict(result, status="timed_out")

    guid = int(target["guid"])
    if mine:
        world.spellclick(guid)
    else:
        cast = world.casts.run(world, OPENING, guid, min(CAPTURE_CAST_TIMEOUT, remaining()))
        if cast["status"] == "rejected":
            return dict(result, status="cast_rejected", reason=cast["reason"])
    if error := availability_error():
        return dict(result, status=error)

    confirmation_timeout = CAPTURE_CAST_TIMEOUT if mine else 5
    play._wait(lambda: availability_error() or match.objective_icons.get(point) in held_states,
               min(confirmation_timeout, remaining()))
    if error := availability_error():
        return dict(result, status=error)
    state = match.objective_icons.get(point)
    if state not in held_states:
        return dict(result, status="objective_unconfirmed", state=state)

    if strand:
        # This battleground reports graveyard ownership and has no personal capture counter.
        return dict(result, status="captured" if cast["status"] == "executed" else "cast_unconfirmed", state=state)

    score = pvp_scoreboard.refresh_player(world, min(5, remaining()))
    if mine:
        counter_prefix = "mines"
    elif starting_map == pvp_alterac.MAP_ID:
        counter_prefix = pvp_alterac.capture_counter(point)
    else:
        counter_prefix = "bases"
    for action in ("defended", "assaulted"):
        counter = f"{counter_prefix}_{action}"
        if score and score["objectives"].get(counter, 0) > baseline["objectives"].get(counter, 0):
            return dict(result, status=action, state=state)
    return dict(result, status="score_unconfirmed", state=state)


def execute(world, args):
    usage = "usage: pvp-capture POINT [approach=1] [timeout=SECONDS]"
    if not 1 <= len(args) <= 3:
        raise ValueError(usage)
    point = args[0].lower().replace("-", "_")
    approach = "approach=1" in args[1:]
    limits = [arg[8:] for arg in args[1:] if arg.startswith("timeout=")]
    if len(limits) > 1 or len(args) != 1 + int(approach) + len(limits):
        raise ValueError(usage)
    timeout = int(limits[0]) if limits else default_timeout(point, approach)
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    map_id = world.map_id
    if map_id == pvp_deepwind.MAP_ID:
        points = pvp_deepwind.MINE_POSITIONS
    elif map_id == pvp_eye.MAP_ID:
        points = pvp_eye.POINT_POSITIONS
    elif map_id == pvp_alterac.MAP_ID:
        points = (*pvp_alterac.BANNER_POSITIONS, *pvp_alterac.MINES)
    elif map_id in _BANNER_MAPS:
        points = _BANNER_MAPS[map_id][0]
    else:
        points = pvp_bases.BANNER_POSITIONS.get(map_id)
    if points is None:
        result = {"status": "outside_capture_point_battleground"}
    elif point not in points:
        raise ValueError(f"unknown capture point {point}. Available points: {', '.join(points)}")
    else:
        if approach and map_id not in pvp_bases.BANNER_POSITIONS:
            raise ValueError("approach=1 requires Arathi Basin or Battle for Gilneas")
        result = _capture(world, point, timeout, approach)
    emit_data(world, "pvp_capture_result", dict(result, point=point, map_id=map_id))
