"""Set the character's PvP preference and observe the realm's effective flag."""

from wowcli.session import emit_data


SET_PVP = 0x02C5
_MANUAL_PVP = 0x00000200
_DISABLE_TIMER = 0x00040000
_EFFECTIVE_PVP = 0x00000100


def _snapshot(world, player_flags_field, unit_bytes_field):
    player = world.play.me()
    if player is None:
        return {"active": None, "manual_enabled": None, "disable_pending": None}
    flags = player.u32(player_flags_field)
    return {
        "active": bool(player.u32(unit_bytes_field) & _EFFECTIVE_PVP),
        "manual_enabled": bool(flags & _MANUAL_PVP),
        "disable_pending": bool(flags & _DISABLE_TIMER),
    }


def _confirmed(state, enabled):
    if state["manual_enabled"] != enabled:
        return False
    if enabled:
        return state["active"] and not state["disable_pending"]
    return not state["active"] or state["disable_pending"]


def execute(world, player_flags_field, unit_bytes_field, args):
    if args not in ([], ["on"], ["off"]):
        raise ValueError("usage: pvp-flag [on|off]")
    state = _snapshot(world, player_flags_field, unit_bytes_field)
    if not args or state["active"] is None:
        status = "unobserved" if state["active"] is None else "observed"
        emit_data(world, "pvp_flag", dict(state, status=status))
        return

    enabled = args[0] == "on"

    def confirmed():
        return _confirmed(_snapshot(world, player_flags_field, unit_bytes_field), enabled)

    if not _confirmed(state, enabled):
        world.send_packet(SET_PVP, b"\x80" if enabled else b"\x00")
        world.play._wait(confirmed, 5.0)

    state = _snapshot(world, player_flags_field, unit_bytes_field)
    status = "confirmed" if _confirmed(state, enabled) else "unconfirmed"
    emit_data(world, "pvp_flag", dict(state, status=status, requested=args[0]))
