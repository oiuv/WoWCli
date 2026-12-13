"""Group packets used by the 5.4.8 build 18414 client."""

from wowcli.packet import PacketGuid


ROLL_REQUEST, RANDOM_ROLL = 0x08A3, 0x141A
ICON_LIST, ICON_CHANGE = 0x0283, 0x160B
ROLE_CHANGE = 0x1E1F
POLL_BEGIN, POLL_INFORM = 0x1882, 0x1007
EVERYONE_IS_ASSISTANT = 0x40
ROLE_BITS = {"leader": 1, "tank": 2, "healer": 4, "dps": 8}
INVITE = 0x0A8F
DECLINE = 0x17A3
ROSTER = 0x0CBB
SET_LEADER, UNINVITE, DESTROYED = 0x18BF, 0x1313, 0x1B27
NOTICES = {SET_LEADER: "leader_changed", UNINVITE: "removed", DESTROYED: "disbanded"}
PARTY_RESULT = 0x0F86
INVITE_OPERATION, UNINVITE_OPERATION, LEAVE_OPERATION = 0, 1, 2
READY_START, READY_REPLY, READY_END = 0x1C8E, 0x02AF, 0x15C2


def role_names(mask):
    return [name for name, bit in ROLE_BITS.items() if mask & bit]


def _finished(reader):
    if reader.remaining():
        raise ValueError("invalid group packet length")


def decode_invitation(reader):
    invited = PacketGuid()
    reader.read_bits(16)
    invited.masks(reader, (2,))
    reader.read_bit()
    length = reader.read_bits(6)
    invited.masks(reader, (7, 5))
    can_accept = bool(reader.read_bit())
    auto_decline = bool(reader.read_bit())
    invited.masks(reader, (1,))
    cross_realm = bool(reader.read_bit())
    reader.read_bit()  # realm transfer warning
    counter = reader.read_bits(22)
    invited.masks(reader, (3, 0, 4, 6))
    invited.seqs(reader, (6, 7, 2, 0))
    reader.skip(16)
    invited.seqs(reader, (1, 5, 4))
    reader.read_i32()
    inviter = reader.read_string(length).decode("utf-8", "replace")
    invited.seqs(reader, (3,))
    reader.read_u32()
    _finished(reader)
    if counter or not inviter:
        raise ValueError("invalid party invitation")
    return {"inviter": inviter, "invited_guid": str(invited.value()),
            "can_accept": can_accept and not auto_decline, "cross_realm": cross_realm}


def decode_party_result(reader):
    operation = reader.read_u32()
    member = reader.read_cstr().decode("utf-8", "replace")
    result, detail = reader.read_u32(), reader.read_u32()
    reason_guid = reader.read_u64()
    _finished(reader)
    return {"operation": operation, "member": member, "result_code": result,
            "detail": detail, "reason_guid": str(reason_guid) if reason_guid else None}


def decode_decline(reader):
    member = reader.read_cstr().decode("utf-8", "replace")
    _finished(reader)
    return member


def decode_notice(opcode, reader):
    notice = {"kind": NOTICES[opcode]}
    if opcode == SET_LEADER:
        reader.skip(1)
        name = reader.read_string(reader.read_bits(6)).decode("utf-8")
        if not name:
            raise ValueError("missing group leader name")
        notice["leader_name"] = name
    _finished(reader)
    return notice


def _member_header(reader):
    guid = PacketGuid()
    guid.masks(reader, (1, 2, 5, 6))
    length = reader.read_bits(6)
    guid.masks(reader, (7, 3, 0, 4))
    return guid, length


def _member(reader, header):
    guid, length = header
    guid.seqs(reader, (6, 3))
    roles, status = reader.read_u8(), reader.read_u8()
    guid.seqs(reader, (7, 4, 1))
    name = reader.read_string(length).decode("utf-8", "replace")
    guid.seqs(reader, (5, 2))
    subgroup = reader.read_u8()
    guid.seqs(reader, (0,))
    flags = reader.read_u8()
    return {"guid": str(guid.value()), "name": name, "roles": roles, "role_names": role_names(roles),
            "online": bool(status & 1), "subgroup": subgroup, "subgroup_number": subgroup + 1,
            "flags": flags, "assistant": bool(flags & 1)}


