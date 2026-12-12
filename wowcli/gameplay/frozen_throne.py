"""The Frozen Throne's walk-in teleporter in Icecrown Citadel (18414)."""

import math


MAP = 631
TRIGGER = 5718
SPELL = 70860
PAD = 202223


def is_entrance(portal):
    return (portal.source_map == portal.target_map == MAP
            and getattr(getattr(portal, "trigger", None), "id", None) == TRIGGER
            and portal.spell_id == SPELL)


def blocked(world, portal):
    """Check the local pad after the approaches that can activate it."""
    if world.play.in_combat():
        return {"status": "in_combat"}
    if math.dist(world.pos, portal.entrance) > 30:
        return None
    pad = world.play.nearest(PAD, ("go",), pred=lambda obj: math.dist(obj.position(), portal.entrance) <= 5)
    # The raid updates GO_STATE_ACTIVE independently of GO_FLAG_IN_USE.
    if pad is not None and pad.go_state == 1:
        return {"status": "destination_locked", "entry": PAD, "go_state": pad.go_state,
                "required_bosses": ["Professor Putricide", "Blood-Queen Lana'thel", "Sindragosa"]}
    return None
