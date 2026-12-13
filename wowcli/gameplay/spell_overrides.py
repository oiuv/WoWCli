"""Predict active action-bar replacements without changing the outgoing spell."""

import struct
import time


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
