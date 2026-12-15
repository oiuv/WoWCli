"""Discover and confirm direct or periodic healing on a selected ally."""

import math
import struct
import time

from wowcli.gameplay import ground_healing, group_healing, spell_info, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.session import emit_data


DEFAULT_TIMEOUT = 8.0
USAGE = ("usage: heal SPELL_ID NAME_OR_GUID|@party1|self "
         "[periodic=1 [wait-tick=SECONDS]] [preview=1] [timeout=SECONDS]")


def _spells(world, periodic):
    try:
        return world.client_catalog.periodic_heals if periodic else world.client_catalog.direct_heals
    except (OSError, ValueError, struct.error) as exc:
        raise ValueError(f"healing spell data unavailable: {exc}") from exc


def _description(world, spell):
    try:
        return world.client_catalog.spell_details(spell) or {}
    except (OSError, ValueError, struct.error):
        return {}


def _list(world, kind="direct"):
    play = world.play
    result = {"kind": kind}
    if not play.spellbook_seen:
        return dict(result, status="spellbook_unavailable", spells=[])
    if kind == "group":
        supported = candidates = group_healing.SPELLS
    elif kind == "ground":
        supported, candidates = ground_healing.SPELLS, ground_healing.SPELLBOOK_IDS
    else:
        supported = candidates = _spells(world, kind == "periodic")
    rows = []
    for spell in sorted(play.known_spells.intersection(candidates)):
        override = spell_override(world, spell)
        effective = override["spell_id"] if override else spell
        if effective in supported:
            data = _description(world, effective)
            limits = data.get("range") or {}
            row = {"spell_id": spell, "effective_spell_id": effective, "name": data.get("name"),
                   "base_cast_ms": data.get("base_cast_ms"), "range": limits.get("friendly")}
            if kind == "periodic":
                row["base_duration_ms"] = data.get("base_duration_ms")
            elif kind == "group":
                _, shape, radius = group_healing.SPELLS[effective]
                row.update(targeting=shape, radius_yards=radius)
            elif kind == "ground":
                name, tick, radius = ground_healing.SPELLS[effective]
                row.update(name=row["name"] or name, targeting="ground", tick_spell_id=tick, radius_yards=radius)
            rows.append(row)
    return dict(result, status="observed", spells=rows)


def _periodic_aura(slots, spell, caster):
    return next(((slot, stamp, aura) for slot, (stamp, aura) in slots.items()
                 if aura["spell_id"] == spell and aura["caster_guid"] == str(caster)), None)


def _reported_aura(observed):
    slot, stamp, data = observed
    remaining = data["remaining_ms"]
    if remaining is not None:
        remaining = max(0, remaining - int((time.monotonic() - stamp) * 1000))
    return dict(data, slot=slot, remaining_ms=remaining)


def _aura_change(before, current):
    if current is None:
        return None
    if before is None:
        return "applied"
    slot, stamp, aura = current
    old_slot, old_stamp, old = before
    if stamp == old_stamp and slot == old_slot:
        return None
    if aura["stacks_or_charges"] > old["stacks_or_charges"]:
        return "stacked"
    if slot != old_slot:
        return "refreshed"
    duration, old_duration = aura["remaining_ms"], old["remaining_ms"]
    if duration is not None and old_duration is not None:
        # Compare expiration timestamps to disregard ordinary countdown updates.
        if stamp + duration / 1000 > old_stamp + old_duration / 1000 + 0.1:
            return "refreshed"
    return None


