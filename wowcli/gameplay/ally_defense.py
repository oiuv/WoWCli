"""Cast targeted defensive spells and observe their effects."""

import math
import time

from wowcli.gameplay import (
    auras, cloak_of_shadows, damage_observation, dampen_harm, diffuse_magic, ice_block, incanters_ward, spell_info, spirit_shell,
    targeting, temporal_shield,
    vampiric_blood, vampiric_embrace,
)
from wowcli.gameplay.combat_state import VIGILANCE
from wowcli.gameplay.paladin_hand import FORBEARANCE
from wowcli.session import emit_data


GUARDIAN_SPIRIT = 47788
PAIN_SUPPRESSION = 33206
IRONBARK = 102342
ANTI_MAGIC_SHELL = 48707
DIVINE_PROTECTION, DIVINE_GLYPH, DIVINE_GLYPH_AURA = 498, 186, 54924
DIVINE_SHIELD = 642
EVASION, DIE_BY_THE_SWORD = 5277, 118038
EVASION_GLYPH, EVASION_GLYPH_AURA = 397, 56799
MELEE_DEFENSES = {EVASION: "DODGE", DIE_BY_THE_SWORD: "PARRY"}
SHELL_ENERGIZE = 49088
RUNIC_POWER = 6
MAGIC_SCHOOLS = 0x7E
SPELLS = {
    "guardian-spirit": GUARDIAN_SPIRIT,
    "pain-suppression": PAIN_SUPPRESSION,
    "ironbark": IRONBARK,
    "vigilance": VIGILANCE,
    "anti-magic-shell": ANTI_MAGIC_SHELL,
    "incanters-ward": incanters_ward.SPELL,
    "temporal-shield": temporal_shield.SPELL,
    "divine-protection": DIVINE_PROTECTION,
    "divine-shield": DIVINE_SHIELD,
    "ice-block": ice_block.SPELL,
    "evasion": EVASION,
    "cloak-of-shadows": cloak_of_shadows.SPELL,
    "diffuse-magic": diffuse_magic.SPELL,
    "dampen-harm": dampen_harm.SPELL,
    "die-by-the-sword": DIE_BY_THE_SWORD,
    "vampiric-blood": vampiric_blood.SPELL,
    "spirit-shell": spirit_shell.ACTIVATION,
    "vampiric-embrace": vampiric_embrace.SPELL,
}
ACTIVATIONS = {spirit_shell.ACTIVATION, vampiric_embrace.SPELL}
LOCKOUTS = {
    DIVINE_SHIELD: (FORBEARANCE, "forbearance"),
    ice_block.SPELL: (ice_block.HYPOTHERMIA, "hypothermia"),
}
SELF_CASTS = {ANTI_MAGIC_SHELL, DIVINE_PROTECTION, incanters_ward.SPELL, temporal_shield.SPELL,
              vampiric_blood.SPELL, cloak_of_shadows.SPELL, diffuse_magic.SPELL,
              dampen_harm.SPELL} | LOCKOUTS.keys() | ACTIVATIONS | MELEE_DEFENSES.keys()
