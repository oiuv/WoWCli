"""Predict active action-bar replacements without changing the outgoing spell."""

import struct
import time


# SpellMgr::LoadSpellInfoStore appends these class and glyph replacements
# after SpecializationSpells.dbc and Talent.dbc. Only learned IDs qualify.
_CLASS_SPELLS = {
    688: 112866, 697: 112867, 691: 112869, 712: 112868, 30146: 112870,
    18540: 112927, 1122: 112921, 26573: 116467, 105174: 123194,
    105361: 31801, 686: 112092,
}


def _learned_override(world, spell_id):
    known = getattr(world.play, "known_spells", ())
    catalog = getattr(world, "client_catalog", None)
    if spell_id not in known or catalog is None:
        return None
    try:
        choices = getattr(catalog, "learned_replacements", {}).get(spell_id, ())
        for replacement, source in choices:
            if replacement in known:
                return (replacement, source) if catalog.has_spell(replacement) else None
        extra = _CLASS_SPELLS.get(spell_id)
        if extra and extra in known and catalog.has_spell(extra):
            return extra, "class"
    except (OSError, ValueError, struct.error):
        return None
    return None


def spell_override(world, spell_id):
    """Resolve in the same two stages as the realm's HandleCastSpellOpcode."""
    learned = _learned_override(world, spell_id)
    effective = learned[0] if learned else spell_id
    swap = action_bar_override(world, effective)
    if swap and swap[0] != effective:
        result = {"spell_id": swap[0], "override_aura_id": swap[1]}
        if learned:
            result.update(learned_spell_id=effective, override_source=learned[1])
        return result
    if learned:
        return {"spell_id": effective, "override_source": learned[1]}
    return None


def action_bar_override(world, spell_id):
    """Return one unambiguous (replacement, aura) pair for the local player."""
    catalog = getattr(world, "client_catalog", None)
    combat = getattr(world.play, "combat", None)
    if not hasattr(catalog, "action_bar_effects") or not hasattr(combat, "auras"):
        return None
    slots = combat.auras.get(world.char_guid, {})
    if not slots:
        return None
    now = time.monotonic()
    matches = set()
    try:
        effects = catalog.action_bar_effects(spell_id, {a["spell_id"] for _, a in slots.values()})
        for seen, aura in slots.values():
            remaining = aura.get("remaining_ms")
            if remaining is not None and (now - seen) * 1000 >= remaining:
                continue
            for index in effects.get(aura["spell_id"], ()):
                amounts = aura.get("effect_amounts", ())
                if not aura.get("effect_mask", 0) & (1 << index) or index >= len(amounts):
                    continue
                # The realm sends the active amount, which can differ from DBC base points.
                value = float(amounts[index])
                if value.is_integer() and 0 < value <= 0xFFFFFFFF and catalog.has_spell(int(value)):
                    matches.add((int(value), aura["spell_id"]))
    except (OSError, ValueError, struct.error):
        return None
    return next(iter(matches)) if len(matches) == 1 else None
