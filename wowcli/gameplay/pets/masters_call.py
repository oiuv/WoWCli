"""Use a hunter's combat pet to free a friendly target from movement effects."""

import math
import struct
import time

from wowcli.gameplay import auras, spell_info, targeting
from wowcli.session import emit_data


SPELL = 53271
PET_AURA = 62305
TARGET_AURA = 54216
RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: masters-call [TARGET] [preview=1] [timeout=SECONDS]"


def _ranges(world, me, pet, target):
    positions = {me.guid: world.pos, pet.guid: pet.position()}
    if target.guid not in positions:
        positions[target.guid] = target.position()
    if any(value is None for value in positions.values()):
        return None
    pairs = {"hunter_to_pet": (me, pet), "hunter_to_target": (me, target), "pet_to_target": (pet, target)}
    checks = {}
    for name, (source, recipient) in pairs.items():
        distance = math.dist(positions[source.guid], positions[recipient.guid])
        bounds = spell_info.range_bounds(distance, source.combat_reach + recipient.combat_reach, 0,
                                         RANGE, recipient.entry)
        checks[name] = dict(bounds, distance_yards=round(distance, 2))
    return checks


def _run(world, token, preview, timeout, summon_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    pet_guid = me.u64(summon_field)
    if not pet_guid:
        return dict(result, status="no_pet")
    result["pet_guid"] = str(pet_guid)
    pet = play.objs.get(pet_guid)
    if pet is None or pet.kind != "unit":
        return dict(result, status="pet_not_visible")
    if not pet.alive():
        return dict(result, status="pet_dead")
    guid = targeting.resolve(world, token) if token is not None else caster
    target = play.objs.get(guid)
    if target is None or target.kind not in ("unit", "player"):
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if not target.alive():
        return dict(result, status="target_dead")

    ranges = _ranges(world, me, pet, target)
    if ranges is None:
        return dict(result, status="position_unavailable")
    result["ranges"] = ranges
    if any(row["status"] != "in_range" for row in ranges.values()):
        return dict(result, status="out_of_range")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                            include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)

    try:
        masks = world.client_catalog.movement_impairing_auras if world.client_catalog is not None else {}
    except (OSError, ValueError, struct.error):
        masks = {}
    recipients = {"pet": (pet, PET_AURA), "target": (target, TARGET_AURA)}
    before = {}
    result["recipients"] = rows = {}
    for key, (unit, spell) in recipients.items():
        effects, complete = auras.movement_impairments(play.combat, unit.guid, masks)
        before[key] = effects
        rows[key] = {"guid": str(unit.guid), "aura_spell_id": spell, "aura_baseline_received": complete,
                     "movement_impairments_before": list(effects.values())}
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    started = time.monotonic()
    deadline = started + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    def observed():
        if not same_session():
            return True
        for key, (unit, spell) in recipients.items():
            row = rows[key]
            if play.objs.get(unit.guid) is not unit:
                row.setdefault("status", "recipient_left_view")
                continue
            aura = auras.observed_aura(play.combat.auras.get(unit.guid, {}), spell, pet_guid)
            if aura is None or aura[1] < started:
                continue
            current, _ = auras.movement_impairments(play.combat, unit.guid, masks)
            old = before[key]
            elapsed = (time.monotonic() - started) * 1000
            removed = [effect for identity, effect in old.items() if identity not in current
                       and (effect["remaining_ms"] is None or effect["remaining_ms"] > elapsed)]
            row.update(status="applied", aura=auras.reported_aura(aura), removed_movement_impairments=removed)
        return all("status" in row for row in rows.values())

    if not observed():
        play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    observed()
    applied = sum(row.setdefault("status", "aura_unconfirmed") == "applied" for row in rows.values())
    return dict(result, status="applied" if applied == 2 else "partially_applied" if applied else "aura_unconfirmed")


def execute(world, args, positional, options, summon_field):
    if (len(positional) > 1 or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(USAGE)
    token = positional[0] if positional else None
    emit_data(world, "masters_call", _run(world, token, "preview" in options, timeout, summon_field))
