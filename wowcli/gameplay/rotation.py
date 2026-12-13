"""Starter class rotations and their spell selection rules for build 18414."""

import struct
import time

from wowcli.gameplay.spell_overrides import spell_override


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
    4: [(2098, "m", 0, 1.5), (1329, "m", 0, 1.5), (84617, "m", 0, 1.5), (1752, "m", 0, 1.5)],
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


# SpellAuraRestrictions.dbc, build 18414. TargetAuraState 2 is the server's
# below-20% flag. Bits in UNIT_FIELD_AURA_STATE are indexed from state 1.
_LOW_HEALTH = 1 << (2 - 1)
_LOW_HEALTH_SPELLS = {5308, 24275, 53351}  # Execute, Hammer of Wrath, Kill Shot
# SpellEffect.dbc: SPELL_AURA_ABILITY_IGNORE_AURASTATE, spell and effect index.
_OVERRIDES = {5308: (144442, 0), 24275: (31884, 2)}  # Death Sentence, Avenging Wrath


# SpellAuraRestrictions.dbc: states 5 (Judgment) and 10 (Victory Rush).
_CASTER_STATES = {20271: 1 << (5 - 1), 34428: 1 << (10 - 1)}


def rotation_actions(play, target_guid=None):
    """Use each effective action once, keeping the earliest learned button's priority."""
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
        if actual in (2098, 32645) and not play.combo_points.points_for(play.w.char_guid, target_guid):
            continue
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
    if spell not in _LOW_HEALTH_SPELLS or target_state & _LOW_HEALTH:
        return True
    if spell not in _OVERRIDES:
        return False
    buff, index = _OVERRIDES[spell]
    for observed, aura in caster_auras.values():
        if aura["spell_id"] != buff or not aura["effect_mask"] & (1 << index):
            continue
        duration = aura["remaining_ms"]
        if duration is None or (time.monotonic() - observed) * 1000 < duration:
            return True
    return False
