"""Observations of dynamic AreaTrigger world objects in build 18414."""

import math


CASTER = 0x008
DURATION = 0x00A
SPELL_ID = 0x00B


def describe(area):
    duration = area.u32(DURATION)
    return {"spell_id": area.u32(SPELL_ID), "caster_guid": str(area.u64(CASTER)),
            "duration_ms": duration - 2**32 if duration >= 2**31 else duration}


def at(play, spell_id, anchor):
    for area in play.objs.values():
        if area.kind == "area-trigger" and area.u32(SPELL_ID) == spell_id:
            position = area.position()
            if position is not None and math.dist(position, anchor) <= 6.0:
                return area
    return None
