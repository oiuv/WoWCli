"""Use Demonology's shared Hand of Gul'dan and Chaos Wave charges."""

import math
import time

from wowcli.gameplay import auras, casting, metamorphosis, reactions, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


HAND, GLYPH_HAND, CHAOS_WAVE = 105174, 123194, 124916
HAND_DAMAGE, GLYPH_DAMAGE, SHADOWFLAME, WAVE_DAMAGE_AND_SLOW = 86040, 123197, 47960, 124915
IMPACT_SPELLS = {HAND: HAND_DAMAGE, GLYPH_HAND: GLYPH_DAMAGE, CHAOS_WAVE: WAVE_DAMAGE_AND_SLOW}
MOLTEN_CORE = (122355, 140074)
FURY_COST = 80
RADIUS = 6.0
CAST_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 6.0
USAGE = ("usage: hand-of-guldan status | hand-of-guldan TARGET|at=X,Y,Z "
         "[preview=1] [timeout=SECONDS]")


def _variant(world, player):
    override = spell_override(world, HAND)
    if override is not None:
        return override["spell_id"], override
    if (player.shapeshift_form == metamorphosis.FORM
            and auras.active_self_aura(world, metamorphosis.OVERRIDES) is not None):
        return CHAOS_WAVE, {"spell_id": CHAOS_WAVE, "override_aura_id": metamorphosis.OVERRIDES}
    if GLYPH_HAND in world.play.known_spells:
        return GLYPH_HAND, {"spell_id": GLYPH_HAND, "override_source": "class"}
    return HAND, None


def _charges(world):
    return next(iter(world.spell_charges.snapshot(spell=HAND)["charges"]), None)


def _candidates(world, center, relations):
    rows = []
    for unit in world.play.objs.values():
        if unit.kind != "unit" or not unit.attackable() or not unit.alive():
            continue
        position = unit.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if distance <= RADIUS and relations.describe(unit)["from_you"]["reaction"] != "friendly":
            rows.append({"guid": str(unit.guid), "entry": unit.entry, "distance_yards": round(distance, 2)})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _observe(world, spell, checkpoint, started, deadline, same_context):
    play, caster = world.play, world.char_guid
    wave = spell == CHAOS_WAVE
    damage_id = IMPACT_SPELLS[spell]
    aura_id = WAVE_DAMAGE_AND_SLOW if wave else SHADOWFLAME
    hits, debuffs = {}, {}
    molten_core = impact_at = None

    def collect():
        nonlocal molten_core, impact_at
        if not same_context():
            return True
        for row in world.combat_log.events:
            if (row["sequence"] > checkpoint and row["source_guid"] == str(caster)
                    and row["spell_id"] == damage_id and row["type"] == "damage" and row["method"] == "spell"):
                hits.setdefault(row["target_guid"], row)

        for guid in sorted(hits.keys() - debuffs.keys()):
            effect = auras.observed_aura(play.combat.auras.get(int(guid), {}), aura_id, caster)
            if effect is not None and effect[1] >= started:
                debuffs[guid] = auras.reported_aura(effect)

        if wave and molten_core is None:
            for spell_id in MOLTEN_CORE:
                effect = auras.active_self_aura(world, spell_id)
                if effect is not None and effect[1] >= started:
                    molten_core = auras.reported_aura(effect)
                    break
        if not hits:
            return False
        now = time.monotonic()
        impact_at = now if impact_at is None else impact_at
        # A missile's damage and aura receipts can arrive in separate packets.
        return now - impact_at >= 0.35

    play._wait(collect, max(0.0, deadline - time.monotonic()), step=0.05)
    return {
        "impacts": list(hits.values()),
        "debuffs": [{"guid": guid, "aura": aura} for guid, aura in debuffs.items()],
        "molten_core": molten_core,
    }


def _run(world, token, destination, preview, timeout, power_field, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"preview": preview, "request_sent": False}
    if (player is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if HAND not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    spell, override = _variant(world, player)
    if spell not in (HAND, GLYPH_HAND, CHAOS_WAVE):
        return dict(result, status="unexpected_variant", spell_id=spell, override=override)

    ground = spell == GLYPH_HAND
    charges = _charges(world)
    fury = player.fields.get(power_field + metamorphosis.FURY_SLOT)
    result.update(spell_id=spell, mode="ground" if ground else "target",
                  ability="chaos_wave" if spell == CHAOS_WAVE else "hand_of_guldan",
                  charges_before=charges, radius_yards=RADIUS)
    if spell == CHAOS_WAVE:
        result.update(fury_before=fury, expected_fury_cost=FURY_COST)
    if token is None and destination is None:
        return dict(result, status="observed")
    if play.cast_control.active is not None:
        return dict(result, status="busy_casting", activity=play.cast_control.active.fields())
    if charges is not None and charges["available"] == 0:
        return dict(result, status="no_charges")
    if spell == CHAOS_WAVE and fury is not None and fury < FURY_COST:
        return dict(result, status="insufficient_fury")
    if destination is not None and not ground:
        return dict(result, status="ground_target_unavailable")

    relations = reactions.Reactions(world, reaction_fields)
    target = None
    center = destination
    if token is not None:
        target = play.objs.get(targeting.resolve(world, token))
        if target is None:
            return dict(result, status="target_not_visible")
        result.update(target_guid=str(target.guid), target_entry=target.entry)
        if target.kind != "unit" or not target.alive() or not target.attackable():
            return dict(result, status="invalid_target")
        if relations.describe(target)["from_you"]["reaction"] == "friendly":
            return dict(result, status="friendly_target")
        center = target.position()
        if center is None:
            return dict(result, status="position_unavailable")

    distance = math.dist(world.pos, center)
    reach = player.combat_reach + target.combat_reach if target is not None and not ground else 0
    bounds = spell_info.range_bounds(distance, reach, 0, CAST_RANGE, target.entry if target is not None else None)
    result.update(center=center, distance_yards=round(distance, 2), range=bounds)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    cooldown = play.combat.blocking_cooldown(
        caster, spell_id=spell, catalog=world.client_catalog, include_spell_estimates=True)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready", candidates=_candidates(world, center, relations))

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    checkpoint = world.combat_log.sequence
    started = time.monotonic()
    deadline = started + timeout
    cast = world.casts.run(world, HAND, None if ground else target.guid, timeout,
                           destination=center if ground else None, check_cooldown=True,
                           fallback_override=override)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    result["charges_after"] = _charges(world)
    if cast["spell_id"] != spell:
        return dict(result, status="unexpected_variant")
    if spell == CHAOS_WAVE:
        power = cast.get("power_after")
        result["fury_after_cast"] = power["current"] if power and power["type"] == metamorphosis.FURY_POWER else None

    observed = _observe(world, spell, checkpoint, started, deadline, same_context)
    if not same_context():
        return dict(result, status="session_changed")
    return dict(result, status="impact_observed" if observed["impacts"] else "impact_unconfirmed", **observed)


def execute(world, args, positional, options, power_field, reaction_fields):
    if args == ["status"]:
        emit_data(world, "hand_of_guldan", _run(world, None, None, False, DEFAULT_TIMEOUT, power_field, reaction_fields))
        return
    if (len(positional) + ("at" in options) != 1 or len(args) != len(positional) + len(options)
            or set(options) - {"at", "preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("hand-of-guldan timeout must be finite and positive")
    target = positional[0] if positional else None
    point = casting.ground_destination(options["at"]) if "at" in options else None
    result = _run(world, target, point, "preview" in options, timeout, power_field, reaction_fields)
    emit_data(world, "hand_of_guldan", result)
