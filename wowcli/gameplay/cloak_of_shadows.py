"""Observe the rogue's Cloak of Shadows and its brief immunity separately."""

import time

from wowcli.gameplay import auras, damage_observation


SPELL = 31224
BRIEF_IMMUNITY = 81549
GLYPH, GLYPH_AURA = 734, 63269
SPELL_MISSES = ("MISS", "RESIST", "IMMUNE", "IMMUNE2")


def preview(world):
    layout = world.play.talent_layout
    if auras.active_self_aura(world, GLYPH_AURA) is not None:
        glyph = True
    elif layout is not None and layout.active_group is not None:
        glyph = GLYPH in layout.groups[layout.active_group].glyph_ids
    else:
        glyph = None
    return {"glyph_active": glyph, "expected_physical_reduction_pct": 40 * glyph if glyph is not None else None,
            "base_duration_ms": 5000, "base_immunity_duration_ms": 1000}


def confirm(world, result, unit, applied, brief_before, harmful_before, started, deadline, checkpoint, wait,
            context_status):
    brief = None

    def find_brief():
        nonlocal brief
        if context_status():
            return True
        current = auras.active_self_aura(world, BRIEF_IMMUNITY)
        if auras.observed_change(brief_before, current) is not None:
            brief = current
        return brief is not None

    # The triggered aura can arrive just after the longer cloak aura.
    world.play._wait(find_brief, min(0.4, max(0.0, deadline - time.monotonic())), step=0.05)
    if status := context_status():
        return dict(result, status=status)

    aura = result["aura"]
    amounts = aura["effect_amounts"]
    physical = amounts[2] if len(amounts) > 2 and aura["effect_mask"] & 4 else None
    result["observed_physical_reduction_pct"] = -physical if physical is not None and physical <= 0 else None
    result["brief_immunity"] = ({"status": "applied", "aura": auras.reported_aura(brief)}
                                if brief is not None else {"status": "unconfirmed", "aura": None})
    result["harmful_auras_removed"] = damage_observation.removed_auras(world.play, unit.guid, harmful_before, started)
    if wait:
        first_stamp = min(applied[1], brief[1]) if brief is not None else applied[1]
        result["spell_outcomes"] = damage_observation.observe_spell_misses(
            world, unit, applied, checkpoint, wait, context_status, SPELL_MISSES, first_stamp=first_stamp)
    return result
