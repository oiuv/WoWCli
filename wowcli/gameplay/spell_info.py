"""Describe a spell and compare its nominal range to a visible unit."""

import math
import struct

from wowcli.gameplay import spell_supplies, targeting
from wowcli.gameplay.spell_overrides import spell_override
from wowcli.gameplay.spell_requirements import (area_requirements, aura_requirements,
                                               facing_requirements, form_requirements)
from wowcli.session import emit_data


SCHOOLS = ("physical", "holy", "fire", "nature", "frost", "shadow", "arcane")


def _bounds(distance, reach, kind, limits, entry):
    # Spell::CheckRange uses 3D center distances and a strict upper bound.
    melee = max(5.0, reach + 4 / 3)
    maximum = melee if kind == 1 else limits["max"] + reach
    minimum = limits["min"] + reach if limits["min"] else 0.
    if kind == 2:
        minimum = 0. if entry == 55294 else melee  # Ultraxion has no ranged dead zone.
    if distance >= maximum:
        status = "too_far"
    elif distance < minimum:
        status = "too_close"
    else:
        status = "in_range"
    return {"status": status, "min_distance": round(minimum, 3), "max_distance_exclusive": round(maximum, 3)}


def target_range(world, spell, target, limits):
    guid = target.guid
    result = {"guid": str(guid)}
    if guid == world.char_guid or (limits and limits["id"] == 1):
        return dict(result, status="not_checked")
    me, pos = world.play.me(), target.position()
    result["facing"] = facing_requirements(world, spell, target, pos)
    if not me or not pos or not world.pos or not limits:
        return dict(result, status="unknown")
    distance = math.dist(world.pos, pos)
    reach = me.combat_reach + target.combat_reach
    if not math.isfinite(distance) or not math.isfinite(reach) or reach < 0:
        return dict(result, status="unknown")
    result.update(distance=round(distance, 3), combined_reach=round(reach, 3))
    for side in ("friendly", "hostile"):
        result[side] = _bounds(distance, reach, limits["type"], limits[side], target.entry)
    friendly, hostile = result["friendly"]["status"], result["hostile"]["status"]
    result["status"] = friendly if friendly == hostile else "depends_on_reaction"
    return result


def execute(world, args, unit_start):
    if not 1 <= len(args) <= 2 or not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
        raise ValueError("usage: spell-info SPELL_ID [NAME_OR_GUID]")
    spell = int(args[0])
    play = world.play
    result = {"spell_id": spell, "known": spell in play.known_spells if play.spellbook_seen else None}
    try:
        data = world.client_catalog.spell_details(spell)
    except (OSError, ValueError, struct.error) as exc:
        emit_data(world, "spell_info", dict(result, status="data_unavailable", reason=str(exc)))
        return
    if data is None:
        emit_data(world, "spell_info", dict(result, status="not_found"))
        return
    result.update(data, status="found", equipment=play.spell_equipment(spell))
    result["schools"] = [name for bit, name in enumerate(SCHOOLS) if data["school_mask"] & (1 << bit)]
    target = targeting.visible_unit(world, args[1]) if len(args) == 2 else None
    result["item_requirements"] = spell_supplies.requirements(world, spell)
    result["area_requirements"] = area_requirements(world, spell)
    result["form_requirements"] = form_requirements(world, spell)
    result["aura_requirements"] = aura_requirements(world, spell, target)
    if target is not None:
        result["target"] = target_range(world, spell, target, data["range"])
    if result["known"]:
        override = spell_override(world, spell)
        result["cost"] = play.combat.spell_costs.estimate_action(world, spell, unit_start, override)
        result["cooldowns"] = play.combat.cooldown_snapshot(world.char_guid, spell_id=spell)
        if override:
            replacement = override["spell_id"]
            try:
                description = world.client_catalog.spell_details(replacement)
            except (OSError, ValueError, struct.error):
                description = None
            override["name"] = description["name"] if description else None
            override["equipment"] = play.spell_equipment(replacement)
            override["item_requirements"] = spell_supplies.requirements(world, replacement)
            override["area_requirements"] = area_requirements(world, replacement)
            override["form_requirements"] = form_requirements(world, replacement)
            override["aura_requirements"] = aura_requirements(world, replacement, target)
            if description:
                for key in ("passive", "base_cast_ms", "base_duration_ms", "range"):
                    override[key] = description[key]
                if target is not None:
                    override["target"] = target_range(world, replacement, target, description["range"])
            override["cooldowns"] = play.combat.cooldown_snapshot(world.char_guid, spell_id=replacement)
            result["override"] = override
    emit_data(world, "spell_info", result)
