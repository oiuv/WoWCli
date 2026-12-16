"""Observe Conflagrate and Incinerate as Destruction Ember builders."""

import math
import time

from wowcli.gameplay import auras, backdraft, brimstone, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


CONFLAGRATE, INCINERATE, IMMOLATE = 17962, 29722, 348
GLYPH_OF_CONFLAGRATE, GLYPH_ID = 56235, 273
SPELLS = {"conflagrate": CONFLAGRATE, "incinerate": INCINERATE}
EMBER_POWER, EMBER_SLOT = 14, 3
RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 6.0
USAGE = "usage: {verb} TARGET [preview=1] [timeout=SECONDS]"


def _charges(world):
    return next(iter(world.spell_charges.snapshot(spell=CONFLAGRATE)["charges"]), None)


def _variant(world, base):
    predicted = spell_override(world, base)
    if predicted is not None:
        return predicted
    if auras.active_self_aura(world, brimstone.SPELL) is not None:
        return {"spell_id": brimstone.VARIANTS[base], "override_aura_id": brimstone.SPELL}
    return None


def _slows(world, spell, hits, since):
    effects = []
    for guid in sorted(hits):
        aura = auras.observed_aura(world.play.combat.auras.get(int(guid), {}), spell, world.char_guid)
        if aura is not None and aura[1] >= since:
            effects.append({"target_guid": guid, "aura": auras.reported_aura(aura)})
    return effects


def _run(world, base, token, preview, timeout, unit_start, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"spell_id": base, "preview": preview, "request_sent": False}
    if (player is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if base not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    override = _variant(world, base)
    spell = override["spell_id"] if override is not None else base
    if spell not in (base, brimstone.VARIANTS[base]):
        return dict(result, status="unexpected_variant", override=override)
    result.update(spell_id=spell, mode="area" if spell != base else "target")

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
    bounds = spell_info.range_bounds(distance, player.combat_reach + target.combat_reach, 0, RANGE, target.entry)
    result.update(range=bounds, distance_yards=round(distance, 2))
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")

    conflagrate = base == CONFLAGRATE
    buff = backdraft.active(world)
    ember_slot = unit_start + 0x01A + EMBER_SLOT
    before = player.fields.get(ember_slot)
    cost = play.combat.spell_costs.estimate_action(world, base, unit_start, override)
    result.update(cost=cost, ember_units_before=before, backdraft_before=buff)
    if conflagrate:
        charges = _charges(world)
        layout = play.talent_layout
        glyph = auras.active_self_aura(world, GLYPH_OF_CONFLAGRATE) is not None
        if layout is not None and layout.active_group is not None:
            glyph = glyph or GLYPH_ID in layout.groups[layout.active_group].glyph_ids
        result.update(charges_before=charges, glyph_slow=glyph,
                      immolate_observed=any(row["spell_id"] == IMMOLATE and row["remaining_ms"] != 0
                                           for row in play.combat.snapshot(guid)["auras"]))
        if charges is not None and charges["available"] == 0:
            return dict(result, status="no_charges")
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(result, status="insufficient_power")
    cooldown = play.combat.blocking_cooldown(
        caster, spell_id=spell, catalog=world.client_catalog, include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    checkpoint = world.combat_log.sequence
    started = time.monotonic()
    deadline = started + timeout
    cast = world.casts.run(world, base, guid, timeout, check_cooldown=True, fallback_override=override)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != spell:
        return dict(result, status="unexpected_variant")

    hits = set(cast["hits"]) - {str(caster)}
    damage = {}
    settled = None

    def collect():
        nonlocal settled
        if not same_context():
            return True
        damage.update(world.combat_log.direct_spell_damage(caster, spell, hits, checkpoint))
        if not hits <= damage.keys():
            return False
        now = time.monotonic()
        settled = now if settled is None else settled
        return now - settled >= 0.25

    play._wait(collect, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    after = player.fields.get(ember_slot)
    buff_after = backdraft.active(world)
    power = cast.get("power_after")
    result.update(ember_units_after_cast=power["current"] if power and power["type"] == EMBER_POWER else None,
                  ember_units_observed=after, ember_net_units=after - before if before is not None and after is not None else None,
                  backdraft_after=buff_after, backdraft_net_charges=backdraft.charges(buff_after) - backdraft.charges(buff),
                  damage=list(damage.values()))
    if conflagrate:
        result.update(charges_after=_charges(world), slows=_slows(world, spell, hits, started))
    return dict(result, status="hit" if damage else "impact_unconfirmed" if hits else "target_not_hit")


def execute(world, verb, args, positional, options, unit_start, reaction_fields):
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE.format(verb=verb))
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError(f"{verb} timeout must be finite and positive")
    result = _run(world, SPELLS[verb], positional[0], "preview" in options, timeout, unit_start, reaction_fields)
    emit_data(world, verb, result)
