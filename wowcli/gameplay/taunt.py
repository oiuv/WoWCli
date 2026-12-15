"""Cast a learned single-target taunt and confirm the creature's new victim."""

import math
import time

from wowcli.gameplay import spell_info, spell_requirements, targeting
from wowcli.session import emit_data


SPELLS = {
    355: ("Taunt", 30),
    62124: ("Reckoning", 30),
    56222: ("Dark Command", 30),
    6795: ("Growl", 30),
    115546: ("Provoke", 40),
}
GROWL = 6795
BEAR_FORM = 5
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: taunt [TARGET_GUID|@target|@focus] [preview=1] [timeout=SECONDS]"


def learned_spell(play):
    return next((spell for spell in SPELLS if spell in play.known_spells), None)


def _run(world, token, preview, timeout, target_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    guid = targeting.resolve(world, token) if token is not None else me.u64(target_field)
    if not guid and token is None:
        return dict(result, status="no_target")
    unit = play.objs.get(guid)
    if unit is None:
        return dict(result, status="not_visible")
    result.update(target_guid=str(guid), target_entry=unit.entry)
    if unit.kind != "unit" or not unit.attackable():
        return dict(result, status="invalid_target")
    if not unit.alive():
        return dict(result, status="target_dead")
    spell = learned_spell(play)
    if spell is None:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    name, radius = SPELLS[spell]
    victim = unit.u64(target_field)
    result.update(spell_id=spell, spell_name=name, previous_victim_guid=str(victim) if victim else None)
    if victim == caster:
        return dict(result, status="already_targeting_you", current_victim_guid=str(caster))
    if spell == GROWL and me.shapeshift_form != BEAR_FORM:
        return dict(result, status="form_required", required_form={"id": BEAR_FORM, "name": "Bear Form"})
    position = unit.position()
    if world.pos is None or position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0,
                                     {"min": 0.0, "max": radius}, unit.entry)
    result.update(distance_yards=round(distance, 2), range=bounds)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    if preview:
        form = spell_requirements.form_requirements(world, spell)
        if form["status"] == "unmet":
            return dict(result, status="form_unmet", form=form)
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    def observed():
        return (not same_session() or play.objs.get(guid) is not unit
                or not unit.alive() or unit.u64(target_field) == caster)

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    if not unit.alive():
        return dict(result, status="target_died")
    current = unit.u64(target_field)
    result["current_victim_guid"] = str(current) if current else None
    if current != caster:
        return dict(result, status="victim_unconfirmed")
    return dict(result, status="switched" if victim else "engaged")


def execute(world, args, positional, options, target_field):
    if (len(positional) > 1 or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("taunt timeout must be finite and positive")
    token = positional[0] if positional else None
    emit_data(world, "taunt_result", _run(world, token, "preview" in options, timeout, target_field))
