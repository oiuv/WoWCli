"""Confirm Chaos Bolt, including Backdraft, Havoc, and the Ember cost."""

import math
import time

from wowcli.gameplay import auras, havoc, reactions, spell_info, targeting
from wowcli.session import emit_data


SPELL = havoc.CHAOS_BOLT
BACKDRAFT, BACKDRAFT_CHAOS_BOLT_EFFECT = 117828, 1 << 2
BACKDRAFT_COST = 3
EMBER_POWER, EMBER_SLOT = 14, 3
RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 8.0
USAGE = "usage: chaos-bolt TARGET [preview=1] [timeout=SECONDS]"


def _backdraft(world):
    aura = auras.active_self_aura(world, BACKDRAFT)
    return auras.reported_aura(aura) if aura is not None else None


def _backdraft_charges(aura):
    return aura["stacks_or_charges"] if aura is not None else 0


def _can_use_backdraft(aura):
    return (aura is not None and aura["stacks_or_charges"] >= BACKDRAFT_COST
            and bool(aura["effect_mask"] & BACKDRAFT_CHAOS_BOLT_EFFECT))


def _run(world, token, preview, timeout, unit_start, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if (me is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())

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
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + target.combat_reach, 0, RANGE, target.entry)
    result.update(range=bounds, distance_yards=round(distance, 2))
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")

    backdraft = _backdraft(world)
    marks = havoc.state(world)
    cost = play.combat.spell_costs.estimate(world, SPELL, unit_start)
    result.update(cost=cost, backdraft_before=backdraft, backdraft_can_shorten=_can_use_backdraft(backdraft),
                  havoc_before=marks)
    if cost.get("status") == "estimated" and cost.get("sufficient") is False:
        return dict(result, status="insufficient_embers")
    cooldown = play.combat.blocking_cooldown(
        caster, spell_id=SPELL, catalog=world.client_catalog, include_spell_estimates=True)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if cast["spell_id"] != SPELL:
        return dict(result, status="unexpected_variant")

    hits = set(cast["hits"]) - {str(caster)}
    damage = {}
    complete_since = None

    def collect():
        nonlocal complete_since
        if not same_context():
            return True
        damage.update(world.combat_log.direct_spell_damage(caster, SPELL, hits, checkpoint))
        if not hits <= damage.keys():
            return False
        now = time.monotonic()
        complete_since = now if complete_since is None else complete_since
        # The charge update can trail the damage receipts.
        return now - complete_since >= 0.25

    if hits:
        play._wait(collect, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    power = cast.get("power_after")
    after = _backdraft(world)
    marks_after = havoc.state(world)
    ember_field = unit_start + 0x01A + EMBER_SLOT
    result.update(ember_units_after_cast=power["current"] if power and power["type"] == EMBER_POWER else None,
                  ember_units_observed=me.fields.get(ember_field),
                  backdraft_after=after, backdraft_net_charges=_backdraft_charges(after) - _backdraft_charges(backdraft),
                  havoc_after=marks_after, damage=list(damage.values()), primary_damage=damage.get(str(guid)))
    if str(guid) not in hits:
        return dict(result, status="target_not_hit")
    return dict(result, status="hit" if str(guid) in damage else "impact_unconfirmed")


def execute(world, args, positional, options, unit_start, reaction_fields):
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("chaos-bolt timeout must be finite and positive")
    result = _run(world, positional[0], "preview" in options, timeout, unit_start, reaction_fields)
    emit_data(world, "chaos_bolt", result)
