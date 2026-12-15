"""Apply a paladin's Hand spell and verify the resulting aura."""

import math
import struct
import time

from wowcli.gameplay import damage_observation, salvation, spell_info, targeting
from wowcli.gameplay.divine_shield import FORBEARANCE
from wowcli.session import emit_data


PROTECTION = 1022
SACRIFICE = 6940
FREEDOM = 1044
SALVATION = 1038
PURITY = 114039
SACRIFICE_GLYPH = 1068
CLEMENCY_TALENT = 17593
SPELLS = {
    "protection": (PROTECTION, "Hand of Protection"),
    "sacrifice": (SACRIFICE, "Hand of Sacrifice"),
    "freedom": (FREEDOM, "Hand of Freedom"),
    "salvation": (SALVATION, "Hand of Salvation"),
    "purity": (PURITY, "Hand of Purity"),
}
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 5.0
USAGE = ("usage: paladin-hand protection|sacrifice|freedom|salvation|purity TARGET [preview=1] "
         "[timeout=SECONDS] [against=CREATURE_GUID|@target|@focus for salvation] "
         "[wait=SECONDS for purity]")


def _active(combat, guid):
    state = combat.snapshot(guid)
    return [aura for aura in state["auras"] if aura["remaining_ms"] != 0], state["aura_baseline_received"]


def _movement_impairments(combat, guid, effect_masks):
    active, baseline = _active(combat, guid)
    return {(aura["spell_id"], aura["caster_guid"], aura["slot"]): aura for aura in active
            if aura["flags"] & 0x10 and (
                aura["effect_mask"] & effect_masks.get(aura["spell_id"], 0)
                or any(effect["mechanic"] in ("root", "snare") for effect in aura.get("control_effects", ()))
            )}, baseline


def _sacrifice_mode(play):
    layout = play.talent_layout
    if layout is None or layout.active_group is None:
        return "unknown"
    equipped = layout.groups[layout.active_group].glyph_ids
    return "damage_reduction" if SACRIFICE_GLYPH in equipped else "damage_transfer"


def _charges(world, spell):
    book = getattr(world, "spell_charges", None)
    layout = world.play.talent_layout
    if book is None or layout is None or layout.active_group is None:
        return None
    rows = book.snapshot(spell=spell)["charges"]
    if not rows or rows[0]["consumed"] is None:
        return None
    row = rows[0]
    clemency = spell != PURITY and CLEMENCY_TALENT in layout.selected
    maximum = (row["base_max_charges"] or 1) + clemency
    return dict(row, max_charges=maximum, available=max(0, maximum - row["consumed"]))


def _from_caster(combat, guid, caster, spells):
    active, _ = _active(combat, guid)
    slots = combat.auras.get(guid, {})
    return {aura["spell_id"]: (slots[aura["slot"]][0], aura) for aura in active
            if aura["spell_id"] in spells and aura["caster_guid"] == str(caster)}


