"""Control Demonology's demon form and confirm Touch of Chaos."""

import math
import time

from wowcli.gameplay import aura_cancel, auras, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL, OVERRIDES, FORM = 103958, 103965, 22
SHADOW_BOLT, TOUCH_OF_CHAOS, CORRUPTION = 686, 103964, 146739
FEL_FLAME, VOID_RAY = 77799, 115422
FURY_SLOT, FURY_POWER, TOUCH_COST = 4, 15, 40
BASE_ACTIONS = {
    SHADOW_BOLT: "Shadow Bolt", 172: "Corruption", 105174: "Hand of Gul'dan",
    6353: "Soul Fire", 689: "Drain Life", 6229: "Twilight Ward", 1949: "Hellfire", FEL_FLAME: "Fel Flame",
}
DEFAULT_TIMEOUT = 6.0
USAGE = ("usage: metamorphosis status | metamorphosis enter|leave [preview=1] [timeout=SECONDS] | "
         "metamorphosis touch TARGET [preview=1] [timeout=SECONDS]")


def _form(world, player):
    aura = auras.active_self_aura(world, SPELL)
    overrides = auras.active_self_aura(world, OVERRIDES)
    form = player.shapeshift_form
    if form == FORM and aura is not None and overrides is not None:
        return "active", aura, overrides
    if form == FORM or aura is not None:
        return "transitioning", aura, overrides
    return ("other_form" if form or overrides is not None else "inactive"), aura, overrides


def _state(world, player, fields):
    state, aura, overrides = _form(world, player)
    learned = world.play.known_spells
    replaced = []
    if state == "active":
        for base, name in BASE_ACTIONS.items():
            if base in learned and (replacement := spell_override(world, base)):
                if replacement.get("override_aura_id") == OVERRIDES:
                    replaced.append(dict(replacement, base_spell_id=base, base_name=name))
    return {
        "form_state": state, "form_id": player.shapeshift_form,
        "fury": player.fields.get(fields[0] + FURY_SLOT),
        "max_fury": player.fields.get(fields[1] + FURY_SLOT),
        "aura": auras.reported_aura(aura) if aura is not None else None,
        "override_aura": auras.reported_aura(overrides) if overrides is not None else None,
        "replacements": replaced,
    }


def _extension(before, after):
    if before is None or after is None:
        return None
    start, current = before[2]["remaining_ms"], after[2]["remaining_ms"]
    if start is None or current is None:
        return None
    return max(0, round(current - start + (after[1] - before[1]) * 1000))


def _touch(world, result, player, fields, token, preview, timeout, reaction_fields, same_context):
    play, caster = world.play, world.char_guid
    before = result["before"]
    result.update(spell_id=TOUCH_OF_CHAOS, expected_fury_cost=TOUCH_COST)
    if before["form_state"] != "active":
        return dict(result, status="form_inactive")
    if SHADOW_BOLT not in play.known_spells:
        return dict(result, status="spell_not_learned", missing_spell_id=SHADOW_BOLT)
    if before["fury"] is not None and before["fury"] < TOUCH_COST:
        return dict(result, status="insufficient_fury")
    override = spell_override(world, SHADOW_BOLT)
    if override is not None and override["spell_id"] != TOUCH_OF_CHAOS:
        return dict(result, status="unexpected_override", override=override)

    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry)
    if target.kind != "unit" or not target.attackable() or not target.alive():
        return dict(result, status="invalid_target")
    if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = target.position()
    if position is None or world.pos is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, player.combat_reach + target.combat_reach, 0,
                                     {"min": 0.0, "max": 40.0}, target.entry)
    result.update(distance_yards=round(distance, 2), range=bounds)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")

    def corruption():
        aura = auras.observed_aura(play.combat.auras.get(guid, {}), CORRUPTION, caster)
        if aura is not None and auras.reported_aura(aura)["remaining_ms"] != 0:
            return aura
        return None

    initial = corruption()
    result["corruption_before"] = auras.reported_aura(initial) if initial is not None else None
    readiness = _readiness(world, result, TOUCH_OF_CHAOS)
    if preview or readiness["status"] != "ready":
        return readiness

    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SHADOW_BOLT, guid, timeout, check_cooldown=True,
                           fallback_override={"spell_id": TOUCH_OF_CHAOS, "override_aura_id": OVERRIDES})
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    power = cast.get("power_after")
    result["fury_after_cast"] = power["current"] if power and power["type"] == FURY_POWER else None
    if cast["spell_id"] != TOUCH_OF_CHAOS:
        return dict(result, status="unexpected_variant")
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit", after=_state(world, player, fields))

    damage = impact_at = None

    def observed():
        nonlocal damage, impact_at
        if not same_context():
            return True
        if damage is None:
            damage = next((row for row in world.combat_log.events
                           if row["sequence"] > checkpoint and row["type"] == "damage"
                           and row["spell_id"] == TOUCH_OF_CHAOS and row["method"] == "spell"
                           and row["source_guid"] == str(caster) and row["target_guid"] == str(guid)), None)
            if damage is None:
                return False
            impact_at = time.monotonic()
        # An aura update can trail the combat receipt; a capped aura may be unchanged.
        final = corruption()
        refreshed = auras.observed_change(initial, final) is not None
        return initial is None or refreshed or time.monotonic() - impact_at >= 0.25

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    final = corruption()
    return dict(result, status="hit" if damage is not None else "damage_unconfirmed",
                damage=damage, after=_state(world, player, fields),
                corruption_after=auras.reported_aura(final) if final is not None else None,
                corruption_extension_ms=_extension(initial, final))


