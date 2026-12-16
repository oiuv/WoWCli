"""Cast Shadow Bolt and observe its damage, Fury, and Wild Imps."""

import math
import time

from wowcli.gameplay import auras, metamorphosis, reactions, spell_info, targeting, wild_imps
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL = metamorphosis.SHADOW_BOLT
GLYPH_SPELL = 112092
DAMAGE_SPELLS = {SPELL: {SPELL}, GLYPH_SPELL: {GLYPH_SPELL, 114328, 114329}}
FURY_ENERGIZE, DEMONIC_CALLING = 104314, 114925
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: shadow-bolt TARGET [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _damage_event(row, caster, target, spell):
    return (row["type"] == "damage" and row["method"] == "spell"
            and row["source_guid"] == caster and row["target_guid"] == target
            and row["spell_id"] in DAMAGE_SPELLS[spell])


def _calling(world):
    active = auras.active_self_aura(world, DEMONIC_CALLING)
    return auras.reported_aura(active) if active is not None else None


def _observe(world, observation, guid, spell, target_hit, deadline, wait, same_context):
    caster, target = str(world.char_guid), str(guid)
    expected = DAMAGE_SPELLS[spell]
    damage, fury = [], []
    seen = set()
    observed_at = None if target_hit else time.monotonic()

    def collect():
        nonlocal observed_at
        if not same_context():
            return True
        for row in observation.sample():
            if _damage_event(row, caster, target, spell):
                damage.append(row)
                seen.add(row["spell_id"])
            elif (row["type"] == "energize" and row["source_guid"] == caster and row["target_guid"] == caster
                  and row["spell_id"] == FURY_ENERGIZE and row["power_type"] == metamorphosis.FURY_POWER):
                fury.append(row)
        now = time.monotonic()
        if observed_at is None:
            unit = world.play.objs.get(guid)
            if expected <= seen or (damage and (unit is None or not unit.alive())):
                observed_at = now
        # Allow the aura, summon and resource observations to follow the impact.
        return observed_at is not None and now - observed_at >= max(0.25, wait)

    world.play._wait(collect, max(0.0, deadline - time.monotonic()), step=0.05)
    return damage, fury


def _run(world, token, preview, timeout, wait, unit_start, owner_fields, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (player is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    override = spell_override(world, SPELL)
    if (player.shapeshift_form == metamorphosis.FORM
            or (override and override["spell_id"] == metamorphosis.TOUCH_OF_CHAOS)):
        return dict(result, status="replacement_available", replacement_spell_id=metamorphosis.TOUCH_OF_CHAOS,
                    command="metamorphosis touch")
    if override is None and GLYPH_SPELL in play.known_spells:
        override = {"spell_id": GLYPH_SPELL, "override_source": "class"}
    spell = override["spell_id"] if override else SPELL
    if spell not in DAMAGE_SPELLS:
        return dict(result, status="unexpected_variant", override=override)
    result.update(spell_id=spell, expected_damage_events=len(DAMAGE_SPELLS[spell]))
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    guid = targeting.resolve(world, token)
    target = play.objs.get(guid)
    if target is None:
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=target.entry)
    if target.kind != "unit" or not target.alive() or not target.attackable():
        return dict(result, status="invalid_target")
    if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, player.combat_reach + target.combat_reach, 0,
                                     {"min": 0.0, "max": 40.0}, target.entry)
    result.update(range=bounds, distance_yards=round(distance, 2))
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")

    fury_slot = unit_start + 0x01A + metamorphosis.FURY_SLOT
    max_fury = player.fields.get(unit_start + 0x020 + metamorphosis.FURY_SLOT)
    cost = play.combat.spell_costs.estimate_action(world, SPELL, unit_start, override)
    result.update(cost=cost, demonic_calling_before=_calling(world),
                  fury_before=player.fields.get(fury_slot, 0) if max_fury else None)
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(result, status="insufficient_power")
    cooldown = play.combat.blocking_cooldown(
        caster, spell_id=spell, catalog=world.client_catalog, include_spell_estimates=True)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    observation = wild_imps.Observation(world, owner_fields)
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True, fallback_override=override)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != spell:
        return dict(result, status="unexpected_variant")

    target_hit = str(guid) in cast["hits"]
    damage, fury = _observe(world, observation, guid, spell, target_hit, deadline, wait, same_context)
    if not same_context():
        return dict(result, status="session_changed")
    status = "hit" if damage else "impact_unconfirmed" if target_hit else "target_not_hit"
    return dict(result, status=status, damage=damage, fury_gains_observed=fury,
                fury_observed_after=player.fields.get(fury_slot, 0) if max_fury else None,
                demonic_calling_after=_calling(world), observed_imps=observation.count, **observation.report())


def execute(world, args, positional, options, unit_start, owner_fields, reaction_fields):
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"
            or ("preview" in options and "wait" in options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", 0))
    if not all(math.isfinite(value) for value in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError("shadow-bolt requires a positive timeout and a nonnegative wait")
    result = _run(world, positional[0], "preview" in options, timeout, wait, unit_start, owner_fields, reaction_fields)
    emit_data(world, "shadow_bolt", result)
