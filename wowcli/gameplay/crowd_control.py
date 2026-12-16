"""Confirm long single-target PvE control and watch its aura clear."""

import math
import time

from wowcli.gameplay import auras, spell_info, spell_requirements, targeting
from wowcli.session import emit_data


POLYMORPHS = (118, 28271, 28272, 61305, 61721, 61780, 126819)
HEX = 51514
SAP = 6770
BANISH = 710
SHACKLE_UNDEAD = 9484
BIND_ELEMENTAL = 76780
FEAR, GLYPH_OF_FEAR_AURA, GLYPH_OF_FEAR_ID = 5782, 56244, 277
FEAR_FLEE, FEAR_IN_PLACE = 118699, 130616
FEAR_EFFECTS = {FEAR_FLEE: "fleeing", FEAR_IN_PLACE: "trembling_in_place"}
# Base restrictions and hostile range from build 18414 client data.
SPELLS = {spell: ("Polymorph", 30, {1, 7, 8, 14}) for spell in POLYMORPHS}
SPELLS.update({
    HEX: ("Hex", 30, {1, 7}),
    SAP: ("Sap", 10, {1, 2, 3, 7}),
    BANISH: ("Banish", 30, {3, 4, 15}),
    SHACKLE_UNDEAD: ("Shackle Undead", 30, {6}),
    BIND_ELEMENTAL: ("Bind Elemental", 30, {4}),
    FEAR: ("Fear", 30, None),
})
DEFAULT_TIMEOUT = 6.0
USAGE = "usage: crowd-control GUID|@target [spell=ID] [preview=1] [timeout=SECONDS]"
STATE_USAGE = "usage: crowd-control-state GUID|@target [wait=SECONDS]"


def _control_auras(combat, guid):
    state = combat.snapshot(guid)
    rows = []
    for aura in state["auras"]:
        spell = aura["spell_id"]
        if spell in FEAR_EFFECTS:
            rows.append(dict(aura, name="Fear", fear_mode=FEAR_EFFECTS[spell]))
        elif spell in SPELLS and spell != FEAR:
            rows.append(dict(aura, name=SPELLS[spell][0]))
    return rows, state["aura_baseline_received"]


def _cast(world, unit, preview, timeout, combat_flag, *, requested_spell=None):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    guid = unit.guid
    result = {"target_guid": str(guid), "target_entry": unit.entry, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if not unit.attackable():
        return dict(result, status="invalid_target")
    if not unit.alive():
        return dict(result, status="target_dead")
    if requested_spell is not None:
        result.update(spell_id=requested_spell, spell_name=SPELLS[requested_spell][0])
    choices = SPELLS if requested_spell is None else (requested_spell,)
    learned = [spell for spell in choices if spell in play.known_spells]
    if not learned:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if learned == [SAP] and unit.unit_flags & combat_flag:
        return dict(result, status="target_in_combat", spell_id=SAP, spell_name=SPELLS[SAP][0])

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    template = world.quest_discovery.creature(world, unit.entry) or {}
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    if not unit.alive():
        return dict(result, status="target_dead")
    creature_type = template.get("type")
    result.update(target_name=template.get("name"), creature_type=creature_type)
    if not creature_type and len({SPELLS[spell][0] for spell in learned}) > 1:
        return dict(result, status="creature_type_unconfirmed", candidate_spell_ids=learned)
    spell = next((spell for spell in learned if not creature_type or SPELLS[spell][2] is None
                  or creature_type in SPELLS[spell][2]), None)
    if spell is None:
        return dict(result, status="invalid_creature_type", candidate_spell_ids=learned)
    name, maximum, _ = SPELLS[spell]
    result.update(spell_id=spell, spell_name=name)
    if spell == FEAR:
        glyph = True if auras.active_self_aura(world, GLYPH_OF_FEAR_AURA) is not None else None
        layout = play.talent_layout
        if glyph is None and layout is not None and layout.active_group is not None:
            glyph = GLYPH_OF_FEAR_ID in layout.groups[layout.active_group].glyph_ids
        mode = FEAR_EFFECTS[FEAR_IN_PLACE if glyph else FEAR_FLEE] if glyph is not None else None
        result.update(glyph_of_fear=glyph, expected_fear_mode=mode)
    if spell == SAP and unit.unit_flags & combat_flag:
        return dict(result, status="target_in_combat")
    form = spell_requirements.form_requirements(world, spell)
    if form["status"] == "unmet":
        return dict(result, status="stealth_required" if spell == SAP else "form_unmet", form=form)
    if preview and spell == SAP and form["status"] in ("unknown", "unavailable"):
        return dict(result, status="stealth_unconfirmed", form=form)
    position = unit.position()
    if position is None or world.pos is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0,
                                     {"min": 0.0, "max": maximum}, unit.entry)
    result.update(distance_yards=round(distance, 2), range=bounds)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    before_auras, baseline = _control_auras(play.combat, guid)
    result.update(previous_auras=before_auras, aura_baseline_received=baseline)
    if spell == BANISH and any(aura["spell_id"] == BANISH for aura in before_auras):
        return dict(result, status="already_banished")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    slots = play.combat.auras.get(guid, {})
    before = {aura["slot"]: slots[aura["slot"]][0] for aura in before_auras}
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    applied = None
    effect = cast["spell_id"]
    accepted = POLYMORPHS if effect in POLYMORPHS else (effect,)
    if effect == FEAR:
        accepted = FEAR_EFFECTS

    def observed():
        nonlocal applied
        if not same_session() or play.objs.get(guid) is not unit or not unit.alive():
            return True
        rows, _ = _control_auras(play.combat, guid)
        live = play.combat.auras.get(guid, {})
        applied = next((aura for aura in rows if aura["spell_id"] in accepted
                        and aura["caster_guid"] == str(caster)
                        and live[aura["slot"]][0] != before.get(aura["slot"])), None)
        return applied is not None

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    if not unit.alive():
        return dict(result, status="target_died")
    if applied is None:
        return dict(result, status="aura_unconfirmed")
    return dict(result, status="controlled", aura=applied)