def _readiness(world, result, spell):
    cooldown = world.play.combat.blocking_cooldown(
        world.char_guid, spell_id=spell, catalog=world.client_catalog, include_spell_estimates=True)
    return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")


def _run(world, action, token, preview, timeout, writer, fields, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"action": action, "preview": preview, "request_sent": False}
    if (player is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    before = _state(world, player, fields)
    result["before"] = before
    form = before["form_state"]
    if action == "status":
        return dict(result, status=form)
    if form in {"other_form", "transitioning"}:
        return dict(result, status=form)
    if action == "leave":
        if form == "inactive" or preview:
            return dict(result, status="already_inactive" if form == "inactive" else "ready")

        def send(spell):
            world.send_packet(aura_cancel.CANCEL_AURA, aura_cancel.encode_request(writer, caster, spell))

        deadline = time.monotonic() + timeout
        cancel = aura_cancel.cancel(world, caster, str(SPELL), send, same_context, timeout=timeout)
        result.update(cancellation=cancel, request_sent=cancel["request_sent"])
        if cancel["status"] == "removed":
            play._wait(lambda: not same_context() or _form(world, player)[0] == "inactive",
                       max(0.0, deadline - time.monotonic()), step=0.05)
        if not same_context():
            return dict(result, status="session_changed")
        after = _state(world, player, fields)
        if cancel["status"] != "removed":
            return dict(result, status=cancel["status"], after=after)
        return dict(result, status="left" if after["form_state"] == "inactive" else "form_unconfirmed", after=after)

    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    if action == "touch":
        return _touch(world, result, player, fields, token, preview, timeout, reaction_fields, same_context)
    if form == "active":
        return dict(result, status="already_active")
    readiness = _readiness(world, result, SPELL)
    if preview or readiness["status"] != "ready":
        return readiness

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, caster, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    play._wait(lambda: not same_context() or _form(world, player)[0] == "active",
               max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    after = _state(world, player, fields)
    return dict(result, status="entered" if after["form_state"] == "active" else "form_unconfirmed", after=after)


def execute(world, args, positional, options, writer, fields, reaction_fields):
    if (not positional or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    action, *values = positional
    if action == "touch":
        if len(values) != 1:
            raise ValueError(USAGE)
    elif action not in {"status", "enter", "leave"} or values or (action == "status" and options):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("metamorphosis timeout must be finite and positive")
    result = _run(world, action, values[0] if values else None, "preview" in options,
                  timeout, writer, fields, reaction_fields)
    emit_data(world, "metamorphosis", result)
