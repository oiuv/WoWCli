"""Use Demonology's glyphed Imp Swarm and observe its guardians."""

import math
import time

from wowcli.gameplay import auras, reactions, specializations, spell_info, targeting, wild_imps
from wowcli.session import emit_data


SPELL, GLYPH, GLYPH_AURA = 104316, 284, 56242
DISRUPTED_NETHER, DEMONIC_CALLING = 114736, 114925
DEMONOLOGY = 266
EXPECTED_IMPS = 4
RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 6.0
DEFAULT_WATCH = 5.0
USAGE = "usage: imp-swarm status | imp-swarm TARGET [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _aura(world, spell):
    observed = auras.active_self_aura(world, spell)
    return auras.reported_aura(observed) if observed is not None else None


def _run(world, token, preview, timeout, wait, owner_fields, reaction_fields):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    player = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False, "expected_imps": EXPECTED_IMPS}
    if (player is None or map_id is None or play.pending_worldport is not None or play.is_dead()
            or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")

    layout = play.talent_layout
    spec = specializations.active_specialization(layout)
    learned = SPELL in play.known_spells if play.spellbook_seen else None
    glyph = (GLYPH in layout.groups[layout.active_group].glyph_ids
             if layout is not None and layout.active_group is not None else None)
    result.update(specialization_id=spec or None, learned=learned, glyph_equipped=glyph,
                  glyph_aura=_aura(world, GLYPH_AURA), disrupted_nether=_aura(world, DISRUPTED_NETHER),
                  demonic_calling=_aura(world, DEMONIC_CALLING))
    if token is None:
        return dict(result, status="observed", visible_wild_imps=[
            {"guid": str(unit.guid), "entry": unit.entry} for unit in wild_imps.visible(world, owner_fields)
        ], cooldown=play.combat.blocking_cooldown(
            caster, spell_id=SPELL, catalog=world.client_catalog, include_spell_estimates=True))
    if spec != DEMONOLOGY:
        return dict(result, status="demonology_required")
    if not learned:
        return dict(result, status="spellbook_unavailable" if learned is None else "spell_not_learned")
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
    if position is None or world.pos is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, player.combat_reach + target.combat_reach, 0, RANGE, target.entry)
    result.update(range=bounds, distance_yards=round(distance, 2))
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")

    cooldown = play.combat.blocking_cooldown(
        caster, spell_id=SPELL, catalog=world.client_catalog, include_spell_estimates=preview)
    if cooldown is not None:
        return dict(result, status="cooldown_estimated" if cooldown.get("estimated") else "cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_context():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None and play.me() is player)

    observation = wild_imps.Observation(world, owner_fields)
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if not same_context():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    def saw_imps():
        if not same_context():
            return True
        observation.sample()
        return observation.count >= EXPECTED_IMPS

    play._wait(saw_imps, max(0.0, deadline - time.monotonic()), step=0.05)
    if wait and same_context():
        def watch_imps():
            if not same_context():
                return True
            observation.sample()
            return False

        play._wait(watch_imps, wait, step=0.05)
    if not same_context():
        return dict(result, status="session_changed")
    result.update(observation.report(), observed_imps=observation.count,
                  disrupted_nether=_aura(world, DISRUPTED_NETHER))
    return dict(result, status="swarm_observed" if observation.count >= EXPECTED_IMPS else "summons_unconfirmed")


def execute(world, args, positional, options, owner_fields, reaction_fields):
    if args == ["status"]:
        result = _run(world, None, False, DEFAULT_TIMEOUT, 0, owner_fields, reaction_fields)
        emit_data(world, "imp_swarm", result)
        return
    if (len(positional) != 1 or len(args) != 1 + len(options)
            or options.keys() - {"preview", "wait", "timeout"} or options.get("preview", "1") != "1"
            or ("preview" in options and "wait" in options)):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options.get("wait", DEFAULT_WATCH))
    if not all(math.isfinite(value) for value in (timeout, wait)) or timeout <= 0 or wait < 0:
        raise ValueError("imp-swarm requires a positive timeout and a nonnegative wait")
    result = _run(world, positional[0], "preview" in options, timeout, wait, owner_fields, reaction_fields)
    emit_data(world, "imp_swarm", result)
