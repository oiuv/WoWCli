"""Heal a hunter's active pet and observe its periodic heals and cleanses."""

import math
import time

from wowcli.gameplay import auras, combat_log, spell_info
from wowcli.session import emit_data


SPELL, GLYPH_DISPEL = 136, 24406
MENDING_GLYPH, MENDING_AURA = 354, 56833
CLEANSING_GLYPH, CLEANSING_AURA = 369, 19573
RANGE = {"min": 0.0, "max": 45.0}
DEFAULT_TIMEOUT = 5.0
DEFAULT_OBSERVATION = 10.5
USAGE = "usage: hunter-mend [preview=1] [timeout=SECONDS] [wait=SECONDS]"


def _glyph_active(world, glyph_id, aura_id):
    if auras.active_self_aura(world, aura_id) is not None:
        return True
    layout = world.play.talent_layout
    return glyph_id in layout.groups[layout.active_group].glyph_ids if layout and layout.active_group is not None else None


def _watch(world, pet, applied, checkpoint, wait, context_status, *, first_heal=False):
    play, log, caster = world.play, world.combat_log, world.char_guid
    source, target = str(caster), str(pet.guid)
    heals = []
    ended_at = None
    end = "window_elapsed"

    def sample():
        nonlocal checkpoint, ended_at, end
        if reason := context_status():
            end = reason
            return True

        for event in log.events:
            if (event["sequence"] > checkpoint and event["type"] == "heal" and event["method"] == "periodic"
                    and event["spell_id"] == SPELL and event["source_guid"] == source and event["target_guid"] == target):
                heals.append(event)
        checkpoint = log.sequence
        if first_heal and any(event["effective_amount"] for event in heals):
            end = "healing_observed"
            return True

        current = auras.observed_aura(play.combat.auras.get(pet.guid, {}), SPELL, caster)
        if current is not None and auras.observed_change(applied, current) is not None:
            end = "aura_replaced"
            return True
        if current is not None and auras.reported_aura(current)["remaining_ms"] != 0:
            return False
        # The last healing tick or glyph cleanse can follow the aura removal.
        now = time.monotonic()
        ended_at = now if ended_at is None else ended_at
        end = "aura_ended"
        return now - ended_at >= 0.25

    play._wait(sample, wait, step=0.05)
    return {"end_reason": end, "heals": heals, **combat_log.healing_totals(heals)}


def _run(world, preview, timeout, wait, fields):
    summon_field = fields[0]
    play, caster, map_id = world.play, world.char_guid, world.map_id
    hunter = play.me()
    result = {"spell_id": SPELL, "preview": preview, "request_sent": False}
    if world.char_class != 3:
        return dict(result, status="wrong_class")
    if (hunter is None or map_id is None or world.pos is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")

    guid = hunter.u64(summon_field)
    if not guid:
        return dict(result, status="no_pet")
    pet = play.objs.get(guid)
    if pet is None or pet.kind != "unit" or play.controlled_guid() != guid:
        return dict(result, status="pet_unconfirmed", pet_guid=str(guid))
    result.update(pet_guid=str(guid), pet_entry=pet.entry, health_before=pet.health,
                  pet=world.hunter_pets.active(world, fields),
                  pet_health_before={"current": pet.health, "max": pet.max_health})
    if not pet.alive():
        return dict(result, status="pet_dead")
    if SPELL not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    position = pet.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, hunter.combat_reach + pet.combat_reach, 0, RANGE, pet.entry)
    mending = _glyph_active(world, MENDING_GLYPH, MENDING_AURA)
    cleansing = _glyph_active(world, CLEANSING_GLYPH, CLEANSING_AURA)
    result.update(glyph_of_mending=mending, glyph_of_mend_pet=cleansing, base_duration_ms=10000,
                  expected_tick_ms=2000 - 1000 * mending if mending is not None else None,
                  expected_total_pct=25 + 25 * mending if mending is not None else None,
                  range=bounds, distance_yards=round(distance, 2))
    if pet.max_health and pet.health >= pet.max_health and not cleansing:
        return dict(result, status="already_healthy")
    if preview:
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
        cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def context_status():
        if (world.play is not play or world.char_guid != caster or world.map_id != map_id
                or play.pending_worldport is not None):
            return "session_changed"
        if hunter.u64(summon_field) != guid or play.controlled_guid() != guid:
            return "pet_changed"
        if play.objs.get(guid) is not pet:
            return "pet_left_view"
        return None

    def current_aura():
        return auras.observed_aura(play.combat.auras.get(guid, {}), SPELL, caster)

    previous = current_aura()
    checkpoint = world.combat_log.sequence
    deadline = time.monotonic() + timeout
    with world.dispels.record_cast(caster, (GLYPH_DISPEL,), guid) as dispels:
        cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)
        result.update(cast=cast, request_sent=cast["status"] != "cooldown")
        if reason := context_status():
            return dict(result, status=reason)
        if cast["status"] != "executed":
            return dict(result, status=cast["status"])
        if str(guid) not in cast["hits"]:
            return dict(result, status="pet_not_hit")

        applied = None

        def confirmed():
            nonlocal applied
            if context_status():
                return True
            current = current_aura()
            if auras.observed_change(previous, current) is not None:
                applied = current
            return applied is not None

        play._wait(confirmed, max(0.0, deadline - time.monotonic()), step=0.05)
        if reason := context_status():
            return dict(result, status=reason)
        if applied is None:
            return dict(result, status="aura_unconfirmed")
        result.update(status="applied", aura=auras.reported_aura(applied))
        if wait is None or wait > 0:
            first_heal = wait is None
            window = DEFAULT_OBSERVATION if first_heal else wait
            observed = _watch(world, pet, applied, checkpoint, window, context_status, first_heal=first_heal)
            result["observation"] = dict(observed, dispels=list(dispels))
            if first_heal and observed["effective_amount"]:
                result["status"] = "healing"
            if context_status() is None:
                result.update(pet=world.hunter_pets.active(world, fields),
                              pet_health_after={"current": pet.health, "max": pet.max_health})
    return result


def execute(world, args, fields):
    options = {}
    for token in args:
        name, separator, value = token.partition("=")
        if not separator or name not in {"preview", "timeout", "wait"} or name in options:
            raise ValueError(USAGE)
        options[name] = value
    preview = "preview" in options
    if options.get("preview", "1") != "1" or (preview and "wait" in options):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    wait = float(options["wait"]) if "wait" in options else None
    if not math.isfinite(timeout) or timeout <= 0 or (wait is not None and (not math.isfinite(wait) or wait < 0)):
        raise ValueError(USAGE)
    result = _run(world, preview, timeout, wait, fields)
    emit_data(world, "hunter_pet_result", dict(result, command="hunter-mend"))
