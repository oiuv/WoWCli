"""Bound low-health recovery before an automatic pull."""

import math
import time

from wowcli import session


def parse_limit(verb, args, options, careful):
    if "rest" not in options:
        return None
    if careful or "guid" in options or (verb == "collect" and "from" not in options):
        raise ValueError("rest= requires automatic target selection with kill or collect from= and careful=0")
    if sum(arg.startswith("rest=") for arg in args) != 1:
        raise ValueError("supply rest= only once")
    try:
        seconds = float(options["rest"])
    except ValueError:
        seconds = -1
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError("rest= must be a finite non-negative number of seconds")
    return seconds


def health(player):
    if player is None:
        return {}
    return {"health": player.health, "max_health": player.max_health,
            "resume_health": (player.max_health * 9 + 9) // 10}


def duration(play, override):
    player = play.me()
    if player is None or player.max_health <= 0 or player.health * 10 >= player.max_health * 6:
        return 0.0
    return play.rest_s if override is None else override


def recover(play, verb, entry, limit):
    # The outer action budget remains authoritative, including inside pump().
    deadline = time.monotonic() + limit
    session.emit_data(play.w, "combat_rest", {"verb": verb, "entry": entry,
                                             "max_seconds": limit, **health(play.me())})
    while not play.attackers() and not play.is_dead():
        player = play.me()
        remaining = deadline - time.monotonic()
        if remaining <= 0 or player is None or player.health * 10 >= player.max_health * 9:
            return
        play.w.pump(min(1.0, remaining))
