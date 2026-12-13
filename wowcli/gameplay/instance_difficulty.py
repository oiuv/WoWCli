"""Dungeon and raid difficulty selection with roster-scoped confirmation."""

import math
import struct

from wowcli.session import emit_data


RAID_DIFFICULTY = 0x0591  # Both directions use the same opcode in build 18414.
DUNGEON_REQUEST = 0x1A36
_RAID_MODES = {"10-normal": 3, "25-normal": 4, "10-heroic": 5, "25-heroic": 6}
_DUNGEON_MODES = {"normal": 1, "heroic": 2, "challenge": 8}
_DUNGEON_ALIASES = {"n": 1, "h": 2, "1": 1, "2": 2, "8": 8, **_DUNGEON_MODES}
_USAGE = "usage: dungeon-difficulty status | normal|heroic|challenge [timeout=SECONDS]"


def _inside(world):
    try:
        row = world.client_catalog.lookup("map", world.map_id) or {}
    except (OSError, ValueError, struct.error):
        return False
    return row.get("instance_type") in (1, 2, 5)


def _select(world, field, modes, opcode, requested, timeout):
    group = world.party.group or {}

    def observed_mode():
        # The personal display can differ from the group setting after a transfer.
        roster = world.party.group
        return roster.get(field) if roster else getattr(world, field)

    previous = observed_mode()
    result = {"request_sent": False}
    if requested is None:
        status = "observed" if previous is not None else "unknown"
    else:
        result.update(requested_difficulty_id=requested, previous_difficulty_id=previous)
        if requested == previous:
            status = "already_set"
        elif world.play.pending_worldport is not None:
            status = "loading"
        elif group and group.get("leader_guid") != str(world.char_guid):
            status = "not_leader"
        elif _inside(world):
            status = "inside_instance"
        else:
            world.send_packet(opcode, struct.pack("<I", requested))
            result["request_sent"] = True

            def acknowledged():
                roster = world.party.group or {}
                return (bool(roster) == bool(group) and roster.get("guid") == group.get("guid")
                        and observed_mode() == requested)

            status = "changed" if world.play._wait(acknowledged, timeout) else "unconfirmed"
    current = observed_mode()
    if world.party.group:
        result["display_difficulty_id"] = getattr(world, field)
    name = next((key for key, value in modes.items() if value == current), None)
    emit_data(world, field + "_result", dict(result, status=status, difficulty_id=current, mode=name))
    return status


def execute_raid_difficulty(world, args):
    if len(args) > 1 or (args and args[0] not in _RAID_MODES):
        raise ValueError("usage: raid-difficulty [10-normal|25-normal|10-heroic|25-heroic]")
    mode = _RAID_MODES[args[0]] if args else None
    _select(world, "raid_difficulty", _RAID_MODES, RAID_DIFFICULTY, mode, 5.0)


def dungeon_args(args):
    if args == ["status"]:
        return None, 0.0
    # The original zero-argument action selected heroic.
    mode = _DUNGEON_ALIASES.get(args[0].casefold() if args else "heroic")
    if not mode or len(args) > 2 or (len(args) == 2 and not args[1].startswith("timeout=")):
        raise ValueError(_USAGE)
    try:
        timeout = float(args[1][8:]) if len(args) == 2 else 15.0
    except ValueError:
        raise ValueError(_USAGE) from None
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive number of seconds")
    return mode, timeout


def select_dungeon(world, mode, timeout):
    if mode is not None and mode not in _DUNGEON_MODES.values():
        raise ValueError(_USAGE)
    return _select(world, "dungeon_difficulty", _DUNGEON_MODES, DUNGEON_REQUEST, mode, timeout)
