"""Wait for health between fights or before an automatic pull."""

import math
import os
import time
from decimal import Decimal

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


def _try_food(play):
    for entry in (117, 77272, 4540, 4541, 4542, 4544, 4601):
        item = play.find_item(entry)
        if item:
            play.w.use_item(*item[:3])
            return entry
    return None


def wait_for_health(play, full=0.95, max_s=None, *, manual=False):
    """Share the recovery loop between careful pulls and an explicit rest."""
    limit = max(30.0, play.rest_s * 2) if max_s is None else max_s
    start = time.monotonic()
    deadline = start + limit
    player = play.me()
    initial = player.health if player is not None else None
    food = None
    first = True
    while True:
        player = play.me()
        current = player.health if player is not None else None
        maximum = player.max_health if player is not None else None
        target = math.ceil(Decimal(str(full)) * maximum) if maximum else None
        remaining = deadline - time.monotonic()
        if player is None or not maximum:
            status = "unavailable"
        elif play.is_dead():
            status = "dead"
        elif (manual and play.in_combat()) or play.attackers():
            status = "in_combat"
        elif play.hit_recently():
            status = "recent_hit"
        elif current >= target:
            status = "ready" if first else "recovered"
        elif remaining <= 0:
            status = "timed_out"
        else:
            if first and os.environ.get("HEADLESS_EAT") == "1" and current * 10 < maximum * 7:
                food = _try_food(play)
            first = False
            # Reading packets also observes combat, death and changes in maximum health.
            play.w.pump(min(1.0, max(0.0, deadline - time.monotonic())))
            continue
        return {"status": status, "initial_health": initial, "health": current,
                "max_health": maximum, "resume_health": target, "full": full,
                "max_seconds": limit, "elapsed_seconds": round(time.monotonic() - start, 3),
                "food_requested": food}


def manual_rest(play, args, options):
    if len(args) != len(options) or set(options) - {"full", "max", "onlyif"}:
        raise ValueError("usage: rest [full=F] [max=SECONDS]")
    full = float(options.get("full", 0.95))
    if not 0 < full <= 1:
        raise ValueError("rest full= must be greater than 0 and at most 1")
    limit = float(options["max"]) if "max" in options else None
    if limit is not None and (not math.isfinite(limit) or limit < 0):
        raise ValueError("rest max= must be a finite non-negative number of seconds")
    return wait_for_health(play, full, limit, manual=True)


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
