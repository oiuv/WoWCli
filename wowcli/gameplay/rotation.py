"""Starter class rotations and their spell selection rules for build 18414."""

import math
import struct
import time

from wowcli.gameplay import character_stats, targeting
from wowcli.gameplay.control import (
    UNIT_FLAG_CONFUSED, UNIT_FLAG_FLEEING, UNIT_FLAG_PACIFIED, UNIT_FLAG_SILENCED, UNIT_FLAG_STUNNED,
)
from wowcli.gameplay.spell_info import range_bounds
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.gameplay.spell_requirements import control_requirements, state_override


RANGED_CLASSES = {3, 5, 7, 8, 9, 11}
MELEE_RANGE = 4.5
SPELL_RANGE = 29.0


# A simple starter rotation per class (ChrClasses id): (spellId, kind, castSeconds, cooldownSeconds).
# kind: m = melee (5 yd), r = ranged (30 yd), dot = ranged, re-applied after `cooldown` on the same target,
# heal = self-heal at low health, auto = start once per target (Auto Shot).
# Only spells the character knows (SMSG_INITIAL_SPELLS /
# SMSG_LEARNED_SPELL) are used; a failed cast (SMSG_CAST_FAILED) backs the spell off for a few seconds.
# rage costs (5.4.8) of the warrior rotation spells that spend rage; UF_UNIT_POWER holds rage x10
WARRIOR_RAGE_COST = {78: 30, 1464: 25, 5308: 30, 6343: 20}

MONK_CHI_COST = {107428: 2, 100784: 2, 100787: 1}

CLASS_ROTATIONS = {
    1: [(12294, "m", 0, 6), (23881, "m", 0, 4.5), (23922, "m", 0, 6), (34428, "m", 0, 2), (6572, "m", 0, 9),
        (20243, "m", 0, 1.5), (5308, "m", 0, 1.5), (78, "m", 0, 1.5), (88161, "m", 0, 1.5), (1464, "m", 0, 1.5)],
    2: [(35395, "m", 0, 4.5), (20271, "r", 0, 6), (24275, "r", 0, 6), (53595, "m", 0, 4.5), (85256, "m", 0, 1.5),
        (879, "r", 0, 15)],
    3: [(75, "auto", 0, 0), (34026, "r", 0, 6), (53351, "r", 0, 10), (3044, "r", 0, 1.5), (77767, "r", 2.0, 1.5),
        (56641, "r", 2.0, 1.5)],
    4: [(2098, "m", 0, 1.5), (111240, "m", 0, 1.5), (1329, "m", 0, 1.5),
        (84617, "m", 0, 1.5), (1752, "m", 0, 1.5)],
    5: [(589, "dot", 0, 15), (8092, "r", 1.5, 8), (47540, "r", 2.0, 9), (14914, "r", 1.5, 10), (15407, "r", 3.0, 1.5),
        (585, "r", 1.5, 1.5)],
    6: [(45477, "r", 0, 3), (45462, "m", 0, 3), (49998, "m", 0, 3), (55050, "m", 0, 3), (49020, "m", 0, 3),
        (49143, "m", 0, 1.5), (47541, "r", 0, 1.5)],
    7: [(8050, "dot", 0, 18), (73899, "m", 0, 8), (17364, "m", 0, 8), (8042, "r", 0, 6), (51505, "r", 2.0, 8),
        (403, "r", 2.0, 1.5)],
    8: [(2136, "r", 0, 8), (30455, "r", 0, 1.5), (44614, "r", 2.75, 1.5), (133, "r", 2.25, 1.5), (116, "r", 2.0, 1.5),
        (30451, "r", 2.25, 1.5)],
    9: [(172, "dot", 0, 18), (348, "dot", 1.5, 15), (29722, "r", 2.0, 1.5), (686, "r", 2.0, 1.5), (77799, "r", 0, 1.5)],
    10: [(115072, "heal", 0, 15), (107428, "m", 0, 8), (100784, "m", 0, 1.5),
         (100787, "m", 0, 1.5), (100780, "m", 0, 1.5)],
    11: [(8921, "dot", 0, 15), (2912, "r", 2.7, 1.5), (5176, "r", 2.0, 1.5)],
}


# SpellAuraRestrictions.dbc, build 18414. TargetAuraState 2 is below 20%,
# state 13 is below 35%. UNIT_FIELD_AURA_STATE bits start at state 1.
_TARGET_STATES = {5308: 2, 24275: 2, 53351: 2, 111240: 13}


