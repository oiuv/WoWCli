"""Roster-confirmed raid leader commands for build 18414."""

from wowcli.session import emit_data


COMMANDS = {"raid-assistant"}
ASSISTANT = 0x1897


def _assistant_packet(writer, slot, guid, apply):
    raw = guid.to_bytes(8, "little")
    bits = writer()
    for index in (2, 0, 6, 3, 1):
        bits.bit(bool(raw[index]))
    bits.bit(apply)
    for index in (4, 5, 7):
        bits.bit(bool(raw[index]))
    seq = bytes(raw[i] ^ 1 for i in (5, 1, 0, 7, 3, 6, 2, 4) if raw[i])
    return bytes([slot]) + bits.flush() + seq


def _member(group, guid):
    return next((m for m in group["members"] if m["guid"] == str(guid)), None)


def _confirm(world, group, guid, matches):
    def outcome():
        current = world.party.group
        if not current or current["guid"] != group["guid"]:
            return "group_changed"
        row = _member(current, guid)
        if not row:
            return "member_left"
        if matches(row):
            return "changed"
        return None

    world.play._wait(outcome, 4.0)
    return outcome() or "unconfirmed"


def _assign(world, writer, group, member, apply):
    if group["leader_guid"] != str(world.char_guid):
        return "not_leader"
    if member["guid"] == group["leader_guid"]:
        return "is_leader"
    if member["assistant"] == apply:
        return "unchanged"
    guid = int(member["guid"])
    world.send_packet(ASSISTANT, _assistant_packet(writer, group["slot"], guid, apply))
    return _confirm(world, group, guid, lambda row: row["assistant"] == apply)


def execute(world, writer, command, args):
    if len(args) != 2 or args[1].lower() not in ("on", "off"):
        raise ValueError("usage: raid-assistant NAME_OR_GUID on|off")
    apply = args[1].lower() == "on"
    group = world.party.group
    result = {"command": command, "requested_assistant": apply}
    if not group or not group["raid"]:
        status = "not_in_raid"
    elif group["lfg"] or group["group_type"] & 1:
        status = "managed_group"
    else:
        member = _member(group, world.resolve_target(args[0]))
        if not member:
            raise ValueError("choose a current raid member by name or GUID")
        result.update(member=member["name"], member_guid=member["guid"])
        status = _assign(world, writer, group, member, apply)
    emit_data(world, "group_action", dict(result, status=status, **world.party.snapshot()))
