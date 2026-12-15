"""Confirm the effects of leaving Ice Block."""

from wowcli.gameplay import aura_cancel, auras
from wowcli.packet import BitWriter


SPELL = 45438
HYPOTHERMIA = 41425
GLYPH_ID = 321
GLYPH_AURA = 115723
GLYPH_IMMUNITY = 115760
USAGE = "usage: ice-block [preview=1] [timeout=SECONDS] [wait=SECONDS] | ice-block cancel"


def glyph_active(world):
    if auras.active_self_aura(world, GLYPH_AURA) is not None:
        return True
    layout = world.play.talent_layout
    if layout is not None and layout.active_group is not None:
        return GLYPH_ID in layout.groups[layout.active_group].glyph_ids
    return None


def followup(world, glyphed, before, context_status):
    applied = None

    def ready():
        nonlocal applied
        if context_status():
            return True
        applied = auras.active_self_aura(world, GLYPH_IMMUNITY)
        return auras.observed_change(before, applied) is not None

    if not world.play._wait(ready, 0 if glyphed is False else 1.0, step=0.05):
        return {"status": "not_glyphed" if glyphed is False else "unconfirmed", "aura": None}
    if status := context_status():
        return {"status": status, "aura": None}
    return {"status": "observed", "aura": auras.reported_aura(applied)}


def cancel(world):
    play, guid, map_id = world.play, world.char_guid, world.map_id
    player = play.me()

    def context_status():
        if world.play is not play or world.char_guid != guid or world.map_id != map_id:
            return "session_changed"
        if play.pending_worldport is not None or player is None or play.me() is not player:
            return "unavailable"
        return None

    if status := context_status():
        return {"spell_id": SPELL, "status": status, "request_sent": False}
    glyphed = glyph_active(world)
    before = auras.active_self_aura(world, GLYPH_IMMUNITY)

    def send(spell):
        payload = aura_cancel.encode_request(BitWriter, guid, spell)
        world.send_packet(aura_cancel.CANCEL_AURA, payload)

    result = aura_cancel.cancel(world, guid, str(SPELL), send, lambda: context_status() is None)
    result["glyph_active"] = glyphed
    if status := context_status():
        return dict(result, status=status)
    if result["status"] == "removed":
        result["glyph_followup"] = followup(world, glyphed, before, context_status)
        lockout = auras.active_self_aura(world, HYPOTHERMIA)
        result["hypothermia"] = auras.reported_aura(lockout) if lockout is not None else None
    return result
