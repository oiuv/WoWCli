"""Place Solar Beam on a creature and observe silence and interrupt separately."""

import math
import time

from wowcli.gameplay import spell_areas, spell_info, targeting, unit_casts
from wowcli.session import emit_data


SPELL = 78675
SILENCE = 81261
INTERRUPT = 97547
RADIUS = 3.5
CAST_RANGE = 40.0
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: solar-beam [cast TARGET [if-spell=ID] [preview=1] [timeout=SECONDS]]"


def _beams(world):
    for area in world.play.objs.values():
        if area.kind == "area-trigger" and area.u32(spell_areas.SPELL_ID) == SPELL:
            position = area.position()
            if area.u64(spell_areas.CASTER) == world.char_guid and position is not None:
                yield area.guid, dict(spell_areas.describe(area), guid=str(area.guid), position=position)


def _silenced(play, caster, since=None):
    for guid, slots in play.combat.auras.items():
        unit = play.objs.get(guid)
        if unit is None or unit.kind != "unit" or not unit.alive():
            continue
        for aura in play.combat.snapshot(guid)["auras"]:
            if (aura["spell_id"] == SILENCE and aura["caster_guid"] == str(caster) and aura["remaining_ms"] != 0
                    and (since is None or slots[aura["slot"]][0] >= since)):
                yield {"guid": str(guid), "entry": unit.entry, "aura": aura}


def _candidates(world, center, faction_field):
    faction = world.play.me().u32(faction_field)
    rows = []
    for unit in world.play.objs.values():
        if unit.kind != "unit" or not unit.alive() or not unit.attackable():
            continue
        position = unit.position()
        if position is None:
            continue
        distance = math.dist(center, position)
        if (distance < RADIUS + unit.combat_reach
                and not targeting.known_friendly(world, faction, unit.u32(faction_field))):
            rows.append({"guid": str(unit.guid), "entry": unit.entry, "position": position,
                         "distance_yards": round(distance, 2)})
    return sorted(rows, key=lambda row: (row["distance_yards"], row["guid"]))


def _run(world, token, if_spell, preview, timeout, channel_field, faction_field):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"action": "cast" if token is not None else "state", "preview": preview, "request_sent": False,
              "spell_id": SPELL, "radius_yards": RADIUS, "cast_range_yards": CAST_RANGE}
    me = play.me()
    if me is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    learned = SPELL in play.known_spells
    result.update(learned=learned, map_id=map_id)
    if token is None:
        return dict(result, status="observed", beams=list(dict(_beams(world)).values()),
                    silenced=list(_silenced(play, caster)))
    if not learned:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    if world.pos is None or play.is_dead() or play.on_taxi() or world._mguid() != caster:
        return dict(result, status="unavailable")

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "unit":
        return dict(result, status="target_not_visible")
    result.update(target_guid=str(guid), target_entry=unit.entry)
    if not unit.alive():
        return dict(result, status="target_dead")
    if not unit.attackable() or targeting.known_friendly(world, me.u32(faction_field), unit.u32(faction_field)):
        return dict(result, status="invalid_target")
    position = unit.position()
    if position is None:
        return dict(result, status="position_unavailable")
    distance = math.dist(world.pos, position)
    bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0,
                                     {"min": 0, "max": CAST_RANGE}, unit.entry)
    result.update(center=position, distance_yards=round(distance, 2), range=bounds)
    if bounds["status"] != "in_range":
        return dict(result, status="out_of_range")

    active, _ = unit_casts.watch(world, unit, channel_field, None)
    observed_spell = active if isinstance(active, int) else active.spell_id if active is not None else None
    result.update(observed_spell_id=observed_spell, if_spell=if_spell)
    if preview:
        result["candidates"] = _candidates(world, position, faction_field)
    if if_spell is not None and observed_spell != if_spell:
        return dict(result, status="different_spell" if observed_spell is not None else "no_cast_observed")
    cooldown = play.combat.blocking_cooldown(caster, spell_id=SPELL, catalog=world.client_catalog,
                                             include_spell_estimates=True)
    if cooldown:
        return dict(result, status="cooldown", cooldown=cooldown)
    if preview:
        return dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    existing = set(dict(_beams(world)))
    started = time.monotonic()
    beam = None
    candidates = []
    silenced = {}
    with world.interrupts.record_cast(caster, (INTERRUPT, SPELL), guid) as logs:
        cast = world.casts.run(world, SPELL, guid, timeout, check_cooldown=True)

        def observed():
            nonlocal beam, candidates
            if not same_session():
                return True
            for row in _silenced(play, caster, started):
                silenced[row["guid"]] = row
            active_beams = dict(_beams(world))
            if beam is None:
                beam = next((row for key, row in active_beams.items() if key not in existing), None)
                if beam is None:
                    return False
                candidates = _candidates(world, beam["position"], faction_field)
            return (int(beam["guid"]) not in active_beams
                    or (all(row["guid"] in silenced for row in candidates)
                        and (observed_spell is None or bool(logs))))

        if same_session() and cast["status"] == "executed":
            play._wait(observed, max(0.0, started + timeout - time.monotonic()), step=0.05)

    report = logs[-1] if logs else None
    if report:
        interrupt_status = ("interrupted_other_spell" if observed_spell is not None
                            and report["interrupted_spell_id"] != observed_spell else "interrupted")
    else:
        interrupt_status = "unconfirmed" if observed_spell is not None else "no_cast_observed"
    result.update(cast=cast, request_sent=cast["status"] != "cooldown", interrupt=report,
                  interrupt_status=interrupt_status)
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if beam is None:
        return dict(result, status="beam_unconfirmed", beam=None, silenced=list(silenced.values()))
    missing = [row["guid"] for row in candidates if row["guid"] not in silenced]
    status = ("partially_silenced" if missing else "silenced") if silenced else "placed"
    return dict(result, status=status, beam=beam, candidates=candidates, silenced=list(silenced.values()),
                unconfirmed_guids=missing)


def execute(world, args, positional, options, channel_field, faction_field):
    if ((positional and (len(positional) != 2 or positional[0] != "cast")) or (not positional and options)
            or len(args) != len(positional) + len(options) or set(options) - {"if-spell", "preview", "timeout"}
            or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    spell = options.get("if-spell")
    if spell is not None and (not spell.isdecimal() or not 0 < int(spell) <= 0xFFFFFFFF):
        raise ValueError("solar-beam if-spell requires a positive spell ID")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("solar-beam timeout must be finite and positive")
    token = positional[1] if positional else None
    emit_data(world, "solar_beam", _run(world, token, int(spell) if spell else None, "preview" in options, timeout,
                                       channel_field, faction_field))