def decode_roster(reader):
    group, leader, looter = PacketGuid(), PacketGuid(), PacketGuid()
    group.masks(reader, (0,))
    leader.masks(reader, (7, 1))
    difficulty = bool(reader.read_bit())
    group.masks(reader, (7,))
    leader.masks(reader, (6, 5))
    count = reader.read_bits(21)
    if count > 40:
        raise ValueError("invalid group member count")
    headers = [_member_header(reader) for _ in range(count)]
    leader.masks(reader, (3, 0))
    loot = bool(reader.read_bit())
    group.masks(reader, (5,))
    if loot:
        looter.masks(reader, (6, 4, 5, 2, 1, 0, 7, 3))
    group.masks(reader, (2, 4, 1))
    lfg = bool(reader.read_bit())
    leader.masks(reader, (2,))
    group.masks(reader, (6,))
    if lfg:
        reader.read_bits(2)
    leader.masks(reader, (4,))
    group.masks(reader, (3,))

    leader.seqs(reader, (0,))
    dungeon, raid = (reader.read_u32(), reader.read_u32()) if difficulty else (None, None)
    members = [_member(reader, header) for header in headers]
    group.seqs(reader, (1,))
    lfg_dungeon_id = None
    if lfg:
        reader.skip(6)
        lfg_dungeon_id = (reader.read_u32() & 0xFFFFFF) or None
        reader.skip(7)
    leader.seqs(reader, (4, 2))
    method = threshold = None
    if loot:
        method = reader.read_u8()
        looter.seqs(reader, (0, 5, 4, 3, 2))
        threshold = reader.read_u8()
        looter.seqs(reader, (7, 1, 6))
    group.seqs(reader, (6, 4))
    group_type, slot, position = reader.read_u8(), reader.read_u8(), reader.read_i32()
    group.seqs(reader, (7,))
    leader.seqs(reader, (3, 1))
    counter = reader.read_u32()
    group.seqs(reader, (0, 2, 5, 3))
    leader.seqs(reader, (7,))
    reader.read_u8()
    leader.seqs(reader, (5, 6))
    _finished(reader)
    if slot not in (0, 1):
        raise ValueError("invalid party slot")
    if not members and group_type & 0x10:
        return slot, None
    if not members or not group.value() or not leader.value():
        raise ValueError("active roster has no group or leader")
    return slot, {"guid": str(group.value()), "leader_guid": str(leader.value()), "group_type": group_type,
                  "raid": bool(group_type & 2), "lfg": lfg, "lfg_dungeon_id": lfg_dungeon_id,
                  "everyone_is_assistant": bool(group_type & EVERYONE_IS_ASSISTANT),
                  "position": position, "counter": counter,
                  "dungeon_difficulty": dungeon, "raid_difficulty": raid, "loot_method": method,
                  "loot_threshold": threshold, "looter_guid": str(looter.value()) if looter.value() else None,
                  "members": members}


def _read_pair(reader, first, player, order, *, bits=False):
    for token in order.split():
        guid = player if token[0] == "p" else first
        index = int(token[1])
        if bits:
            guid.masks(reader, (index,))
        else:
            guid.seqs(reader, (index,))


def decode_random_roll(reader):
    value, minimum, maximum = reader.read_u32(), reader.read_u32(), reader.read_u32()
    player = PacketGuid()
    player.masks(reader, (0, 6, 7, 1, 4, 5, 2, 3))
    player.seqs(reader, (5, 4, 2, 0, 3, 1, 6, 7))
    _finished(reader)
    if not player.value() or not minimum <= value <= maximum <= 10000:
        raise ValueError("invalid random roll")
    return {"guid": str(player.value()), "roll": value, "minimum": minimum, "maximum": maximum}


