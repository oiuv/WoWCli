"""Contest a named capture point with the realm's Opening spell."""

import math
import time

from wowcli.gameplay import pvp_bases
from wowcli.session import emit_data


OPENING = 21651
DEFAULT_TIMEOUT = 55
BANNER_RANGE = 3.0
BANNER_RESPAWN_WAIT = 3


def _banner(world, point):
    icons = world.pvp_match.objective_icons
    return next((row for row in pvp_bases.visible_banners(world, icons) if row["point"] == point), None)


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

    def await_banner():
        # The realm publishes its icon before the new model spawns.
        play._wait(lambda: unavailable() or _banner(world, point) is not None,
                   min(BANNER_RESPAWN_WAIT, remaining()))
        return None if unavailable() else _banner(world, point)

    banner = await_banner()
    if unavailable():
        return {"status": "character_unavailable"}
    if banner is None:
        return {"status": "banner_unavailable"}
    if banner["state"].startswith(team + "_"):
        return {"status": "already_held", "state": banner["state"], "team": team}

    if play.walk_to(lambda: banner["position"], BANNER_RANGE, "pvp-capture", [point],
                    timeout=remaining(), abort_fn=unavailable, fail="return", require_path=True) != "ok":
        return {"status": "banner_unreachable"}

    banner = await_banner()
    if unavailable():
        return {"status": "character_unavailable"}
    if banner is None:
        return {"status": "banner_unavailable"}
    if math.dist(world.pos, banner["position"]) > BANNER_RANGE + 1:
        return {"status": "banner_unreachable"}
    before = banner["state"]
    result = {"team": team, "previous_state": before, "banner_guid": banner["guid"]}
    if before.startswith(team + "_"):
        return dict(result, status="already_held", state=before)
    if not remaining():
        return dict(result, status="timed_out")

    cast = world.casts.run(world, OPENING, int(banner["guid"]), min(12, remaining()))
    if cast["status"] == "rejected":
        return dict(result, status="cast_rejected", reason=cast["reason"])
    if unavailable():
        return dict(result, status="character_unavailable")

    contested, controlled = team + "_contested", team + "_controlled"
    play._wait(lambda: unavailable() or match.objective_icons.get(point) in (contested, controlled),
               min(5, remaining()))
    if unavailable():
        return dict(result, status="character_unavailable")
    state = match.objective_icons.get(point)
    if state not in (contested, controlled):
        return dict(result, status="objective_unconfirmed", state=state)

    score = _player_score(world, remaining)
    for action, counter in (("defended", "bases_defended"), ("assaulted", "bases_assaulted")):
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
    points = pvp_bases.BANNER_POSITIONS.get(map_id)
    if points is None:
        result = {"status": "outside_capture_point_battleground"}
    elif point not in points:
        raise ValueError(f"unknown capture point {point}. Available points: {', '.join(points)}")
    else:
        result = _capture(world, point, timeout)
    emit_data(world, "pvp_capture_result", dict(result, point=point, map_id=map_id))
