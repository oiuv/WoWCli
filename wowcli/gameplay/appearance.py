"""Observe and change a player's armor visibility and weapon sheath state."""

import math
import struct

from wowcli.gameplay import targeting
from wowcli.session import emit_data


_HELM = (0x126B, 0x00000400)
_CLOAK = (0x02F2, 0x00000800)
_SET_SHEATH = 0x0249
_SHEATH_STATES = ("sheathed", "melee", "ranged")
_USAGE = ("usage: appearance [NAME_OR_GUID] | appearance helm|cloak show|hide [wait=SECONDS] | "
          "appearance weapon sheathed|melee|ranged [wait=SECONDS]")


def _snapshot(player, flags_field, bytes_field):
    flags = player.u32(flags_field)
    sheath = player.u32(bytes_field) & 0xFF
    return {
        "guid": str(player.guid),
        "helm": "hide" if flags & _HELM[1] else "show",
        "cloak": "hide" if flags & _CLOAK[1] else "show",
        "weapon": _SHEATH_STATES[sheath] if sheath < len(_SHEATH_STATES) else None,
        "sheath_id": sheath,
    }


def execute(world, flags_field, bytes_field, args):
    if len(args) <= 1:
        player = targeting.visible_unit(world, args[0] if args else None)
        if player.kind != "player":
            raise ValueError("choose a visible player")
        emit_data(world, "appearance", _snapshot(player, flags_field, bytes_field))
        return

    field, requested = (value.casefold() for value in args[:2])
    if len(args) > 3 or (len(args) == 3 and not args[2].startswith("wait=")):
        raise ValueError(_USAGE)
    wait = float(args[2].split("=", 1)[1]) if len(args) == 3 else 2.0
    if not math.isfinite(wait) or wait <= 0:
        raise ValueError("wait must be finite and positive")

    if field in ("helm", "cloak") and requested in ("show", "hide"):
        opcode = _HELM[0] if field == "helm" else _CLOAK[0]
        payload = bytes([requested == "show"])
    elif field == "weapon" and requested in _SHEATH_STATES:
        opcode = _SET_SHEATH
        payload = struct.pack("<IB", _SHEATH_STATES.index(requested), 0x80)
    else:
        raise ValueError(_USAGE)

    def observe():
        player = world.play.objs.get(world.char_guid)
        return _snapshot(player, flags_field, bytes_field) if player is not None else None

    def confirmed():
        state = observe()
        return state is not None and state[field] == requested

    current = observe()
    if current is None:
        raise ValueError("player appearance has not been observed yet")
    sent = current[field] != requested
    status = "unchanged"
    if sent:
        world.send_packet(opcode, payload)
        status = "confirmed" if world.play._wait(confirmed, wait) else "unconfirmed"
    emit_data(world, "appearance_result", {
        "field": field, "requested": requested, "status": status, "sent": sent, "appearance": observe(),
    })