def decode_icons(reader):
    count = reader.read_bits(23)
    if count > 8:
        raise ValueError("too many target icons")
    targets = [PacketGuid() for _ in range(count)]
    for target in targets:
        target.masks(reader, (2, 1, 3, 7, 6, 4, 0, 5))
    icons = {}
    for target in targets:
        target.seqs(reader, (4, 7, 1, 0, 6, 5, 3))
        symbol = reader.read_u8()
        target.seqs(reader, (2,))
        if not target.value() or symbol >= 8 or symbol in icons:
            raise ValueError("invalid target icon list")
        icons[symbol] = str(target.value())
    slot = reader.read_u8()
    _finished(reader)
    if slot not in (0, 1):
        raise ValueError("invalid target icon party")
    return slot, icons


def decode_icon_change(reader):
    who, target = PacketGuid(), PacketGuid()
    _read_pair(reader, who, target, "g6 p4 g0 g7 p6 g5 g3 g4 p7 p2 p5 p1 g2 g1 p0 p3", bits=True)
    target.seqs(reader, (1,))
    slot = reader.read_u8()
    _read_pair(reader, who, target, "g0 g5 g3 p7 p6 g1 p2 p4 p0 p3 p5 g6")
    symbol = reader.read_u8()
    who.seqs(reader, (4, 2, 7))
    _finished(reader)
    if slot not in (0, 1) or symbol >= 8:
        raise ValueError("invalid target icon change")
    return slot, symbol, str(target.value()) if target.value() else None, str(who.value()) if who.value() else None


def decode_role_poll(reader):
    initiator = PacketGuid()
    initiator.masks(reader, (5, 7, 3, 1, 2, 0, 4, 6))
    initiator.seqs(reader, (7,))
    slot = reader.read_u8()
    initiator.seqs(reader, (6, 5, 0, 1, 4, 2, 3))
    _finished(reader)
    if not initiator.value() or slot not in (0, 1):
        raise ValueError("invalid group role poll")
    return slot, str(initiator.value())


def decode_role_change(reader):
    assigner, member = PacketGuid(), PacketGuid()
    _read_pair(reader, assigner, member, "a1 p7 p6 p4 p1 p0 a0 a7 p3 a6 p2 a4 a5 a2 p5 a3", bits=True)
    _read_pair(reader, assigner, member, "a1 a6 a2 p3")
    old = reader.read_u32()
    _read_pair(reader, assigner, member, "a7 p5 a3 p4 p7 a5 p6 p2 p1 p0 a4")
    reader.skip(1)
    assigner.seqs(reader, (0,))
    new = reader.read_u32()
    _finished(reader)
    if not assigner.value() or not member.value():
        raise ValueError("missing role change participant")
    return {"assigner_guid": str(assigner.value()), "member_guid": str(member.value()),
            "previous_roles": old, "roles": new, "role_names": role_names(new)}


def decode_ready_start(reader):
    group, player = PacketGuid(), PacketGuid()
    _read_pair(reader, group, player, "g4 g2 p4 g3 g7 g1 g0 p6 p5 g6 g5 p0 p1 p2 p7 p3", bits=True)
    duration = reader.read_u32()
    _read_pair(reader, group, player, "g2 g7 g3 p4 g1 g0 p1 p2 p6 p5 g6 p0")
    reader.read_u8()
    _read_pair(reader, group, player, "p7 g4 p3 g5")
    _finished(reader)
    return str(group.value()), str(player.value()), duration


def decode_ready_reply(reader):
    group, player = PacketGuid(), PacketGuid()
    _read_pair(reader, group, player, "g4 p5 p3", bits=True)
    ready = bool(reader.read_bit())
    _read_pair(reader, group, player, "g2 p6 g3 p0 p1 g1 g5 p7 p4 g6 p2 g0 g7", bits=True)
    _read_pair(reader, group, player, "p4 p2 p1 g4 g2 p0 g5 g3 p7 g6 g1 p6 p3 p5 g0 g7")
    _finished(reader)
    return str(group.value()), str(player.value()), ready


def decode_ready_end(reader):
    group = PacketGuid()
    group.masks(reader, (4, 2, 5, 7, 1, 0, 3, 6))
    group.seqs(reader, (6, 0, 3, 1, 5))
    reader.read_u8()
    group.seqs(reader, (7, 2, 4))
    _finished(reader)
    return str(group.value())