# SpellAuraRestrictions.dbc: states 5 (Judgment) and 10 (Victory Rush).
_CASTER_STATES = {20271: 1 << (5 - 1), 34428: 1 << (10 - 1)}


def rotation_actions(play):
    """Use each effective action once, keeping the earliest learned button's priority."""
    if play.char_class == 1 and 6343 in play.known_spells:
        yield 6343, 6343, "area", 0, 6
    entries = CLASS_ROTATIONS.get(play.char_class, ())
    by_id = {row[0]: row for row in entries}
    seen = set()
    for row in entries:
        requested = row[0]
        if requested not in play.known_spells:
            continue
        override = spell_override(play.w, requested)
        actual = override["spell_id"] if override else requested
        if actual in seen:
            continue
        seen.add(actual)
        # For example, Corruption is instant, but Immolate has its own cast and refresh times.
        yield requested, actual, *by_id.get(actual, row)[1:]


def finish_cast(play, spell, completed):
    """A cast-time spell's individual recovery starts when the realm executes it."""
    if not any(row[0] == spell for row in CLASS_ROTATIONS.get(play.char_class, ())):
        return
    try:
        duration = play.w.client_catalog.spell_recovery_ms(spell)
    except (OSError, ValueError, struct.error):
        return
    if duration:
        play.spell_cd[spell] = max(play.spell_cd.get(spell, 0.), completed + duration / 1000)


def start_cooldown(play, spell, started, seconds):
    """Keep a spell's own rotation delay separate from its shared category."""
    # The cast result may have arrived during the rotation's failure check.
    play.spell_cd[spell] = max(play.spell_cd.get(spell, 0.), started + max(seconds, .5))
    try:
        recovery = play.w.client_catalog.spell_category_recovery
        group = recovery(spell)
        if not group or not group[0]:
            return
        category, duration = group
        until = started + duration / 1000
        for other, *_ in CLASS_ROTATIONS.get(play.char_class, ()):
            if other == spell or other not in play.known_spells:
                continue
            sibling = recovery(other)
            if sibling and sibling[0] == category:
                play.spell_cd[other] = max(play.spell_cd.get(other, 0.), until)
    except (OSError, ValueError, struct.error):
        # Extracted tables are optional for the built-in rotation.
        return


def power_ready(world, spell, unit_start):
    """Apply observed costs before spending, including temporary free casts."""
    play = world.play
    if play.char_class == 1:
        if spell not in WARRIOR_RAGE_COST:
            return True
        estimate = play.combat.spell_costs.estimate(world, spell, unit_start)
        # Keep the starter rage thresholds when client tables are missing.
        cost = estimate.get("cost", WARRIOR_RAGE_COST[spell] * 10)
        player = play.me()
        return player is None or player.u32(unit_start + 0x01A) >= cost
    if play.char_class not in CLASS_ROTATIONS:
        return True
    estimate = play.combat.spell_costs.estimate(world, spell, unit_start)
    if play.char_class == 10 and spell in MONK_CHI_COST:
        # Slot 4 holds actual Chi even when the stance changes the primary resource.
        # An initial zero may be absent. Keep the base costs without client data.
        player = play.me()
        chi = player.u32(unit_start + 0x01A + 4) if player else 0
        return chi >= estimate.get("cost", MONK_CHI_COST[spell])
    if estimate.get("power_type") == 9 and "cost" in estimate:
        # An initial zero balance may be omitted until the first generator.
        return (estimate["current"] or 0) >= estimate["cost"]
    # Keep unknown costs eligible, including runes before the first full report.
    return estimate.get("power_type") not in (0, 2, 3, 5, 6) or estimate.get("sufficient") is not False


def caster_ready(spell, caster_state):
    required = _CASTER_STATES.get(spell)
    return required is None or bool(caster_state & required)


def target_ready(spell, target_state, caster_auras):
    """Choose a starter rotation spell using the last state sent by the realm."""
    required = _TARGET_STATES.get(spell)
    if required is None or target_state & (1 << (required - 1)):
        return True
    return state_override(spell, caster_auras) is not None


def control_pause(play):
    """Check live flags each tick. A control effect can end before its aura timer."""
    player = play.me()
    flags = player.unit_flags if player is not None else 0
    if flags & UNIT_FLAG_STUNNED:
        return "stunned"
    if flags & UNIT_FLAG_FLEEING:
        return "fleeing"
    if flags & UNIT_FLAG_CONFUSED:
        return "confused"
    # Control messages and unit flags can arrive on different updates.
    if play.control.movement.suspended(play.w):
        return "movement_locked"
    return None


