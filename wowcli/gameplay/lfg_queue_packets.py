"""Dungeon Finder queue packets from the 5.4.8 realm."""

from wowcli.gameplay.lfg_eligibility import LOCK_REASONS
from wowcli.packet import PacketGuid


UPDATE, WAIT, JOIN_RESULT, ROLE_CHECK = 0x0C2E, 0x1006, 0x18E3, 0x12BB
ROLE_BITS = {"leader": 1, "tank": 2, "healer": 4, "dps": 8}
ROLE_STATES = {0: "none", 1: "finished", 2: "choosing", 3: "missing_role",
               4: "wrong_roles", 5: "aborted", 6: "no_role"}
JOIN_REASONS = {
    0: "ok", 28: "role_check_failed", 29: "group_full", 31: "internal_error",
    32: "requirements_not_met", 33: "mixed_dungeon_types", 34: "multi_realm",
    35: "member_disconnected", 36: "party_info_failed", 37: "invalid_dungeon",
    38: "deserter", 39: "party_deserter", 40: "random_cooldown", 41: "party_random_cooldown",
    42: "too_many_members", 43: "in_battleground", 44: "role_check_failed",
    50: "not_enough_members", 51: "too_many_queues", 53: "mixed_realm_restrictions",
}


def role_names(mask):
    return [name for name, bit in ROLE_BITS.items() if mask & bit]


def _dungeon_ids(reader, count):
    if count * 4 > reader.remaining():
        raise ValueError("invalid LFG dungeon count")
    return [reader.read_u32() & 0xFFFFFF for _ in range(count)]


def _finish(reader):
    if reader.remaining():
        raise ValueError("unexpected LFG packet trailer")


def decode_update(reader):
    guid = PacketGuid()
    comment_size = reader.read_bits(8)
    reader.read_bit()
    join = bool(reader.read_bit())
    count = reader.read_bits(22)
    guid.masks(reader, (2, 3, 1))
    reader.read_bit()  # Repeated join flag.
    guid.masks(reader, (7, 6, 0))
    reader.read_bit()
    queued = bool(reader.read_bit())
    if reader.read_bits(24):  # The 18414 realm sends no extra member data here.
        raise ValueError("unexpected LFG queue member data")
    guid.masks(reader, (5, 4))
    guid.seqs(reader, (3,))
    reader.skip(3)
    guid.seqs(reader, (4, 6))
    code, role_mask, queue_id = reader.read_u8(), reader.read_u32(), reader.read_u32()
    guid.seqs(reader, (5,))
    comment = reader.read_string(comment_size).decode("utf-8", errors="replace")
    guid.seqs(reader, (2,))
    dungeons = _dungeon_ids(reader, count)
    guid.seqs(reader, (0, 1))
    join_time, category = reader.read_u32(), reader.read_u8()
    reader.skip(4)
    guid.seqs(reader, (7,))
    _finish(reader)
    return {"queue_id": queue_id, "owner_guid": str(guid.value()), "update_code": code,
            "join": join, "queued": queued, "dungeon_ids": dungeons, "category": category,
            "role_mask": role_mask, "roles": role_names(role_mask), "join_time": join_time, "comment": comment}


def _estimate(reader):
    seconds = reader.read_i32()
    return seconds if seconds >= 0 else None


def decode_wait(reader):
    guid = PacketGuid()
    guid.masks(reader, (4, 3, 5, 1, 2, 0, 6, 7))
    reader.skip(4)
    guid.seqs(reader, (0,))
    queued_seconds = reader.read_u32()
    guid.seqs(reader, (4,))
    average = _estimate(reader)
    estimates, needed = {}, {}
    for role in ("tank", "healer", "dps"):
        estimates[role] = _estimate(reader)
        needed[role] = reader.read_u8()
    join_time, queue_id = reader.read_u32(), reader.read_u32()
    guid.seqs(reader, (1,))
    estimate = _estimate(reader)
    guid.seqs(reader, (7, 2))
    dungeon_id = reader.read_u32() & 0xFFFFFF
    guid.seqs(reader, (5, 3, 6))
    _finish(reader)
    return {"queue_id": queue_id, "owner_guid": str(guid.value()), "dungeon_id": dungeon_id,
            "join_time": join_time, "queued_seconds": queued_seconds, "estimate_seconds": estimate,
            "average_seconds": average, "estimates_by_role": estimates, "roles_needed": needed}


