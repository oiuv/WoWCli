"""Claim the Titan Relic and observe the outcome of the current Strand round."""

import time

from wowcli.gameplay import pvp_scoreboard, pvp_strand
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 60
_INTERACT_RANGE = 3.0
_CONFIRM_WAIT = 7.0


def _capture(world, timeout):
    if world.map_id != pvp_strand.MAP_ID:
        return {"status": "outside_strand"}

    play = world.play
    match = world.pvp_match
    deadline = time.monotonic() + timeout
    original_attacker = match.objective_icons.get("attacking_team")

    def remaining():
        return max(0.0, deadline - time.monotonic())

    def unavailable():
        if (world.map_id != pvp_strand.MAP_ID or world.pos is None or play.is_dead()
                or play.vehicle or play.flight.airborne or world.on_transport):
            return "character_unavailable"
        return None

    def blocked():
        if error := unavailable():
            return error
        if match.scoreboard and match.scoreboard["finished"]:
            return "match_finished"
        if match.objective_icons.get("attacking_team") != original_attacker:
            return "round_changed"
        if match.world_states.get(pvp_strand.TIMER_VISIBLE_FIELD) != 1:
            return "round_inactive"
        return None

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
    if target["distance"] > _INTERACT_RANGE:
        reached = play.walk_to(lambda: target["position"], _INTERACT_RANGE, "pvp-relic", [],
                               timeout=remaining(), abort_fn=blocked, fail="return", require_path=True)
        if error := blocked():
            return dict(details, status=error)
        if reached != "ok":
            return dict(details, status="timed_out" if not remaining() else "relic_unreachable")

    target = relic()
    if target is None or target["distance"] > _INTERACT_RANGE + 1:
        return dict(details, status="relic_unreachable")
    if not remaining():
        return dict(details, status="timed_out")

    round_ends_at = match.world_states.get(pvp_strand.ROUND_END_FIELD, 0)
    # A timer expiry also changes sides or sends the final scoreboard.
    confirm_until = min(deadline, time.monotonic() + max(0, round_ends_at - time.time() - 1))
    details["relic_guid"] = target["guid"]
    world.gameobject_use(int(target["guid"]))

    def outcome():
        if error := unavailable():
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


def execute(world, args):
    if len(args) > 1 or (args and not args[0].startswith("timeout=")):
        raise ValueError("usage: pvp-relic [timeout=SECONDS]")
    timeout = int(args[0].partition("=")[2]) if args else DEFAULT_TIMEOUT
    if timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")

    map_id = world.map_id
    emit_data(world, "pvp_relic_result", dict(_capture(world, timeout), map_id=map_id))