def pacified(play):
    actor = play.me()
    return actor is not None and bool(actor.unit_flags & UNIT_FLAG_PACIFIED)


def prevention(play, spell):
    """Only suppress actions that the current flags and spell data both rule out."""
    actor = play.me()
    if actor is None or not actor.unit_flags & (UNIT_FLAG_SILENCED | UNIT_FLAG_PACIFIED):
        return None
    check = control_requirements(play.w, spell)
    if check["status"] == "unmet" and check["reason"] in ("SILENCED", "PACIFIED"):
        return check["reason"].lower()
    return None


def _pause(play, now):
    if reason := control_pause(play):
        return reason, None
    active = play.cast_control.active
    if active:
        remaining = active.remaining_ms()
        if remaining > 0:
            return "casting", remaining
    if play.gcd_until > now:
        return "rotation_delay", math.ceil((play.gcd_until - now) * 1000)
    return None, None


def recovery(play, spell, now):
    """Allow the rotation to wait on casts made outside its own action loop."""
    until = play.spell_cd.get(spell, 0)
    if until > now:
        return "spell_delay", math.ceil((until - now) * 1000)
    timer = play.combat.blocking_cooldown(play.w.char_guid, spell_id=spell,
                                          catalog=play.w.client_catalog, include_spell_estimates=True)
    if timer:
        if timer.get("global_cooldown"):
            return "global_cooldown", timer["remaining_ms"]
        return ("estimated_cooldown" if timer.get("estimated") else "cooldown"), timer.get("remaining_ms")
    return None


def charge_range(play, target, distance):
    """SpellRange 95 in build 18414. Charge uses the sum of both combat reaches."""
    player = play.me()
    if not player:
        return {"status": "unknown"}
    reach = player.combat_reach + target.combat_reach
    if not math.isfinite(distance) or not math.isfinite(reach) or reach < 0:
        return {"status": "unknown"}
    bounds = range_bounds(distance, reach, 0, {"min": 8., "max": 25.}, target.entry)
    return dict(bounds, combined_reach=round(reach, 3))


def opening_swing(play, target, distance, unit_start):
    """A swing can finish a weak creature before the realm processes a spell."""
    if (play.char_class in RANGED_CLASSES or distance > MELEE_RANGE or target.kind != "unit"
            or not target.health or pacified(play)):
        return None
    player = play.me()
    minimum = character_stats.main_hand_minimum(player, unit_start) if player else None
    if minimum is not None and 0 < target.health <= minimum:
        return {"target_health": target.health, "main_hand_min": round(minimum, 3), "wait_ticks": 1}
    return None


def warrior_opener(play, target, distance, opening):
    """Try one opener, returning the successful spell ID so the caller can recheck range."""
    now = time.time()
    if play.gcd_until > now or control_pause(play):
        return None
    if (100 in play.known_spells and charge_range(play, target, distance)["status"] == "in_range"
            and not prevention(play, 100) and not recovery(play, 100, now)):
        play.face(target.position())
        play.w.set_selection(target.guid)
        play.w.cast(100, target.guid)
        result = play._cast_result(100, now, 0.8)
        play.spell_cd[100] = now + (20.0 if result is None else 3.0)
        if result is None:
            play.w.pump(0.8)
            return 100
        if control_pause(play):
            return None
    now = time.time()
    if (opening and 6673 in play.known_spells and now - getattr(play, "_bshout_t", 0) > 110
            and not prevention(play, 6673) and not recovery(play, 6673, now)):
        play.w.cast(6673)
        if play._cast_result(6673, now, 0.6) is None:
            play._bshout_t = now
            play.gcd_until = max(play.gcd_until, now + 1.5)
            return 6673
    return None


def _check(play, target, distance, unit_start, now, action):
    requested, spell, kind, _, _ = action
    actor = play.w.char_guid
    player = play.me()
    if reason := prevention(play, spell):
        return reason, None
    if spell in (2098, 32645) and not play.combo_points.points_for(actor, target.guid):
        return "combo_points", None
    if wait := recovery(play, spell, now):
        return wait
    if kind == "area":
        pos = play.w.pos
        if not pos or sum(1 for a in play.attackers() if a.position() and math.dist(a.position(), pos) <= 8) < 2:
            return "too_few_attackers", None
    if not caster_ready(spell, player.aura_state if player else 0):
        return "caster_state", None
    if not target_ready(spell, target.aura_state, play.combat.auras.get(actor, {})):
        return "target_state", None
    if kind == "heal":
        if not player or not player.max_health or 100 * player.health >= 55 * player.max_health:
            return "health_threshold", None
    elif kind != "area" and distance > (MELEE_RANGE if kind == "m" else SPELL_RANGE) + 0.5:
        return "out_of_range", None
    if kind == "auto" and target.guid in play.auto_shot:
        return "already_repeating", None
    if kind == "dot":
        until = play.dot_until.get((spell, target.guid), 0)
        if until > now:
            return "refresh_delay", math.ceil((until - now) * 1000)
    if kind != "auto" and not power_ready(play.w, requested, unit_start):
        return "resource", None
    if play.spell_equipment(spell)["status"] == "mismatch":
        return "equipment", None
    return None, None


