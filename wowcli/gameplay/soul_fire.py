"""Confirm Soul Fire's active variant, impact, and Molten Core observation."""

import math
import time

from wowcli.gameplay import auras, metamorphosis, molten_core, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


SPELL, DEMON_SPELL = 6353, 104027
FURY_ENERGIZE = 104314
CAST_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: soul-fire TARGET [preview=1] [timeout=SECONDS]"


def _charges(aura):
    return aura["stacks_or_charges"] if aura is not None else 0


def _observe(world, guid, spell, checkpoint, deadline, same_context):
    caster, victim = str(world.char_guid), str(guid)
    damage = settled = None
    fury_events = []

    def collect():
        nonlocal damage, settled, checkpoint
        if not same_context():
            return True
        log = world.combat_log
        for row in log.events:
            if row["sequence"] <= checkpoint or row["source_guid"] != caster:
                continue
            if (row["type"] == "damage" and row["target_guid"] == victim
                    and row["spell_id"] == spell and row["method"] == "spell"):
                damage = damage or row
            elif (row["type"] == "energize" and row["target_guid"] == caster
                    and row["spell_id"] == FURY_ENERGIZE and row["power_type"] == metamorphosis.FURY_POWER):
                fury_events.append(row)
        checkpoint = log.sequence
        if damage is None:
            return False
        now = time.monotonic()
        settled = now if settled is None else settled
        # Molten Core and resource updates can arrive separately from the impact.
        return now - settled >= 0.25

    world.play._wait(collect, max(0.0, deadline - time.monotonic()), step=0.05)
    return damage, fury_events


def _run(world, token, preview, timeout, unit_start, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"preview": preview, "request_sent": False}
    if (player is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

    override = spell_override(world, SPELL)
    if (override is None and player.shapeshift_form == metamorphosis.FORM
            and auras.active_self_aura(world, metamorphosis.OVERRIDES) is not None):
        override = {"spell_id": DEMON_SPELL, "override_aura_id": metamorphosis.OVERRIDES}
    spell = override["spell_id"] if override else SPELL
    if spell not in (SPELL, DEMON_SPELL):
        return dict(result, status="unexpected_variant", spell_id=spell, override=override)
    result.update(spell_id=spell, mode="metamorphosis" if spell == DEMON_SPELL else "normal")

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
                                     CAST_RANGE, target.entry)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range", range=bounds, distance_yards=round(distance, 2))

    effect = molten_core.active(world)
    before = auras.reported_aura(effect) if effect is not None else None
    cost = play.combat.spell_costs.estimate_action(world, SPELL, unit_start, override)
    fury_slot = unit_start + 0x01A + metamorphosis.FURY_SLOT
    balance = player.fields.get(fury_slot)
    result.update(range=bounds, distance_yards=round(distance, 2), cost=cost, molten_core_before=before,
                  fury_before=balance if player.u32(unit_start + 0x020 + metamorphosis.FURY_SLOT) else None,
                  target_below_25_percent=target.health * 4 < target.max_health if target.max_health else None)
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

    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True, fallback_override=override)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != spell:
        return dict(result, status="unexpected_variant")

    hit = str(guid) in cast["hits"]
    damage, fury_events = _observe(world, guid, spell, checkpoint, deadline, same_context) if hit else (None, [])
    if not same_context():
        return dict(result, status="session_changed")
    current = molten_core.active(world)
    after = auras.reported_aura(current) if current is not None else None
    status = ("hit" if damage is not None else "impact_unconfirmed") if hit else "target_not_hit"
    return dict(result, status=status, damage=damage, molten_core_after=after,
                molten_core_net_stacks=_charges(after) - _charges(before),
                fury_gains_during_cast=fury_events,
                fury_observed_after=player.fields.get(fury_slot) if result["fury_before"] is not None else None)


def execute(world, args, positional, options, unit_start, reaction_fields):
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("soul-fire timeout must be finite and positive")
    result = _run(world, positional[0], "preview" in options, timeout, unit_start, reaction_fields)
    emit_data(world, "soul_fire", result)
