"""Read the Destruction Warlock's Backdraft aura and charges."""

from wowcli.gameplay import auras


SPELL = 117828


def active(world):
    aura = auras.active_self_aura(world, SPELL)
    return auras.reported_aura(aura) if aura is not None else None


def charges(aura):
    return aura["stacks_or_charges"] if aura is not None else 0