def _run(world, action, token, preview, timeout, *, against=None, target_field=None, wait=0):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    spell, name = SPELLS[action]
    result = {"preview": preview, "request_sent": False, "spell_id": spell, "spell_name": name}
    me = play.me()
    if (me is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if guid == caster:
        if spell == SACRIFICE:
            return dict(result, status="self_target")
        result["target_name"] = world.char_name
    else:
        group = world.party.group
        member = next((row for row in group["members"] if row["guid"] == str(guid)), None) if group else None
        if member is None:
            return dict(result, status="outside_group")
        result["target_name"] = member["name"]
        if not unit.alive():
            return dict(result, status="target_dead")
        position = unit.position()
        if world.pos is None or position is None:
            return dict(result, status="position_unavailable")
        distance = math.dist(world.pos, position)
        bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0, FRIENDLY_RANGE, unit.entry)
        result.update(distance_yards=round(distance, 2), range=bounds)
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")

    expected = (spell, FORBEARANCE) if spell == PROTECTION else (spell,)
    if spell == PROTECTION:
        active, baseline = _active(play.combat, guid)
        result["target_aura_baseline_received"] = baseline
        lockout = next((aura for aura in active if aura["spell_id"] == FORBEARANCE), None)
        if lockout:
            return dict(result, status="forbearance", forbearance=lockout)
    elif spell == SACRIFICE:
        result["sacrifice_mode"] = _sacrifice_mode(play)
    if spell == FREEDOM:
        try:
            effect_masks = world.client_catalog.movement_impairing_auras
            result["movement_spell_data_available"] = True
        except (OSError, ValueError, struct.error):
            effect_masks = {}
            result["movement_spell_data_available"] = False
        movement_before, baseline = _movement_impairments(play.combat, guid, effect_masks)
        result.update(movement_impairments_before=list(movement_before.values()),
                      target_aura_baseline_received=baseline)

    observation = None
    if against is not None:
        creature = salvation.resolve_creature(world, against, target_field)
        if creature is None:
            return dict(result, status="invalid_creature")
        observation = salvation.Observation(play, creature, guid, target_field)
        result["threat_observation"] = observation.before()

    charges = _charges(world, spell)
    if charges is not None:
        result["charges"] = charges
        if charges["available"] == 0 and charges["next_charge_remaining_ms"]:
            return dict(result, status="cooldown", cooldown={
                "spell_id": spell, "category": charges["category_id"],
                "remaining_ms": charges["next_charge_remaining_ms"], "source": "charges",
                "estimated": charges["source"] == "estimated",
            })

    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    before = _from_caster(play.combat, guid, caster, expected)
    started = time.monotonic()
    deadline = started + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if charges is not None:
        result["charges"] = _charges(world, spell)

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    applied = {}
    applied_stamps = {}
    removed = {}

    def observed():
        if not same_session() or play.objs.get(guid) is not unit:
            return True
        for key, (stamp, aura) in _from_caster(play.combat, guid, caster, expected).items():
            if key not in before or stamp != before[key][0]:
                applied[key] = aura
                applied_stamps[key] = stamp
        if len(applied) != len(expected):
            return False
        if spell != FREEDOM or not movement_before:
            return True
        current, baseline = _movement_impairments(play.combat, guid, effect_masks)
        if not baseline:
            return True
        elapsed_ms = (time.monotonic() - started) * 1000
        for key, aura in movement_before.items():
            if key not in current and (aura["remaining_ms"] is None or aura["remaining_ms"] > elapsed_ms):
                removed[key] = aura
        return not movement_before.keys() & current.keys()

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    result["auras"] = [applied[key] for key in expected if key in applied]
    if spell not in applied:
        return dict(result, status="aura_unconfirmed")
    if spell == SACRIFICE:
        amounts = applied[spell]["effect_amounts"]
        if len(amounts) >= 3:
            # The aura sends effect 0 as split damage and effect 2 as damage taken.
            result.update(damage_transfer_pct=amounts[0], damage_reduction_pct=max(0.0, -amounts[2]))
    if spell == FREEDOM:
        result.update(removed_movement_impairments=list(removed.values()),
                      effect_evidence="aura_removed_after_cast" if removed else None)
    if spell == PROTECTION and FORBEARANCE not in applied:
        return dict(result, status="forbearance_unconfirmed")
    if observation is not None:
        play._wait(lambda: not same_session() or observation.collect(),
                   max(0.0, deadline - time.monotonic()), step=0.05)
        if not same_session():
            return dict(result, status="session_changed")
        result["threat_observation"] = observation.result()
    if spell == PURITY and wait:
        result["damage_observation"] = damage_observation.observe_damage(
            world, same_session, unit, applied[spell]["slot"], applied_stamps[spell], wait)
        if not same_session():
            return dict(result, status="session_changed")
    return dict(result, status="applied")


def execute(world, args, positional, options, target_field):
    if (len(positional) != 2 or positional[0] not in SPELLS or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout", "against", "wait"} or options.get("preview", "1") != "1"
            or ("against" in options and (positional[0] != "salvation" or not options["against"]))
            or ("wait" in options and positional[0] != "purity")):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("paladin-hand timeout must be finite and positive")
    wait = float(options.get("wait", 0))
    if not math.isfinite(wait) or wait < 0:
        raise ValueError("paladin-hand wait must be finite and nonnegative")
    result = _run(world, *positional, "preview" in options, timeout, against=options.get("against"),
                  target_field=target_field, wait=wait)
    emit_data(world, "paladin_hand", result)