RESCUE_HEAL = 48153
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: {} {} [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _observe_rescue(world, unit, applied, checkpoint, wait, context_status):
    guid = str(unit.guid)
    combat = world.play.combat
    log = world.combat_log
    heal = None
    ended = None
    remaining = auras.reported_aura(applied)["remaining_ms"]
    # Give the heal a short window to arrive after aura removal.
    if remaining is not None:
        wait = min(wait, remaining / 1000 + 0.5)

    def ready():
        nonlocal heal, ended
        if context_status():
            return True
        current = auras.observed_aura(combat.auras.get(unit.guid, {}), GUARDIAN_SPIRIT, applied[2]["caster_guid"])
        aura_ended = (current is None or current[:2] != applied[:2]
                      or auras.reported_aura(current)["remaining_ms"] == 0)
        for event in reversed(log.events):
            if event["sequence"] <= checkpoint:
                break
            if (event["type"] == "heal" and event["method"] == "spell" and event["spell_id"] == RESCUE_HEAL
                    and event["source_guid"] == guid and event["target_guid"] == guid):
                heal = event
                break
        if not aura_ended:
            return False
        if ended is None:
            ended = time.monotonic()
        return heal is not None or time.monotonic() - ended >= 0.5

    world.play._wait(ready, wait, step=0.05)
    status = context_status()
    if status:
        return {"status": status}
    if ended is not None and heal is not None:
        return {"status": "triggered", "heal": heal}
    return {"status": "aura_ended" if ended is not None else "unconfirmed"}


def _shell_report(world, guid, checkpoint, damage):
    runic = [event for event in world.combat_log.events
             if event["sequence"] > checkpoint and event["type"] == "energize"
             and event["spell_id"] == SHELL_ENERGIZE and event["power_type"] == RUNIC_POWER
             and event["source_guid"] == event["target_guid"] == str(guid)]
    hits = damage["direct"] + damage["periodic"]
    return {
        "magic_absorbed": sum(hit["absorbed"] for hit in hits if (hit["school_mask"] or 0) & MAGIC_SCHOOLS),
        "physical_absorbed": sum(hit["absorbed"] for hit in hits if hit["school_mask"] == 1),
        "runic_power": {"status": "observed" if runic else "unconfirmed",
                        "reported_amount": sum(event["amount"] for event in runic) if runic else None,
                        "events": runic},
    }


def _divine_preview(world):
    layout = world.play.talent_layout
    if auras.active_self_aura(world, DIVINE_GLYPH_AURA):
        glyph = True
    elif layout is not None and layout.active_group is not None:
        glyph = DIVINE_GLYPH in layout.groups[layout.active_group].glyph_ids
    else:
        glyph = None
    expected = None if glyph is None else {"magic": 20 if glyph else 40, "physical": 20 if glyph else 0}
    return {"glyph_active": glyph, "expected_reduction_pct": expected}


def _divine_reduction(aura):
    amounts = aura["effect_amounts"]
    result = {}
    for index, school in enumerate(("magic", "physical")):
        value = amounts[index] if index < len(amounts) and aura["effect_mask"] & (1 << index) else None
        result[school] = abs(value) if value is not None and math.isfinite(value) and value <= 0 else None
    return result


def _melee_defense_preview(world, spell):
    result = {"avoidance": MELEE_DEFENSES[spell], "expected_avoidance_bonus_pct": 100}
    if spell == DIE_BY_THE_SWORD:
        return dict(result, expected_damage_reduction_pct=20, base_duration_ms=8000)
    layout = world.play.talent_layout
    if auras.active_self_aura(world, EVASION_GLYPH_AURA) is not None:
        glyph = True
    elif layout is not None and layout.active_group is not None:
        glyph = EVASION_GLYPH in layout.groups[layout.active_group].glyph_ids
    else:
        glyph = None
    return dict(result, glyph_active=glyph, base_duration_ms=10000,
                expected_duration_ms=10000 + 5000 * glyph if glyph is not None else None)


def _melee_defense_amounts(aura, spell):
    mask, amounts = aura["effect_mask"], aura["effect_amounts"]
    observed_bonus = amounts[0] if amounts and mask & 1 else None
    output = {"observed_avoidance_bonus_pct": observed_bonus}
    if spell == DIE_BY_THE_SWORD:
        output["observed_damage_reduction_pct"] = -amounts[1] if len(amounts) > 1 and mask & 2 else None
    return output


def _cast(world, spell, token, preview, timeout, wait):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"spell_id": spell, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or world.pos is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    position = world.pos if guid == caster else unit.position()
    if position is None:
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if guid == caster and spell == VIGILANCE:
        return dict(result, status="self_target")
    if guid == caster:
        result["target_name"] = world.char_name
    else:
        group = world.party.group
        member = next((row for row in group["members"] if row["guid"] == str(guid)), None) if group else None
        if member is None:
            return dict(result, status="outside_group")
        result["target_name"] = member["name"]
    if not unit.alive():
        return dict(result, status="target_dead")

    if spell not in SELF_CASTS:
        reach = me.combat_reach + unit.combat_reach
        bounds = spell_info.range_bounds(math.dist(world.pos, position), reach, 0, FRIENDLY_RANGE, spell)
        result["range"] = bounds
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
    if spell == vampiric_blood.SPELL:
        result.update(glyph_active=vampiric_blood.glyph_active(play), health_before=vampiric_blood.health(unit))
    if spell == DIVINE_PROTECTION:
        result.update(_divine_preview(world))
    if spell == cloak_of_shadows.SPELL:
        result.update(cloak_of_shadows.preview(world))
    if spell == diffuse_magic.SPELL:
        result.update(diffuse_magic.BASE_EFFECTS)
    if spell == dampen_harm.SPELL:
        result.update(dampen_harm.preview(unit))
    if spell in MELEE_DEFENSES:
        result.update(_melee_defense_preview(world, spell))
    if spell == temporal_shield.SPELL:
        result.update(temporal_shield.BASE_EFFECTS)
    lockout_rule = LOCKOUTS.get(spell)
    if spell == ice_block.SPELL:
        result["glyph_active"] = ice_block.glyph_active(world)
    if lockout_rule:
        lockout_spell, lockout_key = lockout_rule
        lockout = next((aura for aura in play.combat.snapshot(guid)["auras"]
                        if aura["spell_id"] == lockout_spell and aura["remaining_ms"] != 0), None)
        if lockout is not None:
            return dict(result, status=lockout_key, **{lockout_key: lockout})
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def current_aura():
        return auras.observed_aura(play.combat.auras.get(guid, {}), spell, caster)

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    def context_status():
        if not same_session():
            return "session_changed"
        if play.objs.get(guid) is not unit:
            return "target_left_view"
        return None

    before = current_aura()
    diffuse = diffuse_magic.AuraTransfer(play, guid) if spell == diffuse_magic.SPELL else None
    cloak = spell == cloak_of_shadows.SPELL
    harmful_before = damage_observation.harmful_auras(play, guid) if lockout_rule or cloak else {}
    brief_before = auras.active_self_aura(world, cloak_of_shadows.BRIEF_IMMUNITY) if cloak else None
    glyph_before = auras.active_self_aura(world, ice_block.GLYPH_IMMUNITY) if spell == ice_block.SPELL else None
    ward_bonus_before = (auras.active_self_aura(world, incanters_ward.DAMAGE_BONUS)
                         if spell == incanters_ward.SPELL and wait else None)
    ripples_before = (auras.active_self_aura(world, temporal_shield.RIPPLES)
                      if spell == temporal_shield.SPELL and wait else None)
    checkpoint = world.combat_log.sequence
    started = time.monotonic()
    deadline = started + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if status := context_status():
        return dict(result, status=status)
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    applied = confirmed_lockout = None

    def aura_arrived():
        nonlocal applied, confirmed_lockout
        if context_status():
            return True
        current = current_aura()
        if auras.observed_change(before, current) is not None:
            applied = current
        if lockout_rule and applied is not None:
            confirmed_lockout = auras.active_self_aura(world, lockout_spell)
        return applied is not None and (not lockout_rule or confirmed_lockout is not None)

    seen = play._wait(aura_arrived, max(0.0, deadline - time.monotonic()), step=0.05)
    if status := context_status():
        return dict(result, status=status)
    if applied is None:
        return dict(result, status="aura_unconfirmed")
    result.update(status="applied", aura=auras.reported_aura(applied))
    if cloak:
        return cloak_of_shadows.confirm(world, result, unit, applied, brief_before, harmful_before,
                                        started, deadline, checkpoint, wait, context_status)
    if lockout_rule:
        result["harmful_auras_removed"] = damage_observation.removed_auras(play, guid, harmful_before, started)
        if not seen:
            return dict(result, status=f"{lockout_key}_unconfirmed", **{lockout_key: None})
        result[lockout_key] = auras.reported_aura(confirmed_lockout)
        if wait:
            immunity = damage_observation.observe_immunity(world, unit, applied, checkpoint, wait, context_status)
            result["immunity_observation"] = immunity
            if spell == ice_block.SPELL and immunity["end_reason"] == "aura_ended":
                result["glyph_followup"] = ice_block.followup(world, result["glyph_active"], glyph_before,
                                                              context_status)
        return result
    if spell == incanters_ward.SPELL:
        result.update(incanters_ward.ward_fields(result["aura"]))
        if wait:
            result["ward_observation"] = incanters_ward.observe(world, applied, ward_bonus_before, checkpoint,
                                                               wait, context_status)
        return result
    if spell == temporal_shield.SPELL:
        if wait:
            result["temporal_observation"] = temporal_shield.observe(world, applied, ripples_before, checkpoint,
                                                                    wait, context_status)
        return result
    if spell == dampen_harm.SPELL:
        result["charges"] = result["aura"]["stacks_or_charges"]
        if wait:
            result["observation"] = dampen_harm.observe(world, applied, checkpoint, wait, context_status)
        return result
    if diffuse is not None:
        result.update(diffuse.confirm(result["aura"], started, deadline, context_status))
        if status := context_status():
            return dict(result, status=status)
    if spell == DIVINE_PROTECTION:
        result["reduction_pct"] = _divine_reduction(result["aura"])
    if spell in MELEE_DEFENSES:
        result.update(_melee_defense_amounts(result["aura"], spell))
    if spell == vampiric_embrace.SPELL:
        result["combat_log_checkpoint"] = checkpoint
    elif spell == vampiric_blood.SPELL:
        result["blood_observation"] = vampiric_blood.observe(
            world, unit, applied, result["health_before"], deadline, wait, context_status)
    elif wait and spell == GUARDIAN_SPIRIT:
        result["rescue"] = _observe_rescue(world, unit, applied, checkpoint, wait, context_status)
    elif wait:
        slot, stamp, _ = applied
        damage = damage_observation.observe_damage(world, same_session, unit, slot, stamp, wait)
        result["damage_observation"] = damage
        if spell in MELEE_DEFENSES:
            result["avoided_swings"] = [hit for hit in damage["direct"] if hit["method"] == "melee"
                                        and hit.get("melee_outcome") == MELEE_DEFENSES[spell]]
        if spell == ANTI_MAGIC_SHELL and same_session():
            result["shell_observation"] = _shell_report(world, guid, checkpoint, damage)
    return result


def execute(world, verb, args, positional, options):
    spell = SPELLS[verb]
    if spell == dampen_harm.SPELL and args == ["status"]:
        emit_data(world, "dampen_harm", dampen_harm.status(world))
        return
    if spell == temporal_shield.SPELL and args == ["status"]:
        temporal_shield.execute_status(world)
        return
    if spell == incanters_ward.SPELL and args == ["status"]:
        incanters_ward.execute_status(world)
        return
    if spell == ice_block.SPELL and args == ["cancel"]:
        emit_data(world, "ice_block", ice_block.cancel(world))
        return
    if spell == vampiric_embrace.SPELL and positional == ["status"]:
        vampiric_embrace.observe(world, args, options)
        return
    self_cast = spell in SELF_CASTS
    allowed = {"preview", "timeout"} if spell in ACTIVATIONS else {"preview", "timeout", "wait"}
    if (len(positional) != (0 if self_cast else 1) or len(args) != len(positional) + len(options)
            or set(options) - allowed or options.get("preview", "1") != "1"):
        if spell == vampiric_embrace.SPELL:
            raise ValueError(vampiric_embrace.USAGE)
        if spell == temporal_shield.SPELL:
            raise ValueError(temporal_shield.USAGE)
        if spell == incanters_ward.SPELL:
            raise ValueError(incanters_ward.USAGE)
        if spell == ice_block.SPELL:
            raise ValueError(ice_block.USAGE)
        if spell == dampen_harm.SPELL:
            raise ValueError(dampen_harm.USAGE)
        if spell == spirit_shell.ACTIVATION:
            raise ValueError("usage: spirit-shell [preview=1] [timeout=SECONDS]")
        if self_cast:
            raise ValueError(f"usage: {verb} [preview=1] [timeout=SECONDS] [wait=SECONDS]")
        target = "NAME_OR_GUID|@party1" if spell == VIGILANCE else "NAME_OR_GUID|@party1|self"
        raise ValueError(USAGE.format(verb, target))
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not math.isfinite(timeout) or timeout <= 0 or not math.isfinite(wait) or wait < 0:
        raise ValueError(f"{verb} requires a finite positive timeout and a finite nonnegative wait")
    token = "self" if self_cast else positional[0]
    result = _cast(world, spell, token, "preview" in options, timeout, wait)
    emit_data(world, verb.replace("-", "_"), result)
