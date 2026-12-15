"""Launch Frozen Orb and observe its first PvE impact."""

import math
import time

from wowcli.gameplay import auras, combat_log
from wowcli.session import emit_data


SPELL = 84714
DAMAGE = 84721
ENTRY = 45322
FINGERS = 44544
DEFAULT_TIMEOUT = 4.0
USAGE = "usage: frozen-orb [preview=1] [timeout=SECONDS] [wait=SECONDS] | frozen-orb status"


def _owned_orbs(world, owner_fields):
    return [unit for unit in world.play.objs.values()
            if unit.kind == "unit" and unit.entry == ENTRY and unit.alive()
            and combat_log.summon_owner(world.combat_log, unit, owner_fields, (SPELL,)) == world.char_guid]


def _orb(unit):
    return {"guid": str(unit.guid), "entry": unit.entry, "position": unit.position()}


def _fingers(data):
    return auras.reported_aura(data) if data is not None else None


def _hits(log, caster, checkpoint):
    return [event for event in log.events if event["sequence"] > checkpoint and event["type"] == "damage"
            and event["source_guid"] == caster and event["spell_id"] == DAMAGE]


def _run(world, status, preview, timeout, wait, owner_fields):
    play, guid, map_id, log = world.play, world.char_guid, world.map_id, world.combat_log

    def same_context():
        return (world.play is play and world.char_guid == guid and world.map_id == map_id
                and map_id is not None and play.pending_worldport is None and play.me() is not None)

    result = {"spell_id": SPELL, "preview": preview, "request_sent": False,
              "learned": SPELL in play.known_spells}
    if not same_context():
        return dict(result, status="unavailable")

    fingers_before = auras.active_self_aura(world, FINGERS)
    orbs = _owned_orbs(world, owner_fields)
    result.update(orbs=[_orb(unit) for unit in orbs], fingers_of_frost=_fingers(fingers_before))
    if status:
        return dict(result, status="observed")
    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != guid:
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    result["origin"] = {"map_id": map_id, "position": world.pos, "facing": world.orientation}
    cooldown = play.combat.blocking_cooldown(guid, spell_id=SPELL, catalog=world.client_catalog,
                                            include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    previous, checkpoint = {unit.guid for unit in orbs}, log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="context_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    first_seen = None

    def spawned():
        nonlocal first_seen
        if not same_context():
            return True
        new = next((unit for unit in _owned_orbs(world, owner_fields) if unit.guid not in previous), None)
        if new is not None:
            first_seen = _orb(new)
        return first_seen is not None

    play._wait(spawned, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="context_changed")

    if wait:
        impact_deadline = time.monotonic() + wait
        play._wait(lambda: not same_context() or bool(_hits(log, str(guid), checkpoint)), wait, step=0.1)
        if same_context():
            # Allow the impact's aura and the other targets in the first pulse to arrive.
            world.pump(min(0.25, max(0.0, impact_deadline - time.monotonic())))
    if not same_context():
        return dict(result, status="context_changed")

    fingers_after = auras.active_self_aura(world, FINGERS)
    hits = _hits(log, str(guid), checkpoint)
    return dict(result, status="launched" if first_seen is not None else "launch_unconfirmed",
                first_seen=first_seen, orbs=[_orb(unit) for unit in _owned_orbs(world, owner_fields)],
                impact="confirmed" if hits else "unconfirmed" if wait else "not_requested",
                damage_events=hits, targets_hit=len({event["target_guid"] for event in hits}),
                effective_damage=sum(event["effective_amount"] for event in hits),
                fingers_of_frost=_fingers(fingers_after),
                fingers_change=auras.observed_change(fingers_before, fingers_after))


def execute(world, args, positional, options, owner_fields):
    if (positional not in ([], ["status"]) or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or (positional and options) or ("wait" in options and "preview" in options)):
        raise ValueError(USAGE)
    timeout, wait = float(options.get("timeout", DEFAULT_TIMEOUT)), float(options.get("wait", 0))
    if not all(math.isfinite(value) for value in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError(USAGE)
    emit_data(world, "frozen_orb", _run(world, bool(positional), "preview" in options, timeout, wait, owner_fields))
