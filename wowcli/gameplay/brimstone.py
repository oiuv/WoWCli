"""Toggle Fire and Brimstone and confirm its target-centered casts."""

import math
import time

from wowcli.gameplay import aura_cancel, auras, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL = 108683
VARIANTS = {348: 108686, 17962: 108685, 29722: 114654, 1490: 104225, 109466: 109468}
DAMAGE = {108685, 108686, 114654}
DEBUFFS = {108686, 104225, 109468}
EMBER_SLOT, EMBER_COST = 3, 10
CAST_RANGE, RADIUS = 40.0, 10.0
DEFAULT_TIMEOUT = 8.0
USAGE = ("usage: fire-and-brimstone status | fire-and-brimstone on|off [preview=1] [timeout=SECONDS] | "
         "fire-and-brimstone cast SPELL_ID TARGET [preview=1] [timeout=SECONDS]")


def spell_variant(world, base):
    override = spell_override(world, base)
    if override is None and base in VARIANTS and auras.active_self_aura(world, SPELL) is not None:
        override = {"spell_id": VARIANTS[base], "override_aura_id": SPELL}
    return override


def _state(world, fields):
    me = world.play.me()
    aura = auras.active_self_aura(world, SPELL)
    return {"active": aura is not None, "ember_units": me.fields.get(fields[0] + EMBER_SLOT),
            "max_ember_units": me.fields.get(fields[1] + EMBER_SLOT),
            "aura": auras.reported_aura(aura) if aura is not None else None}


def preview_candidates(world, center, relations):
    candidates = []
    for unit in world.play.objs.values():
        if unit.kind != "unit" or not unit.alive() or not unit.attackable():
            continue
        position = unit.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if distance <= RADIUS and relations.describe(unit)["from_you"]["reaction"] != "friendly":
            candidates.append({"guid": str(unit.guid), "entry": unit.entry, "distance_from_target": round(distance, 2)})
    return sorted(candidates, key=lambda row: (row["distance_from_target"], row["guid"]))


def _observe(world, cast, spell, since, started, deadline, same_session):
    play, caster = world.play, str(world.char_guid)
    hits = {guid for guid in cast["hits"] if guid != caster}
    damage, debuffs = {}, {}
    end_at = None

    def sample():
        nonlocal end_at
        if not same_session():
            return True
        if spell in DAMAGE:
            for row in world.combat_log.events:
                if (row["sequence"] > since and row["type"] == "damage" and row["method"] == "spell"
                        and row["spell_id"] == spell and row["source_guid"] == caster and row["target_guid"] in hits):
                    damage.setdefault(row["target_guid"], row)
        if spell in DEBUFFS:
            for guid in hits - debuffs.keys():
                slots = play.combat.auras.get(int(guid), {})
                aura = auras.observed_aura(slots, spell, world.char_guid)
                if aura is not None and aura[1] >= started:
                    debuffs[guid] = auras.reported_aura(aura)
        ready = ((spell not in DAMAGE or hits <= damage.keys())
                 and (spell not in DEBUFFS or hits <= debuffs.keys() | {
                     guid for guid, row in damage.items() if row["overkill"] > 0}))
        if not ready:
            return False
        now = time.monotonic()
        end_at = now if end_at is None else end_at
        # The aura toggle and resource updates can follow the spell reply.
        return now - end_at >= 0.25

    play._wait(sample, max(0.0, deadline - time.monotonic()), step=0.05)
    return list(damage.values()), [{"guid": guid, "aura": row} for guid, row in sorted(debuffs.items())]