def decisions(play, target, distance, unit_start, now):
    """Evaluate lazily so combat stops checking once the selected spell is sent."""
    for action in rotation_actions(play):
        reason, remaining = _check(play, target, distance, unit_start, now, action)
        yield action, reason, remaining


def step(play, target, distance, unit_start):
    now = time.time()
    if _pause(play, now)[0]:
        return None
    for action, reason, _ in decisions(play, target, distance, unit_start, now):
        if reason:
            continue
        requested, spell, kind, cast_s, cd_s = action
        started = time.time()
        if kind == "area":
            # Retain the warrior's fallback to a single-target spell after a failed Thunder Clap.
            play.w.cast(requested)
            result = play._cast_result(spell, started, 0.5)
            play.spell_cd[spell] = started + (cd_s if result is None else 2.5)
            if result is not None:
                continue
            play.gcd_until = started + 1.5
            return "cast", spell
        play.w.cast(requested, play.w.char_guid if kind == "heal" else target.guid)
        if kind == "auto":
            # Own the repeat before waiting. A command timeout can interrupt the wait.
            play.auto_repeat.start_rotation(play, spell, target.guid)
        result = play._cast_result(spell, started, max(0.35, cast_s + 0.35), requested)
        if result is None:
            start_cooldown(play, spell, started, cd_s)
            play.gcd_until = started + (0.2 if kind == "auto" else 1.5)
            if kind == "dot":
                play.dot_until[(spell, target.guid)] = started + cd_s
            return "cast", spell
        backoff = {70: 1.5, 88: 2.5, 100: 1.0, 50: 1.0, 138: 0.5}.get(result, 5.0)
        play.spell_cd[spell] = time.time() + backoff
        if kind == "auto":
            play._stop_repeat(target.guid)
        return "fail", spell, result
    return None


def preview(world, args, unit_start):
    """Read the same per-spell decisions as step(), without selecting, moving or casting."""
    if len(args) != 1:
        raise ValueError("usage: rotation-preview [NAME_OR_GUID]")
    target = targeting.visible_unit(world, args[0])
    if target.guid == world.char_guid:
        raise ValueError("choose a different unit for rotation-preview")
    play = world.play
    now = time.time()
    position = target.position()
    result = {"class_id": play.char_class, "target_guid": str(target.guid), "distance": None,
              "selected_spell_id": None, "actions": [], "request_sent": False}
    if position and world.pos:
        distance = math.dist(world.pos, position)
        if math.isfinite(distance):
            result["distance"] = round(distance, 3)
    if play.me() is None or not play.spellbook_seen or not play.char_class:
        return dict(result, status="unavailable", reason="player_state")
    if play.is_dead():
        return dict(result, status="unavailable", reason="dead")
    if not target.alive() or not target.attackable():
        return dict(result, status="unavailable", reason="invalid_target")
    if result["distance"] is None:
        return dict(result, status="unavailable", reason="position")
    if play.char_class == 1 and 100 in play.known_spells:
        result["charge_range"] = charge_range(play, target, distance)
    pause, wait = _pause(play, now)
    if pause:
        return dict(result, status="waiting", reason=pause, remaining_ms=wait)
    if swing := opening_swing(play, target, distance, unit_start):
        result["opening_swing"] = swing
    for action, reason, remaining in decisions(play, target, distance, unit_start, now):
        requested, spell, kind, _, _ = action
        selected = reason is None and result["selected_spell_id"] is None
        if selected:
            result["selected_spell_id"] = spell
        result["actions"].append({"spell_id": spell, "requested_spell_id": requested,
                                   "kind": {"m": "melee", "r": "ranged"}.get(kind, kind),
                                   "status": "selected" if selected else "skipped" if reason else "eligible",
                                   "reason": reason, "remaining_ms": remaining})
    if result["selected_spell_id"] is None:
        return dict(result, status="none", reason="no_eligible_spell" if result["actions"] else "no_learned_spell")
    return dict(result, status="selected")
