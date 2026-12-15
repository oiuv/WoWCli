"""Apply allied damage shields and observe capacities sent by the realm."""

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
SPELLS = {POWER_WORD_SHIELD: "Power Word: Shield", 123258: "Power Word: Shield", LIFE_COCOON: "Life Cocoon"}
ABSORB_EFFECTS = {spell: ((0, "school"),) for spell in (*SPELLS, spirit_shell.SHIELD)}
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 6.0
SHIELD_USAGE = "usage: shield SPELL_ID NAME_OR_GUID|@party1|self [preview=1] [timeout=SECONDS]"
STATE_USAGE = "usage: shields [NAME_OR_GUID|@party1|self] [wait=SECONDS]"
COMMANDS = {"shield", "shields"}


def _capacity(aura, index):
    amounts = aura["effect_amounts"]
    if index < len(amounts) and aura["effect_mask"] & (1 << index):
        amount = amounts[index]
        if math.isfinite(amount) and amount >= 0:
            return int(amount)
    return None


def _describe(aura, effects, name):
    return dict(aura, name=name, absorb_effects=[
        {"index": index, "kind": kind, "remaining_absorb": _capacity(aura, index)}
        for index, kind in effects if aura["effect_mask"] & (1 << index)
    ])


def _weakened_soul(state):
    return next((aura for aura in state["auras"] if aura["spell_id"] == WEAKENED_SOUL
                 and aura["remaining_ms"] != 0), None)


def _effect_spells(world):
    if not world.play.spellbook_seen:
        return []
    spells = []
    for spell in sorted(world.play.known_spells.intersection(SPELLS)):
        override = spell_override(world, spell)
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
        return {"aura_baseline_received": state["aura_baseline_received"], "shields": shields,
                "weakened_soul": _weakened_soul(state)}

    def signature(view):
        shields = [(row["spell_id"], row["caster_guid"], row["slot"],
                    tuple((effect["index"], effect["remaining_absorb"]) for effect in row["absorb_effects"]))
                   for row in view["shields"]]
        lockout = view["weakened_soul"]
        return (view["aura_baseline_received"], shields, lockout["slot"] if lockout else None)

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


def _apply(world, spell, token, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    result = {"requested_spell_id": spell, "preview": preview, "request_sent": False}
    me = play.me()
    if (me is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")
    override = spell_override(world, spell)
    effective = override["spell_id"] if override else spell
    if effective not in SPELLS:
        return dict(result, status="not_supported_shield")
    result.update(spell_id=effective, spell_name=SPELLS[effective])

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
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
    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=effective, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return dict(result, status="cooldown", cooldown=cooldown) if cooldown else dict(result, status="ready")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    def shield_aura():
        return auras.observed_aura(play.combat.auras.get(guid, {}), effective, caster)

    prior = shield_aura()
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")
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
    shield = _describe(auras.reported_aura(current), ABSORB_EFFECTS[effective], SPELLS[effective])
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
            or options.keys() - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(SHIELD_USAGE)
    spell, target = positional
    if not spell.isdecimal() or int(spell) not in SPELLS:
        raise ValueError("shield expects 17, 123258, or 116849")
    timeout = _positive(options, "timeout", DEFAULT_TIMEOUT)
    emit_data(world, "shield_result", _apply(world, int(spell), target, "preview" in options, timeout))