def _state(world, unit, wait):
    play, map_id = world.play, world.map_id
    result = {"target_guid": str(unit.guid), "target_entry": unit.entry, "request_sent": False}

    def current():
        if world.map_id != map_id or world.play is not play:
            return dict(result, status="session_changed", auras=[])
        if play.objs.get(unit.guid) is not unit:
            return dict(result, status="target_left_view", auras=[])
        if not unit.alive():
            return dict(result, status="target_dead", auras=[])
        rows, baseline = _control_auras(play.combat, unit.guid)
        status = "controlled" if rows else "clear" if baseline else "not_observed"
        return dict(result, status=status, auras=rows, aura_baseline_received=baseline)

    initial = current()
    if wait is None or initial["status"] != "controlled":
        return initial
    play._wait(lambda: current()["status"] != "controlled", wait, step=0.05)
    result = current()
    if result["status"] in ("clear", "not_observed"):
        result["status"] = "ended"
    elif result["status"] == "controlled":
        result["status"] = "timed_out"
    return result


def _seconds(value):
    seconds = float(value)
    if not math.isfinite(seconds) or seconds <= 0:
        raise ValueError("expected finite positive seconds")
    return seconds


def execute(world, verb, args, positional, options, combat_flag):
    state = verb == "crowd-control-state"
    allowed = {"wait"} if state else {"spell", "preview", "timeout"}
    if len(positional) != 1 or len(args) != len(positional) + len(options) or set(options) - allowed:
        raise ValueError(STATE_USAGE if state else USAGE)
    if options.get("preview", "1") != "1":
        raise ValueError(USAGE)
    requested = options.get("spell")
    if requested is not None and (not requested.isdecimal() or int(requested) not in SPELLS):
        raise ValueError("spell=ID must identify a supported crowd-control spell")
    spell = int(requested) if requested is not None else None
    guid = targeting.resolve(world, positional[0])
    unit = world.play.objs.get(guid)
    if state:
        wait = _seconds(options["wait"]) if "wait" in options else None
        result = _state(world, unit, wait) if unit is not None and unit.kind == "unit" else {
            "status": "target_not_visible", "auras": [], "request_sent": False}
        emit_data(world, "crowd_control_state", result)
    else:
        timeout = _seconds(options.get("timeout", DEFAULT_TIMEOUT))
        preview = "preview" in options
        if unit is None or unit.kind != "unit":
            result = {"status": "target_not_visible", "preview": preview, "request_sent": False}
        else:
            result = _cast(world, unit, preview, timeout, combat_flag, requested_spell=spell)
        emit_data(world, "crowd_control_result", result)
