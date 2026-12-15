"""Spell viewpoints from the character's own build 18414 update fields."""

import math

from wowcli.gameplay.cast_control import CHANNEL_OBJECT_FIELD, CHANNEL_SPELL_FIELD
from wowcli.gameplay.dynamic_objects import CASTER, SPELL


FAR_SIGHT = 0x1341
FOCUS = 0x471  # PLAYER_FIELD_FARSIGHT_OBJECT, UNIT_END + 0x3D1
DYNAMIC_OBJECT = 0xF10
MIND_VISION = 2096
SCOUT_SPELLS = (6196, 6197, MIND_VISION)  # Far Sight, Eagle Eye, Mind Vision


def sync(world, previous, current):
    # Only acknowledge spell objects. A vehicle or a possessed unit can
    # occupy the same field and controls its own visibility.
    if previous == current:
        return
    if current >> 52 == DYNAMIC_OBJECT:
        world.send_packet(FAR_SIGHT, b"\x80")
    elif not current and previous >> 52 == DYNAMIC_OBJECT:
        world.send_packet(FAR_SIGHT, b"\x00")


def observe(world):
    play = world.play
    active = play.cast_control.active
    if not active or active.kind != "channel" or active.spell_id not in SCOUT_SPELLS:
        return {"status": "no_focus"}

    def read_focus():
        player = play.objs.get(world.char_guid)
        guid = player.u64(FOCUS) if player else 0
        obj = play.objs.get(guid)
        if obj is None:
            return None
        if active.spell_id == MIND_VISION:
            if (guid == world.char_guid or obj.kind not in ("player", "unit")
                    or player.u32(CHANNEL_SPELL_FIELD) != MIND_VISION
                    or player.u64(CHANNEL_OBJECT_FIELD) != guid):
                return None
            source = "unit_focus"
        elif obj.kind == "dynobj" and obj.u64(CASTER) == world.char_guid and obj.u32(SPELL) == active.spell_id:
            source = "spell_focus"
        else:
            return None
        pos = obj.position()
        if pos and all(math.isfinite(x) for x in pos):
            return {"status": "observed", "focus_guid": str(guid), "spell_id": active.spell_id,
                    "position": pos, "position_source": source}
        return None

    # A successful cast can arrive before the focus and its visibility update.
    play._wait(lambda: play.cast_control.active is not active or read_focus() is not None, 2.0)
    if play.cast_control.active is not active:
        return {"status": "no_focus"}
    return read_focus() or {"status": "unconfirmed", "spell_id": active.spell_id}
