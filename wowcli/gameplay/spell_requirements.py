"""Build 18414 aura prerequisites, checked against the last visible unit updates."""

import math
import struct
import time

from wowcli.gameplay import control, location


_STATES = {
    1: "defense", 2: "health_below_20_percent", 3: "berserking", 4: "frozen",
    5: "judgement", 7: "hunter_parry", 10: "victory_rush", 12: "faerie_fire",
    13: "health_below_35_percent", 14: "damage_taken", 15: "swiftmend", 16: "deadly_poison",
    17: "enrage", 18: "bleeding", 20: "preparation", 23: "health_above_75_percent",
}

# Base-difficulty effect 262 family masks matched to state checks in this build.
# Keep these pairs available to starter rotations without a local DBC installation.
_OVERRIDES = {5308: (144442, 0), 24275: (31884, 2), 44572: (44544, 0), 111240: (121153, 0)}


def _active(slots, spell, index=None):
    for observed, aura in slots.values():
        if aura["spell_id"] != spell or (index is not None and not aura["effect_mask"] & (1 << index)):
            continue
        duration = aura.get("remaining_ms")
        if duration is None or (time.monotonic() - observed) * 1000 < duration:
            return True
    return False


def state_override(spell, caster_auras):
    pair = _OVERRIDES.get(spell)
    if pair and _active(caster_auras, *pair):
        return pair[0]
    return None


def _observed(combat, obj, kind, key):
    if obj is None:
        return None
    if kind == "state":
        return bool(obj.aura_state & (1 << (key - 1)))
    if _active(combat.auras.get(obj.guid, {}), key):
        return True
    return False if obj.guid in combat.complete_auras else None


def control_requirements(world, spell):
    """Estimate CheckCasterAuras from the caster flags and build 18414 tables."""
    try:
        limits = world.client_catalog.spell_control_limits(spell)
    except (OSError, ValueError, struct.error):
        return {"status": "unavailable"}
    mask = limits.prevention
    usable = [name for name, allowed in (("stunned", limits.usable_stunned),
                                         ("confused", limits.usable_confused),
                                         ("fleeing", limits.usable_feared)) if allowed]
    result = {"prevention_mask": mask, "usable_while": usable,
              "sensitive_to": [name for bit, name in ((1, "silence"), (2, "pacify"), (4, "polymorph"))
                               if mask & bit],
              "ignores_control": limits.ignores_control, "dispel_on_immunity": limits.dispel_on_immunity}
    player = world.play.me()
    if player is None:
        return dict(result, status="unknown")
    flags = player.unit_flags
    active = [name for flag, name in control.CASTER_FLAGS if flags & flag]
    # Some transformations also confuse. Only a matching aura proves polymorph.
    slots = world.play.combat.auras.get(world.char_guid, {})
    if any(effect.get("mechanic") == "polymorph" for _, aura in slots.values()
           for effect in aura.get("control_effects", ())):
        active.append("polymorph")
    result["active"] = active
    if limits.ignores_control:
        return dict(result, status="met")
    reasons = (("silenced", mask & 1), ("pacified", mask & 2), ("polymorph", mask & 4),
               ("stunned", not limits.usable_stunned), ("confused", not limits.usable_confused),
               ("fleeing", not limits.usable_feared))
    reason = next((name for name, blocks in reasons if blocks and name in active), None)
    if reason:
        # Immunity-granting spells can remove a control aura during this check.
        uncertain = limits.dispel_on_immunity or spell in (8143, 108482)
        return dict(result, status="unknown" if uncertain else "unmet",
                    reason="PREVENTED_BY_MECHANIC" if reason == "polymorph" else reason.upper())
    return dict(result, status="met")


def area_requirements(world, spell):
    """Compare the area group from SpellInfo::CheckLocation to the current zone and terrain."""
    catalog = world.client_catalog
    try:
        requirement = catalog.spell_area_group(spell)
    except (OSError, ValueError, struct.error):
        return {"status": "unavailable"}
    if not requirement:
        return {"status": "none"}
    group, allowed = requirement
    # The summoning ritual for quest 25428 also accepts subarea 4861.
    extra = 4861 if spell == 74793 else None
    areas = [{"id": key, "name": location.entry_name(catalog, "area", key)} for key in allowed]
    if extra:
        areas.append({"id": extra, "name": location.entry_name(catalog, "area", extra), "quest_id": 25428})
    result = {"group_id": group, "areas": areas}
    try:
        here = location.current(world)
    except (OSError, ValueError, struct.error):
        return dict(result, status="unknown")
    zone = here["zone_id"]
    area = (here["terrain_area"] or {}).get("id")
    result.update(zone_id=zone, zone_name=here["zone_name"], zone_source=here["zone_source"],
                  terrain_area=here["terrain_area"])
    if zone in allowed:
        return dict(result, status="met", matched_by="zone")
    if area in allowed or (extra and area == extra):
        return dict(result, status="met", matched_by="terrain_area")
    if zone and area:
        return dict(result, status="unmet", reason="INCORRECT_AREA")
    return dict(result, status="unknown")


