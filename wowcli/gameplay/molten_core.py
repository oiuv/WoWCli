"""Observe either Warlock Molten Core aura on the active character."""

from wowcli.gameplay import auras


SPELLS = (122355, 140074)


def active(world):
    for spell in SPELLS:
        effect = auras.active_self_aura(world, spell)
        if effect is not None:
            return effect
    return None
