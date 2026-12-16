"""Apply damage shields and observe capacities sent by the realm."""

import math
import struct
import time

from wowcli.gameplay import auras, group_healing, spell_info, spirit_shell, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.gameplay.spell_requirements import form_requirements
from wowcli.session import emit_data


POWER_WORD_SHIELD = 17
WEAKENED_SOUL = 6788
LIFE_COCOON = 116849
ICE_BARRIER = 11426
SACRED_SHIELD, HOLY_SACRED_SHIELD = 20925, 148039
HOLY_SACRED_OVERRIDE, SACRED_ABSORB = 148040, 65148
SACRED_SHIELD_SPELLS = (SACRED_SHIELD, HOLY_SACRED_SHIELD)
SPELLS = {POWER_WORD_SHIELD: "Power Word: Shield", 123258: "Power Word: Shield", LIFE_COCOON: "Life Cocoon",
          ICE_BARRIER: "Ice Barrier", SACRED_SHIELD: "Sacred Shield", HOLY_SACRED_SHIELD: "Sacred Shield"}
WAIT_SPELLS = {*SACRED_SHIELD_SPELLS, ICE_BARRIER}
ABSORB_EFFECTS = {spell: ((0, "school"),) for spell in
                  (POWER_WORD_SHIELD, 123258, LIFE_COCOON, ICE_BARRIER, spirit_shell.SHIELD, SACRED_ABSORB)}
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 6.0
SACRED_WAIT = 7.0
SHIELD_USAGE = ("usage: shield SPELL_ID NAME_OR_GUID|@party1|self [preview=1] [timeout=SECONDS] "
                "[wait=SECONDS for Sacred Shield or Ice Barrier]")
STATE_USAGE = "usage: shields [NAME_OR_GUID|@party1|self] [wait=SECONDS]"
COMMANDS = {"shield", "shields"}


def remaining_absorb(aura, index):
    amounts = aura["effect_amounts"]
    if index < len(amounts) and aura["effect_mask"] & (1 << index):
        amount = amounts[index]
        if math.isfinite(amount) and amount >= 0:
            return int(amount)
    return None


def _describe(aura, effects, name):
    return dict(aura, name=name, absorb_effects=[
        {"index": index, "kind": kind, "remaining_absorb": remaining_absorb(aura, index)}
        for index, kind in effects if aura["effect_mask"] & (1 << index)
    ])


def _weakened_soul(state):
    return next((aura for aura in state["auras"] if aura["spell_id"] == WEAKENED_SOUL
                 and aura["remaining_ms"] != 0), None)


def _sacred_override(world, spell):
    if spell == SACRED_SHIELD and auras.active_self_aura(world, HOLY_SACRED_OVERRIDE):
        return {"spell_id": HOLY_SACRED_SHIELD, "override_aura_id": HOLY_SACRED_OVERRIDE}
    return None


def _effect_spells(world):
    if not world.play.spellbook_seen:
        return []
    spells = []
    for spell in sorted(world.play.known_spells.intersection(SPELLS)):
        override = spell_override(world, spell) or _sacred_override(world, spell)
        effective = override["spell_id"] if override else spell
        if effective in SPELLS:
            spells.append({"spell_id": spell, "effective_spell_id": effective, "name": SPELLS[effective]})
    return spells


def _state(world, token, wait):
    play, map_id, caster = world.play, world.map_id, world.char_guid
    result = {"spells": _effect_spells(world), "spellbook_seen": play.spellbook_seen}
    if play.me() is None or map_id is None or play.pending_worldport is not None:
        return dict(result, status="unavailable")
    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind not in ("player", "unit"):
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    try:
        effects = world.client_catalog.damage_absorb_effects | ABSORB_EFFECTS
    except (AttributeError, OSError, ValueError, struct.error):
        effects = ABSORB_EFFECTS
    names = dict(SPELLS)
    names[spirit_shell.SHIELD] = "Spirit Shell"
    names[SACRED_ABSORB] = "Sacred Shield"

    def snapshot():
        state = play.combat.snapshot(guid)
        shields = []
        for aura in state["auras"]:
            spell = aura["spell_id"]
            if spell not in effects:
                continue
            if spell not in names:
                try:
                    entry = world.client_catalog.lookup("spell", spell)
                except (OSError, ValueError, struct.error):
                    entry = None
                names[spell] = entry["name"] if entry else None
            shield = _describe(aura, effects[spell], names[spell])
            if shield["absorb_effects"]:
                shields.append(shield)
        sacred = [aura for aura in state["auras"]
                  if aura["spell_id"] in SACRED_SHIELD_SPELLS and aura["remaining_ms"] != 0]
        return {"aura_baseline_received": state["aura_baseline_received"], "shields": shields,
                "weakened_soul": _weakened_soul(state), "sacred_shields": sacred}

    def signature(view):
        shields = [(row["spell_id"], row["caster_guid"], row["slot"],
                    tuple((effect["index"], effect["remaining_absorb"]) for effect in row["absorb_effects"]))
                   for row in view["shields"]]
        lockout = view["weakened_soul"]
        sacred = [(aura["spell_id"], aura["caster_guid"], aura["slot"]) for aura in view["sacred_shields"]]
        return (view["aura_baseline_received"], shields, sacred, lockout["slot"] if lockout else None)

    def context_matches():
        return world.play is play and world.map_id == map_id and world.char_guid == caster

    first = snapshot()
    if wait is None:
        return dict(result, status="observed", **first)
    baseline = signature(first)

    def changed():
        return (not context_matches() or play.objs.get(guid) is not unit or signature(snapshot()) != baseline)

    ready = play._wait(changed, wait, step=0.1)
    if not context_matches():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    return dict(result, status="changed" if ready else "timed_out", previous_shields=first["shields"],
                previous_weakened_soul=first["weakened_soul"], **snapshot())


