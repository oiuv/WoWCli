"""Contest a named battleground objective using its native interaction."""

import math
import time

from wowcli.gameplay import pvp_bases, pvp_conquest, pvp_deepwind
from wowcli.session import emit_data


OPENING = 21651
DEFAULT_TIMEOUT = 55
CAPTURE_RANGE = 3.0
TARGET_APPEARANCE_WAIT = 3
CAPTURE_CAST_TIMEOUT = 12


def _capture_target(world, point):
    icons = world.pvp_match.objective_icons
    if world.map_id == pvp_deepwind.MAP_ID:
        targets = pvp_deepwind.visible_mines(world, icons)
    elif world.map_id == pvp_conquest.MAP_ID:
        targets = pvp_conquest.visible_banners(world, icons)
    else:
        targets = pvp_bases.visible_banners(world, icons)
    return next((row for row in targets if row["point"] == point), None)


def _player_score(world, remaining):
    if not world.pvp_match.refresh_scoreboard(world, min(5, remaining())):
        return None
    score = world.pvp_match.scoreboard
    if score["finished"]:
        return None
    return next((row for row in score["players"] if row["guid"] == str(world.char_guid)), None)


def _capture(world, point, timeout):
    play = world.play
    match = world.pvp_match
    starting_map = world.map_id
    mine = starting_map == pvp_deepwind.MAP_ID

    def unavailable():
        return (world.map_id != starting_map or play.is_dead() or play.vehicle
                or play.flight.airborne or world.on_transport)

    if unavailable():
        return {"status": "character_unavailable"}
    if match.scoreboard and match.scoreboard["finished"]:
        return {"status": "match_finished"}

    deadline = time.monotonic() + timeout

    def remaining():
        return max(0.0, deadline - time.monotonic())

    baseline = _player_score(world, remaining)
    if baseline is None:
        return {"status": "scoreboard_unconfirmed"}
    team = baseline["team"]
    state = match.objective_icons.get(point, "")
    if state.startswith(team + "_"):
        return {"status": "already_held", "state": state, "team": team}

    if starting_map == pvp_conquest.MAP_ID and pvp_conquest.banner_locked(point, match.objective_icons):
        return {"status": "banner_locked", "state": state, "team": team}

    def await_target():
        # The realm can publish the icon before the new banner appears.
        play._wait(lambda: unavailable() or _capture_target(world, point) is not None,
                   min(TARGET_APPEARANCE_WAIT, remaining()))
        return None if unavailable() else _capture_target(world, point)

    missing = "capture_point_unavailable" if mine else "banner_unavailable"
    unreachable = "capture_point_unreachable" if mine else "banner_unreachable"
    target = await_target()
    if unavailable():
        return {"status": "character_unavailable"}
    if target is None:
        return {"status": missing}
    if (target["state"] or "").startswith(team + "_"):
        return {"status": "already_held", "state": target["state"], "team": team}

    if play.walk_to(lambda: target["position"], CAPTURE_RANGE, "pvp-capture", [point],
                    timeout=remaining(), abort_fn=unavailable, fail="return", require_path=True) != "ok":
        return {"status": unreachable}

    target = await_target()
    if unavailable():
        return {"status": "character_unavailable"}
    if target is None:
        return {"status": missing if mine else unreachable}
    if math.dist(world.pos, target["position"]) > CAPTURE_RANGE + 1:
        return {"status": unreachable}
    before = target["state"]
    guid_field = "target_guid" if mine else "banner_guid"
    result = {"team": team, "previous_state": before, guid_field: target["guid"]}
    if (before or "").startswith(team + "_"):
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
    if unavailable():
        return dict(result, status="character_unavailable")

    contested, controlled = team + "_contested", team + "_controlled"
    confirmation_timeout = CAPTURE_CAST_TIMEOUT if mine else 5
    play._wait(lambda: unavailable() or match.objective_icons.get(point) in (contested, controlled),
               min(confirmation_timeout, remaining()))
    if unavailable():
        return dict(result, status="character_unavailable")
    state = match.objective_icons.get(point)
    if state not in (contested, controlled):
        return dict(result, status="objective_unconfirmed", state=state)

    score = _player_score(world, remaining)
    counter_prefix = "mines" if mine else "bases"
    for action in ("defended", "assaulted"):
        counter = f"{counter_prefix}_{action}"
        if score and score["objectives"].get(counter, 0) > baseline["objectives"].get(counter, 0):
            return dict(result, status=action, state=state)
    return dict(result, status="score_unconfirmed", state=state)


def execute(world, args):
    if not 1 <= len(args) <= 2 or (len(args) == 2 and not args[1].startswith("timeout=")):
        raise ValueError("usage: pvp-capture POINT [timeout=SECONDS]")
    point = args[0].lower().replace("-", "_")
    timeout = int(args[1].partition("=")[2]) if len(args) == 2 else DEFAULT_TIMEOUT
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    map_id = world.map_id
    if map_id == pvp_deepwind.MAP_ID:
        points = pvp_deepwind.MINE_POSITIONS
    elif map_id == pvp_conquest.MAP_ID:
        points = pvp_conquest.BANNER_ENTRIES
    else:
        points = pvp_bases.BANNER_POSITIONS.get(map_id)
    if points is None:
        result = {"status": "outside_capture_point_battleground"}
    elif point not in points:
        raise ValueError(f"unknown capture point {point}. Available points: {', '.join(points)}")
    else:
        result = _capture(world, point, timeout)
    emit_data(world, "pvp_capture_result", dict(result, point=point, map_id=map_id))
