"""Apply a paladin's protection or sacrifice and verify the resulting aura."""

import math
import time

from wowcli.gameplay import spell_info, targeting
from wowcli.session import emit_data


PROTECTION = 1022
SACRIFICE = 6940
FORBEARANCE = 25771
SACRIFICE_GLYPH = 1068
SPELLS = {"protection": (PROTECTION, "Hand of Protection"), "sacrifice": (SACRIFICE, "Hand of Sacrifice")}
FRIENDLY_RANGE = {"min": 0.0, "max": 40.0}
DEFAULT_TIMEOUT = 5.0
USAGE = "usage: paladin-hand protection|sacrifice TARGET_GUID|NAME|@party1|self [preview=1] [timeout=SECONDS]"


def _active(combat, guid):
    state = combat.snapshot(guid)
    return [aura for aura in state["auras"] if aura["remaining_ms"] != 0], state["aura_baseline_received"]


def _sacrifice_mode(play):
    layout = play.talent_layout
    if layout is None or layout.active_group is None:
        return "unknown"
    equipped = layout.groups[layout.active_group].glyph_ids
    return "damage_reduction" if SACRIFICE_GLYPH in equipped else "damage_transfer"


def _from_caster(combat, guid, caster, spells):
    active, _ = _active(combat, guid)
    slots = combat.auras.get(guid, {})
    return {aura["spell_id"]: (slots[aura["slot"]][0], aura) for aura in active
            if aura["spell_id"] in spells and aura["caster_guid"] == str(caster)}


def _run(world, action, token, preview, timeout):
    play, caster, map_id = world.play, world.char_guid, world.map_id
    spell, name = SPELLS[action]
    result = {"preview": preview, "request_sent": False, "spell_id": spell, "spell_name": name}
    me = play.me()
    if (me is None or map_id is None or play.pending_worldport is not None
            or play.is_dead() or play.on_taxi() or world._mguid() != caster):
        return dict(result, status="unavailable")
    if spell not in play.known_spells:
        return dict(result, status="spell_not_learned" if play.spellbook_seen else "spellbook_unavailable")

    guid = targeting.resolve(world, token)
    unit = play.objs.get(guid)
    if unit is None or unit.kind != "player":
        return dict(result, status="target_not_visible")
    result["target_guid"] = str(guid)
    if guid == caster:
        if spell == SACRIFICE:
            return dict(result, status="self_target")
        result["target_name"] = world.char_name
    else:
        group = world.party.group
        member = next((row for row in group["members"] if row["guid"] == str(guid)), None) if group else None
        if member is None:
            return dict(result, status="outside_group")
        result["target_name"] = member["name"]
        if not unit.alive():
            return dict(result, status="target_dead")
        position = unit.position()
        if world.pos is None or position is None:
            return dict(result, status="position_unavailable")
        distance = math.dist(world.pos, position)
        bounds = spell_info.range_bounds(distance, me.combat_reach + unit.combat_reach, 0, FRIENDLY_RANGE, unit.entry)
        result.update(distance_yards=round(distance, 2), range=bounds)
        if bounds["status"] != "in_range":
            return dict(result, status="out_of_range")

    expected = (spell, FORBEARANCE) if spell == PROTECTION else (spell,)
    if spell == PROTECTION:
        active, baseline = _active(play.combat, guid)
        result["target_aura_baseline_received"] = baseline
        lockout = next((aura for aura in active if aura["spell_id"] == FORBEARANCE), None)
        if lockout:
            return dict(result, status="forbearance", forbearance=lockout)
    else:
        result["sacrifice_mode"] = _sacrifice_mode(play)

    if preview:
        cooldown = play.combat.blocking_cooldown(caster, spell_id=spell, catalog=world.client_catalog,
                                                 include_spell_estimates=True)
        return (dict(result, status="cooldown", cooldown=cooldown) if cooldown
                else dict(result, status="ready"))

    before = _from_caster(play.combat, guid, caster, expected)
    deadline = time.monotonic() + timeout
    cast = world.casts.run(world, spell, guid, timeout, check_cooldown=True)
    result.update(cast=cast, request_sent=cast["status"] != "cooldown")

    def same_session():
        return world.play is play and world.char_guid == caster and world.map_id == map_id

    if not same_session():
        return dict(result, status="session_changed")
    if cast["status"] != "executed":
        return dict(result, status=cast["status"])
    if str(guid) not in cast["hits"]:
        return dict(result, status="target_not_hit")

    applied = {}

    def observed():
        if not same_session() or play.objs.get(guid) is not unit:
            return True
        for key, (stamp, aura) in _from_caster(play.combat, guid, caster, expected).items():
            if key not in before or stamp != before[key][0]:
                applied[key] = aura
        return len(applied) == len(expected)

    play._wait(observed, max(0.0, deadline - time.monotonic()), step=0.05)
    if not same_session():
        return dict(result, status="session_changed")
    if play.objs.get(guid) is not unit:
        return dict(result, status="target_left_view")
    result["auras"] = [applied[key] for key in expected if key in applied]
    if spell not in applied:
        return dict(result, status="aura_unconfirmed")
    if spell == SACRIFICE:
        amounts = applied[spell]["effect_amounts"]
        if len(amounts) >= 3:
            # The aura sends effect 0 as split damage and effect 2 as damage taken.
            result.update(damage_transfer_pct=amounts[0], damage_reduction_pct=max(0.0, -amounts[2]))
    if spell == PROTECTION and FORBEARANCE not in applied:
        return dict(result, status="forbearance_unconfirmed")
    return dict(result, status="applied")


def execute(world, args, positional, options):
    if (len(positional) != 2 or positional[0] not in SPELLS or len(args) != len(positional) + len(options)
            or set(options) - {"preview", "timeout"} or options.get("preview", "1") != "1"):
        raise ValueError(USAGE)
    timeout = float(options.get("timeout", DEFAULT_TIMEOUT))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("paladin-hand timeout must be finite and positive")
    emit_data(world, "paladin_hand", _run(world, *positional, "preview" in options, timeout))
