"""Roster-confirmed raid leader commands for build 18414."""

from wowcli.session import emit_data


COMMANDS = {"raid-assistant", "raid-subgroup"}
ASSISTANT, CHANGE_SUBGROUP, SET_EVERYONE_ASSISTANT = 0x1897, 0x1799, 0x01E1


def _member_bytes(writer, guid, mask, sequence, apply=None):
    raw = guid.to_bytes(8, "little")
    bits = writer()
    for pos, index in enumerate(mask):
        if pos == 5 and apply is not None:
            bits.bit(apply)  # Assistant flag follows the first five GUID bits.
        bits.bit(bool(raw[index]))
    return bits.flush() + bytes(raw[i] ^ 1 for i in sequence if raw[i])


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
    body = _member_bytes(writer, guid, (2, 0, 6, 3, 1, 4, 5, 7), (5, 1, 0, 7, 3, 6, 2, 4), apply)
    world.send_packet(ASSISTANT, bytes([group["slot"]]) + body)
    return _confirm(world, group, guid, lambda row: row["assistant"] == apply)


def _everyone(world, group, apply):
    if group["leader_guid"] != str(world.char_guid):
        return "not_leader"
    if group["everyone_is_assistant"] == apply:
        return "unchanged"
    world.send_packet(SET_EVERYONE_ASSISTANT, bytes([group["slot"], 0x80 if apply else 0]))

    def outcome():
        current = world.party.group
        if not current or current["guid"] != group["guid"] or not current["raid"]:
            return "group_changed"
        if current["everyone_is_assistant"] == apply:
            return "changed"
        return None

    world.play._wait(outcome, 4.0)
    return outcome() or "unconfirmed"


def _move(world, writer, group, member, number):
    actor = _member(group, world.char_guid)
    if group["leader_guid"] != str(world.char_guid) and not (actor and actor["assistant"]):
        return "not_leader_or_assistant"
    if member["subgroup_number"] == number:
        return "unchanged"
    if sum(row["subgroup_number"] == number for row in group["members"]) >= 5:
        return "subgroup_full"
    guid = int(member["guid"])
    body = _member_bytes(writer, guid, (1, 4, 6, 3, 7, 2, 0, 5), (2, 6, 1, 5, 3, 4, 0, 7))
    world.send_packet(CHANGE_SUBGROUP, bytes([number - 1, group["slot"]]) + body)
    return _confirm(world, group, guid, lambda row: row["subgroup_number"] == number)


def execute(world, writer, command, args):
    result = {"command": command}
    if command == "raid-assistant":
        if len(args) != 2 or args[1].lower() not in ("on", "off"):
            raise ValueError("usage: raid-assistant NAME_OR_GUID|@all on|off")
        result["requested_assistant"] = args[1].lower() == "on"
    else:
        if len(args) != 2 or args[1] not in {str(i) for i in range(1, 9)}:
            raise ValueError("usage: raid-subgroup NAME_OR_GUID 1..8")
        result["requested_subgroup_number"] = int(args[1])
    group = world.party.group
    if not group or not group["raid"]:
        status = "not_in_raid"
    elif group["lfg"] or group["group_type"] & 1:
        status = "managed_group"
    elif command == "raid-assistant" and args[0].casefold() == "@all":
        result["scope"] = "everyone"
        status = _everyone(world, group, result["requested_assistant"])
    else:
        member = _member(group, world.resolve_target(args[0]))
        if not member:
            raise ValueError("choose a current raid member by name or GUID")
        result.update(member=member["name"], member_guid=member["guid"])
        if command == "raid-assistant":
            status = _assign(world, writer, group, member, result["requested_assistant"])
        else:
            status = _move(world, writer, group, member, result["requested_subgroup_number"])
    emit_data(world, "group_action", dict(result, status=status, **world.party.snapshot()))