def decode_join_result(reader):
    owner = PacketGuid()
    owner.masks(reader, (7, 6, 3, 0))
    member_count = reader.read_bits(22)
    if member_count * 28 > reader.remaining() * 8 + 6:
        raise ValueError("invalid LFG join result member count")
    headers = []
    for _ in range(member_count):
        player = PacketGuid()
        player.masks(reader, (3,))
        lock_count = reader.read_bits(20)
        player.masks(reader, (6, 1, 4, 7, 2, 0, 5))
        headers.append((player, lock_count))
    owner.masks(reader, (5, 1, 4, 2))
    code = reader.read_u8()
    members = []
    for player, lock_count in headers:
        player.seqs(reader, (4,))
        if lock_count * 16 > reader.remaining():
            raise ValueError("invalid LFG join lock count")
        locks = []
        for _ in range(lock_count):
            dungeon_id, lock_code = reader.read_u32() & 0xFFFFFF, reader.read_u32()
            reader.skip(8)  # This reply sends zeroes in both item-level fields.
            locks.append({"dungeon_id": dungeon_id, "code": lock_code,
                          "reason": LOCK_REASONS.get(lock_code, "unknown")})
        player.seqs(reader, (1, 0, 5, 7, 3, 6, 2))
        members.append({"guid": str(player.value()), "locks": locks})
    role_state = reader.read_u8()
    owner.seqs(reader, (2,))
    reader.skip(4)
    queue_id = reader.read_u32()
    reader.skip(4)
    owner.seqs(reader, (6, 4, 1, 0, 5, 7, 3))
    _finish(reader)

    # The realm can send code 28 even after a successful party role check.
    if code == 28 and role_state == 1:
        status, reason = "accepted", "role_check_finished"
    elif code == 0:
        status, reason = "accepted", "ok"
    else:
        status, reason = "rejected", JOIN_REASONS.get(code, "unknown")
    return {"status": status, "code": code, "reason": reason, "queue_id": queue_id or None,
            "owner_guid": str(owner.value()), "role_check_code": role_state,
            "role_check": ROLE_STATES.get(role_state, "unknown"), "members": members}


def decode_role_check(reader):
    party_index, state = reader.read_u8(), reader.read_u8()
    count = reader.read_bits(21)
    if count * 5 > reader.remaining():
        raise ValueError("invalid LFG role check member count")
    headers = []
    for _ in range(count):
        ready, guid = bool(reader.read_bit()), PacketGuid()
        guid.masks(reader, (3, 0, 5, 2, 7, 1, 4, 6))
        headers.append((ready, guid))

    dungeon_guid = PacketGuid()
    dungeon_guid.masks(reader, (3, 5))
    dungeon_count = reader.read_bits(22)
    dungeon_guid.masks(reader, (0, 7, 6, 1, 4, 2))
    reader.read_bit()  # Repeated choosing flag.
    dungeon_guid.seqs(reader, (0,))
    members = []
    for ready, guid in headers:
        level = reader.read_u8()
        guid.seqs(reader, (3, 6))
        role_mask = reader.read_u32()
        guid.seqs(reader, (2, 4, 0, 1, 5, 7))
        members.append({"guid": str(guid.value()), "level": level, "ready": ready,
                        "role_mask": role_mask, "roles": role_names(role_mask)})
    dungeon_guid.seqs(reader, (1, 7, 6, 4, 3, 2, 5))
    dungeons = _dungeon_ids(reader, dungeon_count)
    _finish(reader)
    return {"party_index": party_index, "code": state, "status": ROLE_STATES.get(state, "unknown"),
            "dungeon_ids": dungeons, "leader_guid": members[0]["guid"] if members else None, "members": members}