def _cast_area(world, result, base, token, preview, timeout, fields, reaction_fields, same_session):
    play, caster = world.play, world.char_guid
    before = result["before"]
    effective = VARIANTS[base]
    result.update(requested_spell_id=base, expected_spell_id=effective,
                  radius_yards=RADIUS, expected_ember_cost=EMBER_COST)
    if not before["active"]:
        return dict(result, status="inactive")
    if base not in play.known_spells:
        return dict(result, status="spell_not_learned", missing_spell_id=base)
    if before["ember_units"] is not None and before["ember_units"] < EMBER_COST:
        return dict(result, status="insufficient_embers")
    override = spell_override(world, base)
    if override is not None and override["spell_id"] != effective:
        return dict(result, status="unexpected_override", override=override)

    target = play.objs.get(targeting.resolve(world, token))
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(target.guid), target_entry=target.entry)
    if target.kind != "unit" or not target.alive() or not target.attackable():
        return dict(result, status="invalid_target")
    relations = reactions.Reactions(world, reaction_fields)
    if relations.describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    center = target.position()
    if center is None or world.pos is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, center)
    reach = play.me().combat_reach + target.combat_reach
    bounds = spell_info.range_bounds(distance, reach, 0, {"min": 0.0, "max": CAST_RANGE}, target.entry)
    result.update(center=center, range=bounds, distance_yards=round(distance, 2))
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown" if cooldown else "ready", cooldown=cooldown,
                    candidates=preview_candidates(world, center, relations))

    since = world.combat_log.sequence
    started = time.monotonic()
    cast = world.casts.run(world, base, target.guid, timeout, check_cooldown=True,
                           fallback_override={"spell_id": effective, "override_aura_id": SPELL})
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != effective:
        return dict(result, status="replacement_unconfirmed", after=_state(world, fields))

    damage, debuffs = _observe(world, cast, effective, since, started, started + timeout, same_session)
    if not same_session():
        return dict(result, status="session_changed")
    after = _state(world, fields)
    hits = [guid for guid in cast["hits"] if guid != str(caster)]
    return dict(result, status="area_cast" if hits else "no_confirmed_hits", after=after,
                hit_guids=hits, damage=damage, debuffs=debuffs)


def _run(world, action, base, token, preview, timeout, writer, fields, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": action, "spell_id": SPELL, "preview": preview, "request_sent": False}
    if (play.me() is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is not None)

    before = _state(world, fields)
    result["before"] = before
    active = before["active"]
    if action == "status":
        return dict(result, status="active" if active else "inactive")
    if action == "off":
        if not active or preview:
            return dict(result, status="ready" if active else "already_off")

        def send(spell):
            world.send_packet(aura_cancel.CANCEL_AURA, aura_cancel.encode_request(writer, caster, spell))

        cancellation = aura_cancel.cancel(world, caster, str(SPELL), send, same_session, timeout=timeout)
        result.update(cancellation=cancellation, request_sent=cancellation["request_sent"])
        if not same_session():
            return dict(result, status="session_changed")
        return dict(result, status="disabled" if cancellation["status"] == "removed" else cancellation["status"],
                    after=_state(world, fields))

    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    if action == "cast":
        return _cast_area(world, result, base, token, preview, timeout, fields, reaction_fields, same_session)
    if active:
        return dict(result, status="already_on")
    if before["ember_units"] is not None and before["ember_units"] < EMBER_COST:
        return dict(result, status="insufficient_embers")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, None, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    play._wait(lambda: not same_session() or auras.active_self_aura(world, SPELL) is not None,
               max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    after = _state(world, fields)
    return dict(result, status="enabled" if after["active"] else "activation_unconfirmed", after=after)


def execute(world, args, positional, options, writer, fields, reaction_fields):
    if (not positional or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    action, *values = positional
    base, token = None, None
    if action == "cast" and len(values) == 2 and values[0].isdecimal() and int(values[0]) in VARIANTS:
        base, token = int(values[0]), values[1]
    elif action not in {"on", "off", "status"} or values or (action == "status" and options):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("fire-and-brimstone timeout must be finite and positive")
    result = _run(world, action, base, token, "preview" in options, timeout, writer, fields, reaction_fields)
    emit_data(world, "fire_and_brimstone", result)