def aura_requirements(world, spell, target):
    catalog, play = world.client_catalog, world.play
    try:
        checks = catalog.spell_aura_restrictions(spell)
    except (OSError, ValueError, struct.error):
        return {"status": "unavailable", "checks": []}
    results = []
    for side, kind, key, required in checks:
        obj = play.me() if side == "caster" else target
        observed = _observed(play.combat, obj, kind, key)
        if kind == "state":
            name = _STATES.get(key)
        else:
            name = (catalog.lookup("spell", key) or {}).get("name")
        row = {"unit": side, "guid": str(obj.guid) if obj else None,
               "kind": kind, "id": key, "name": name, "required": required,
               "observed": observed, "met": observed == required if observed is not None else None}
        if kind == "state" and side == "target" and required and observed is False:
            buff = state_override(spell, play.combat.auras.get(world.char_guid, {}))
            if buff:
                row.update(met=True, override_aura_id=buff)
        results.append(row)
    status = "met" if results else "none"
    if any(r["met"] is False for r in results):
        status = "unmet"
    elif any(r["met"] is None for r in results):
        status = "unknown"
    return {"status": status, "checks": results}


def _form_mismatch(limits, current, flags):
    # SpellInfo::CheckShapeshift tests explicit forms before generic attributes.
    bit = 1 << (current - 1) if current else 0
    if limits.excluded & bit:
        return "excluded_form"
    if limits.allowed & bit:
        return None
    shifted = not flags & 1
    if shifted and limits.not_shifted:
        return "shapeshifted"
    if flags & 0x400 or (limits.allowed and (shifted or not limits.normal_allowed)):
        return "requires_form"
    return None


def _forms(catalog, mask):
    return [{"id": key, "name": catalog.shapeshift_form(key)[0]}
            for key in range(1, 33) if mask & (1 << (key - 1))]


def _matching_buff(slots, matches):
    return next((spell for spell in sorted(matches) if any(_active(slots, spell, i) for i in matches[spell])), None)


def form_requirements(world, spell):
    player, catalog = world.play.me(), world.client_catalog
    if player is None:
        return {"status": "unknown"}
    current = player.shapeshift_form
    result = {"current": {"id": current}}
    try:
        limits = catalog.spell_form_limits(spell)
        name, flags = catalog.shapeshift_form(current)
        result["current"]["name"] = name
        mismatch = _form_mismatch(limits, current, flags)
        if not (limits.allowed or limits.excluded or limits.not_shifted or limits.stealth or mismatch):
            return dict(result, status="none")
        result.update(forms=_forms(catalog, limits.allowed), excluded=_forms(catalog, limits.excluded),
                      forbids_shapeshift=limits.not_shifted, allows_normal_form=not limits.allowed or limits.normal_allowed,
                      requires_stealth=limits.stealth)
        slots = world.play.combat.auras.get(world.char_guid, {})
        if slots and (mismatch or limits.stealth):
            effects, stealth = catalog.form_effects(spell, {a["spell_id"] for _, a in slots.values()})
            override = _matching_buff(slots, effects)
            if override:
                return dict(result, status="met", override_aura_id=override)
            if limits.stealth:
                result["stealth_aura_id"] = _matching_buff(slots, stealth)
    except (OSError, ValueError, struct.error):
        return dict(result, status="unavailable")
    if mismatch:
        return dict(result, status="unmet", reason=mismatch)
    if limits.stealth and not result.get("stealth_aura_id"):
        if world.char_guid not in world.play.combat.complete_auras:
            return dict(result, status="unknown")
        return dict(result, status="unmet", reason="requires_stealth")
    return dict(result, status="met")


# SpellMgr sets these positioning checks independently of the facing flag.
_BEHIND = {53, 5221, 6785, 21987, 58563}
_IN_FRONT = {12540, 13579, 24698, 28456, 29425, 34940, 36862, 38863, 52743}
_DEATHWING_LIMBS = {56471, 56168, 56846, 56167}


def facing_requirements(world, spell, target, pos):
    """Compare the caster and target's horizontal half-circles without turning."""
    relative = None
    if spell in _BEHIND and target.entry not in _DEATHWING_LIMBS:
        relative = "behind"
    elif spell in _IN_FRONT:
        relative = "front"
    try:
        slots = world.play.combat.auras.get(world.char_guid, {})
        must_face, exception = world.client_catalog.spell_facing(spell, _active(slots, 138106))
    except (OSError, ValueError, struct.error):
        return {"status": "unavailable"}
    result = {"must_face_target": must_face, "required_position": relative}
    if exception:
        result["override_aura_id"] = exception
    if not pos or not world.pos:
        return dict(result, status="unknown")
    dx, dy = pos[0] - world.pos[0], pos[1] - world.pos[1]
    if not (dx or dy) or not all(map(math.isfinite, (dx, dy, world.orientation))):
        return dict(result, status="unknown")

    turn = math.remainder(math.atan2(dy, dx) - world.orientation, math.tau)
    result.update(turn_radians=round(turn, 5), facing_target=abs(turn) <= math.pi / 2)
    heading = getattr(target.spline, "heading_at", None)
    angle = heading(time.time(), target.o) if heading else getattr(target.spline, "o", target.o)
    if angle is not None and math.isfinite(angle):
        other = math.remainder(math.atan2(-dy, -dx) - angle, math.tau)
        result["target_facing_caster"] = abs(other) <= math.pi / 2
    if relative:
        if "target_facing_caster" not in result:
            return dict(result, status="unknown")
        if result["target_facing_caster"] != (relative == "front"):
            return dict(result, status="unmet", reason="NOT_BEHIND" if relative == "behind" else "NOT_INFRONT")
    if must_face and not result["facing_target"]:
        return dict(result, status="unmet", reason="UNIT_NOT_INFRONT")
    return dict(result, status="met" if relative or must_face or exception else "none")
