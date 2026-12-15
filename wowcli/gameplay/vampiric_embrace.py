"""Read healing triggered by a Shadow Priest's Vampiric Embrace."""

import math

from wowcli.gameplay import auras, combat_log
from wowcli.session import emit_data


SPELL = 15286
HEAL = 15290
USAGE = ("usage: vampiric-embrace [preview=1] [timeout=SECONDS] | "
         "status [since=SEQUENCE] [wait=SECONDS]")


def _report(world, since, wait):
    play, log, caster, map_id = world.play, world.combat_log, world.char_guid, world.map_id
    result = {"action": "status", "spell_id": SPELL, "request_sent": False}
    if not caster or map_id is None or play.me() is None:
        return dict(result, status="unavailable")
    if since is not None and since > log.sequence:
        raise ValueError("since must be a combat-log sequence from the current session")
    earliest = log.events[0]["sequence"] - 1 if log.events else log.sequence
    sequence = earliest if since is None else since
    history_complete = sequence >= earliest
    result["since_sequence"] = sequence
    heals = []

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    def collect():
        nonlocal sequence, history_complete
        if not same_session():
            return True
        if log.events and log.events[0]["sequence"] > sequence + 1:
            history_complete = False
        heals.extend(row for row in log.events
                     if row["sequence"] > sequence and row["type"] == "heal"
                     and row["spell_id"] == HEAL and row["source_guid"] == str(caster))
        sequence = log.sequence
        return False

    collect()
    if wait:
        play._wait(collect, wait, step=0.05)
    if not same_session():
        return dict(result, status="session_changed")

    observed = auras.observed_aura(play.combat.auras.get(caster, {}), SPELL, caster)
    aura = auras.reported_aura(observed) if observed else None
    if aura and aura["remaining_ms"] == 0:
        aura = None
    return dict(result, status="observed", aura=aura, last_sequence=sequence,
                history_complete=history_complete, heals=heals, healing=combat_log.healing_totals(heals))


def observe(world, args, options):
    if len(args) != 1 + len(options) or options.keys() - {"since", "wait"}:
        raise ValueError(USAGE)
    since = options.get("since")
    if since is not None and not since.isdecimal():
        raise ValueError(USAGE)
    wait = float(options.get("wait", 0))
    if not math.isfinite(wait) or wait < 0:
        raise ValueError("wait must be finite and nonnegative")
    result = _report(world, int(since) if since is not None else None, wait)
    emit_data(world, "vampiric_embrace", result)