def _periodic_result(world, unit, before, deadline, tick_wait, result, same_session):
    play, combat = world.play, world.combat_log
    target, spell, caster = unit.guid, result["spell_id"], world.char_guid
    applied = status = None

    def aura_arrived():
        nonlocal applied, status
        if not same_session() or play.objs.get(target) is not unit:
            return True
        applied = _periodic_aura(play.combat.auras.get(target, {}), spell, caster)
        status = _aura_change(before, applied)
        return status is not None

    play._wait(aura_arrived, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(target) is not unit:
        return dict(result, status="target_left_view")
    if status is None:
        failure = "aura_unconfirmed" if str(target) in result["cast"]["hits"] else "target_not_hit"
        return dict(result, status=failure)
    result.update(status=status, aura=_reported_aura(applied))
    if tick_wait is None:
        return result

    applied_ms = int((applied[1] - combat.started) * 1000)
    tick = None

    def tick_arrived():
        nonlocal tick
        if not same_session() or play.objs.get(target) is not unit:
            return True
        tick = next((row for row in combat.events if row["time_ms"] > applied_ms
                     and row["type"] == "heal" and row["method"] == "periodic" and row["spell_id"] == spell
                     and row["source_guid"] == str(caster) and row["target_guid"] == str(target)), None)
        return tick is not None or _periodic_aura(play.combat.auras.get(target, {}), spell, caster) is None

    play._wait(tick_arrived, tick_wait, step=0.05)
    if not same_session():
        return dict(result, tick_status="session_changed")
    if play.objs.get(target) is not unit:
        return dict(result, tick_status="target_left_view")
    if tick is not None:
        return dict(result, tick_status="observed", tick=tick, tick_delay_ms=tick["time_ms"] - applied_ms)
    return dict(result, tick_status="aura_ended" if _periodic_aura(play.combat.auras.get(target, {}), spell, caster) is None else "timed_out")


def _run(world, spell, token, preview, timeout, *, periodic=False, tick_wait=None):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"requested_spell_id": spell, "preview": preview, "request_sent": False,
              "kind": "periodic" if periodic else "direct"}
    if (play.me() is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    override = spell_override(world, spell)
    effective = override["spell_id"] if override else spell
    if effective not in _spells(world, periodic):
        return dict(result, status="not_periodic_heal" if periodic else "not_direct_heal")
    description = _description(world, effective)
    result.update(spell_id=effective, spell_name=description.get("name"))

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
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
    result.update(target_health=unit.health, target_max_health=unit.max_health,
                  missing_health=max(0, unit.max_health - unit.health))
    target_range = spell_info.target_range(world, effective, unit, description.get("range"))
    result["range"] = target_range
    if target_range.get("friendly", {}).get("status") in ("too_far", "too_close"):
        return dict(result, status="out_of_range")

    previous_slots = play.combat.auras.get(guid, {}).copy() if periodic else {}
    previous_aura = _periodic_aura(previous_slots, effective, caster)
    if previous_aura is not None:
        result["previous_aura"] = _reported_aura(previous_aura)
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    combat_log = world.combat_log
    previous = combat_log.sequence
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])

    effect = cast["spell_id"]
    if effect != effective:
        result.update(spell_id=effect, spell_name=_description(world, effect).get("name"))
    if periodic:
        before = _periodic_aura(previous_slots, effect, caster)
        return _periodic_result(world, unit, before, deadline, tick_wait, result, same_session)
    heal = None

    def observed():
        nonlocal heal
        if not same_session() or play.objs.get(guid) is not unit:
            return True
        for row in reversed(combat_log.events):
            if row["sequence"] <= previous:
                break
            if (row["type"] == "heal" and row["method"] == "spell" and row["spell_id"] == effect
                    and row["source_guid"] == str(caster) and row["target_guid"] == str(guid)):
                heal = row
                return True
        return False

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if heal is None:
        if play.objs.get(guid) is not unit:
            return dict(result, status="target_left_view")
        if str(guid) not in cast["hits"]:
            return dict(result, status="target_not_hit")
        return dict(result, status="heal_unconfirmed")
    if heal["effective_amount"] > 0:
        status = "healed"
    elif heal["overheal"] > 0:
        status = "overhealed"
    elif heal["absorbed"] > 0:
        status = "absorbed"
    else:
        status = "zero_healing"
    return dict(result, status=status, heal=heal)


def execute(world, verb, args, positional, options):
    if verb == "heals":
        if args not in ([], ["periodic"], ["group"], ["ground"]):
            raise ValueError("usage: heals [periodic|group|ground]")
        emit_data(world, "heals", _list(world, args[0] if args else "direct"))
        return
    periodic = "periodic" in options
    if (len(positional) != 2 or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout", "periodic", "wait-tick"}
            or options.get("preview", "1") != "1" or options.get("periodic", "1") != "1"
            or ("wait-tick" in options and not periodic)):
        raise ValueError(USAGE)
    spell, token = positional
    if not spell.isdecimal() or not 0 < int(spell) <= 0xFFFFFFFF:
        raise ValueError("expected a valid healing spell ID")
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("heal timeout must be finite and positive")
    tick_wait = float(options["wait-tick"]) if "wait-tick" in options else None
    if tick_wait is not None and (not math.isfinite(tick_wait) or tick_wait <= 0):
        raise ValueError("heal wait-tick must be finite and positive")
    emit_data(world, "heal_result",
              _run(world, int(spell), token, "preview" in options, timeout, periodic=periodic, tick_wait=tick_wait))
