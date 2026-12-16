"""Confirm Mortal Coil's horror and self-heal as separate effects."""

import math
import time

from wowcli.gameplay import auras, combat_log, reactions, spell_info, targeting
from wowcli.session import emit_data


SPELL, HEAL = 6789, 108396
BASE_HEAL_PCT, BASE_HORROR_MS, CAST_RANGE = 15, 3000, 30.0
HORROR_EFFECT = 1 << 0
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: mortal-coil TARGET [preview=1] [timeout=SECONDS]"


def _observe(world, primary, cast, started, checkpoint, deadline, same_context):
    play, caster = world.play, str(world.char_guid)
    hits = set(cast["hits"]) - {caster}
    misses = {row["guid"]: row["reason_name"] for row in cast["misses"] if row["guid"] != caster}
    effects = {}
    heals = []
    settled_at = None

    def collect():
        nonlocal heals, settled_at
        if not same_context():
            return True
        heals = [row for row in world.combat_log.events if row["sequence"] > checkpoint
                 and row["type"] == "heal" and row["method"] == "spell" and row["spell_id"] == HEAL
                 and row["source_guid"] == row["target_guid"] == caster]
        for guid in hits - effects.keys():
            slots = play.combat.auras.get(int(guid), {})
            observed = auras.observed_aura(slots, SPELL, caster)
            if observed is not None and observed[1] >= started:
                aura = auras.reported_aura(observed)
                if aura["remaining_ms"] != 0:
                    status = "horrified" if aura["effect_mask"] & HORROR_EFFECT else "aura_without_horror"
                    effects[guid] = {"guid": guid, "status": status, "aura": aura}
        if not heals or not hits <= effects.keys():
            return False
        now = time.monotonic()
        settled_at = now if settled_at is None else settled_at
        return now - settled_at >= 0.25

    play._wait(collect, max(0.0, deadline - time.monotonic()), step=0.05)
    effects.update((guid, {"guid": guid, "status": "missed", "reason_name": reason})
                   for guid, reason in misses.items())
    for guid in hits:
        effects.setdefault(guid, {"guid": guid, "status": "horror_unconfirmed"})
    selected = str(primary)
    control = [effects.pop(selected, {"guid": selected, "status": "target_not_hit"})]
    control.extend(effects[guid] for guid in sorted(effects))
    return control, heals


def _run(world, token, preview, timeout, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    me = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False,
              "base_horror_ms": BASE_HORROR_MS, "base_heal_percent": BASE_HEAL_PCT}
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
    if target.kind != "unit" or not target.alive() or not target.attackable():
        return dict(result, status="invalid_target")
    if reactions.Reactions(world, reaction_fields).describe(target)["from_you"]["reaction"] == "friendly":
        return dict(result, status="friendly_target")
    position = target.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + target.combat_reach, 0,
                                     {"min": 0.0, "max": CAST_RANGE}, target.entry)
    health_before = me.health
    result.update(range=bounds, distance_yards=round(distance, 2), health_before=health_before,
                  max_health=me.max_health)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown is not None:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is me)

    started = time.monotonic()
    checkpoint = world.combat_log.sequence
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    control, heals = _observe(world, guid, cast, started, checkpoint, started + timeout, same_context)
    if not same_context():
        return dict(result, status="session_changed")
    totals = combat_log.healing_totals(heals)
    healing_status = ("healed" if totals["effective_amount"] else "no_effective_healing") if heals else "heal_unconfirmed"
    observed = heals or any(row["status"] == "horrified" for row in control)
    return dict(result, status="observed" if observed else "effects_unconfirmed",
                control=control, healing_status=healing_status, heals=heals, healing=totals,
                health_after=me.health)


def execute(world, args, positional, options, reaction_fields):
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("mortal-coil timeout must be finite and positive")
    result = _run(world, positional[0], "preview" in options, timeout, reaction_fields)
    emit_data(world, "mortal_coil", result)