def _active_aura(play, guid, spell, caster):
    observed = auras.observed_aura(play.combat.auras.get(guid, {}), spell, caster)
    return observed if observed and auras.reported_aura(observed)["remaining_ms"] != 0 else None


def _pulse_change(previous, current):
    if current is None:
        return "removed" if previous is not None else None
    change = auras.observed_change(previous, current)
    if change is None and previous and remaining_absorb(previous[2], 0) != remaining_absorb(current[2], 0):
        return "capacity_changed"
    return change


def _observe_sacred(world, unit, effective, prior, checkpoint, wait, same_session):
    play, caster, log = world.play, world.char_guid, world.combat_log
    guid = unit.guid
    changes = []
    current = prior
    end = "window_elapsed"

    def sample():
        nonlocal current, end
        if not same_session():
            end = "session_changed"
            return True
        if play.objs.get(guid) is not unit:
            end = "target_left_view"
            return True
        next_aura = _active_aura(play, guid, SACRED_ABSORB, caster)
        change = _pulse_change(current, next_aura)
        if change:
            aura = (_describe(auras.reported_aura(next_aura), ABSORB_EFFECTS[SACRED_ABSORB], "Sacred Shield")
                    if next_aura else None)
            changes.append({"action": change, "aura": aura})
        current = next_aura
        if not _active_aura(play, guid, effective, caster):
            end = "driver_ended"
            return True
        return False

    play._wait(sample, wait, step=0.05)
    pulses = [row for row in changes if row["action"] in ("applied", "refreshed")]
    damage = [row for row in log.events if row["sequence"] > checkpoint and row["type"] == "damage"
              and row["target_guid"] == str(guid) and row["absorbed"] > 0]
    complete = not log.events or log.events[0]["sequence"] <= checkpoint + 1
    return {"observation_end": end, "pulse_status": "observed" if pulses else "unconfirmed" if wait else "not_requested",
            "absorb_changes": changes, "absorbed_hits": damage, "damage_history_complete": complete}


def observe_school_absorb(world, unit, applied, checkpoint, wait, same_session):
    play, log, guid = world.play, world.combat_log, unit.guid
    since_ms = int((applied[1] - log.started) * 1000)
    sequence = checkpoint
    remaining = remaining_absorb(applied[2], 0)
    changes, hits = [], []
    reason = "window_elapsed"

    def sample():
        nonlocal sequence, remaining, reason
        if not same_session():
            reason = "session_changed"
            return True
        if play.objs.get(guid) is not unit:
            reason = "target_left_view"
            return True

        # The final absorbed hit can arrive in the batch that removes the aura.
        for event in log.events:
            if (event["sequence"] > sequence and event["time_ms"] >= since_ms and event["type"] == "damage"
                    and event["target_guid"] == str(guid) and event.get("absorbed", 0) > 0):
                hits.append(event)
        sequence = log.sequence

        current = auras.observed_aura(play.combat.auras.get(guid, {}), applied[2]["spell_id"], guid)
        if current is None or auras.observed_change(applied, current) is not None:
            reason = "aura_removed" if current is None else "aura_replaced"
            remaining = None
            return True
        observed = remaining_absorb(current[2], 0)
        if remaining != observed:
            changes.append({"previous_absorb": remaining, "remaining_absorb": observed})
            remaining = observed
        return False

    play._wait(sample, wait, step=0.05)
    complete = not log.events or log.events[0]["sequence"] <= checkpoint + 1
    return {"observation_end": reason, "remaining_absorb": remaining, "capacity_changes": changes,
            "absorbed_hits": hits, "incoming_absorbed_total": sum(hit["absorbed"] for hit in hits),
            "damage_history_complete": complete}


def _apply(world, spell, token, preview, timeout, wait=0.0):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"requested_spell_id": spell, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    fallback = _sacred_override(world, spell)
    override = spell_override(world, spell) or fallback
    effective = override["spell_id"] if override else spell
    if effective not in SPELLS:
        return dict(result, status="not_supported_shield")
    result.update(spell_id=effective, spell_name=SPELLS[effective])

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if effective == ICE_BARRIER and guid != caster:
        return dict(result, status="self_only")
    if guid not in group_healing.group_members(world):
        return dict(result, status="outside_group")
    if not unit.alive():
        return dict(result, status="target_dead")
    if guid != caster:
        position = unit.position()
        if position is None or world.pos is None:
            return dict(result, status="position_unavailable")
        distance = math.dist(world.pos, position)
        bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0, FRIENDLY_RANGE, unit.entry)
        result.update(distance_yards=round(distance, 2), range=bounds)
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")
    if effective == LIFE_COCOON and world.client_catalog is not None:
        form = form_requirements(world, effective)
        result["form_requirements"] = form
        if form["status"] == "unmet":
            return dict(result, status="form_required")
    if effective == POWER_WORD_SHIELD:
        lockout = _weakened_soul(play.combat.snapshot(guid))
        if lockout:
            return dict(result, status="weakened_soul", weakened_soul=lockout)
    sacred = effective in SACRED_SHIELD_SPELLS
    if effective == HOLY_SACRED_SHIELD:
        charges = world.spell_charges.snapshot(spell=effective)["charges"]
        result["charges_before"] = charges
        if charges and charges[0]["available"] == 0 and (preview or charges[0]["source"] == "realm"):
            return dict(result, status="no_charges")
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_session():
        return (world.play is play and world.char_guid == caster and world.map_id == map_id
                and play.pending_worldport is None)

    def shield_aura():
        return auras.observed_aura(play.combat.auras.get(guid, {}), effective, caster)

    prior = shield_aura()
    pulse_before = _active_aura(play, guid, SACRED_ABSORB, caster) if sacred else None
    observe = sacred or (effective == ICE_BARRIER and wait > 0)
    checkpoint = world.combat_log.sequence if observe else None
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True, fallback_override=fallback)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
    if effective == HOLY_SACRED_SHIELD and same_session():
        result["charges_after_cast"] = world.spell_charges.snapshot(spell=effective)["charges"]
    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    def confirmed():
        return (not same_session() or play.objs.get(guid) is not unit
                or auras.observed_change(prior, shield_aura()) is not None)

    play._wait(confirmed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    current = shield_aura()
    status = auras.observed_change(prior, current)
    if status is None:
        return dict(result, status="aura_unconfirmed")
    if sacred:
        observed = _observe_sacred(world, unit, effective, pulse_before, checkpoint, wait, same_session)
        return dict(result, status=status, driver=auras.reported_aura(current), **observed)
    shield = _describe(auras.reported_aura(current), ABSORB_EFFECTS[effective], SPELLS[effective])
    if effective == ICE_BARRIER and wait:
        result["barrier_observation"] = observe_school_absorb(world, unit, current, checkpoint, wait, same_session)
    return dict(result, status=status, shield=shield, weakened_soul=_weakened_soul(play.combat.snapshot(guid)))


def _positive(options, key, default):
    value = float(options.get(key, default))
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"shield {key} must be finite and positive")
    return value


def execute(world, verb, args, positional, options):
    if verb == "shields":
        if len(positional) > 1 or len(args) != len(positional) + len(options) or options.keys() - {"wait"}:
            raise ValueError(STATE_USAGE)
        wait = _positive(options, "wait", 0) if "wait" in options else None
        emit_data(world, "shields", _state(world, positional[0] if positional else "self", wait))
        return

    if (len(positional) != 2 or len(args) != len(positional) + len(options)
            or options.keys() - {"preview", "timeout", "wait"} or options.get("preview", "1") != "1"):
        raise ValueError(SHIELD_USAGE)
    spell, target = positional
    if not spell.isdecimal() or int(spell) not in SPELLS:
        raise ValueError("shield expects 17, 123258, 116849, 11426, 20925, or 148039")
    spell = int(spell)
    sacred = spell in SACRED_SHIELD_SPELLS
    if "wait" in options and spell not in WAIT_SPELLS:
        raise ValueError(SHIELD_USAGE)
    wait = float(options.get("wait", SACRED_WAIT if sacred else 0.0))
    if not math.isfinite(wait) or wait < 0:
        raise ValueError("shield wait must be finite and nonnegative")
    timeout = _positive(options, "timeout", DEFAULT_TIMEOUT)
    emit_data(world, "shield_result", _apply(world, spell, target, "preview" in options, timeout, wait))
