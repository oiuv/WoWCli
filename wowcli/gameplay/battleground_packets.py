"""5.4.8 BattlegroundMgr::BuildBattlegroundStatusPacket and BuildStatusFailedPacket."""

from wowcli.packet import PacketGuid


JOIN_RATED = 0x0674
LIST_REQUEST, LIST = 0x1C41, 0x160E
REQUEST_STATUS = 0x1F9E
CLEARED, QUEUED, INVITED, ACTIVE, FAILED = 0x0433, 0x122E, 0x1EAF, 0x1AAF, 0x1140
MAX_QUEUES = 2
FAILURES = {
    2: "deserter", 3: "arena_party_size", 4: "too_many_queues", 5: "cannot_queue_for_rated",
    6: "queued_for_rated", 7: "team_left_queue", 8: "not_in_battleground", 9: "xp_gain",
    10: "level_range", 11: "join_timed_out", 14: "using_dungeon_finder", 15: "in_random_battleground",
    16: "in_specific_battleground", 17: "developer_only", 18: "invitation_declined",
    19: "meeting_stone_not_found", 20: "wargame_request_failed", 22: "party_size",
    23: "not_on_tournament_realm", 24: "different_realms", 33: "level_changed", 34: "faction_changed",
    35: "join_failed", 43: "duplicate_queue",
}


def decode_list(r):
    # BuildBattlegroundListPacket sends the reward values twice, once for
    # each UI section, then the current bracket's client-visible instances.
    conquest = r.read_u32()
    loss = r.read_u32()
    minimum = r.read_u8()
    r.read_u32()
    honor = r.read_u32()
    battleground = r.read_u32()
    r.read_u32()
    maximum = r.read_u8()
    r.read_u32()
    guid = PacketGuid()
    guid.masks(r, (0,))
    r.read_bit()  # This realm always sets IsRandomBG.
    guid.masks(r, (4,))
    random_won = bool(r.read_bit())
    guid.masks(r, (2,))
    anywhere = bool(r.read_bit())
    guid.masks(r, (7, 6, 5, 1))
    weekend_won = bool(r.read_bit())
    guid.masks(r, (3,))
    count = r.read_bits(22)
    guid.seqs(r, (7, 3, 4, 0, 5, 6, 1, 2))
    if not battleground or minimum > maximum or r.remaining() != count * 4:
        raise ValueError("invalid battleground list")
    return {"battleground_id": battleground, "bracket": {"min_level": minimum, "max_level": maximum},
            "rewards": {"win_conquest": conquest, "win_honor": honor, "loss_honor": loss},
            "random_win_today": random_won, "weekend_win_today": weekend_won, "from_pvp_ui": anywhere,
            "client_instance_ids": [r.read_u32() for _ in range(count)]}


def _cleared(r, player, bg):
    joined = r.read_u32()
    r.read_u32()  # Reserved ID
    slot = r.read_u32()
    player.masks(r, (2, 0, 4, 5, 3, 7, 1, 6))
    player.seqs(r, (3, 5, 6, 4, 2, 0, 1, 7))
    return {"status": "cleared", "slot": slot, "join_time_ms": joined}


def _queued(r, player, bg):
    bg.masks(r, (1, 5))
    player.masks(r, (0,))
    bg.masks(r, (7,))
    rated = bool(r.read_bit())
    r.read_bits(2)  # AsGroup and eligible are constants on this realm.
    player.masks(r, (6, 4, 1, 3, 7, 5))
    r.read_bit()  # Suspended
    bg.masks(r, (3, 0, 2))
    player.masks(r, (2,))
    bg.masks(r, (6, 4))
    bg.seqs(r, (4,))
    player.seqs(r, (6,))
    r.read_u32()
    bg.seqs(r, (5,))
    estimate = r.read_u32()
    bg.seqs(r, (3,))
    player.seqs(r, (3, 4, 0))
    minimum = r.read_u8()
    bg.seqs(r, (0,))
    joined = r.read_u32()
    size = r.read_u8()
    bg.seqs(r, (1,))
    waited = r.read_u32()
    bg.seqs(r, (7,))
    slot = r.read_u32()
    player.seqs(r, (2,))
    bg.seqs(r, (6,))
    maximum = r.read_u8()
    bg.seqs(r, (2,))
    player.seqs(r, (5, 1))
    r.read_u32()  # Client instance ID is fixed at 1.
    player.seqs(r, (7,))
    return {"status": "queued", "slot": slot, "join_time_ms": joined, "rated": rated,
            "min_level": minimum, "max_level": maximum, "arena_size": size if size > 1 else None,
            "estimated_wait_ms": estimate, "waited_ms": waited}


def _invited(r, player, bg):
    player.masks(r, (7, 5, 4, 1))
    bg.masks(r, (3, 2))
    r.read_bit()  # Missing role
    bg.masks(r, (0,))
    player.masks(r, (0, 6))
    bg.masks(r, (7, 4, 1))
    rated = bool(r.read_bit())
    player.masks(r, (2,))
    bg.masks(r, (6,))
    player.masks(r, (3,))
    bg.masks(r, (5,))
    player.seqs(r, (1,))
    bg.seqs(r, (1,))
    player.seqs(r, (2,))
    size = r.read_u8()
    slot = r.read_u32()
    r.read_u32()
    bg.seqs(r, (6, 7))
    joined = r.read_u32()
    player.seqs(r, (7,))
    maximum = r.read_u8()
    player.seqs(r, (4,))
    bg.seqs(r, (2, 4))
    remaining = r.read_u32()
    minimum = r.read_u8()
    player.seqs(r, (3,))
    bg.seqs(r, (0,))
    player.seqs(r, (5, 6))
    r.read_u32()
    bg.seqs(r, (3,))
    player.seqs(r, (0,))
    bg.seqs(r, (5,))
    return {"status": "confirm", "slot": slot, "join_time_ms": joined, "rated": rated,
            "min_level": minimum, "max_level": maximum, "arena_size": size if size > 1 else None,
            "map_id": r.read_u32(), "invite_remaining_ms": remaining}


def _active(r, player, bg):
    player.masks(r, (0,))
    bg.masks(r, (3,))
    player.masks(r, (3,))
    bg.masks(r, (2,))
    player.masks(r, (2,))
    bg.masks(r, (5, 1))
    player.masks(r, (7,))
    r.read_bit()  # Left early
    player.masks(r, (6,))
    bg.masks(r, (0,))
    team = "alliance" if r.read_bit() else "horde"
    bg.masks(r, (6, 7, 4))
    player.masks(r, (1, 4, 5))
    rated = bool(r.read_bit())
    player.seqs(r, (3,))
    joined = r.read_u32()
    r.read_u32()  # Remaining time is always zero.
    bg.seqs(r, (7, 5))
    player.seqs(r, (1,))
    bg.seqs(r, (6,))
    elapsed = r.read_u32()
    maximum = r.read_u8()
    bg.seqs(r, (1, 2))
    slot = r.read_u32()
    player.seqs(r, (4,))
    minimum = r.read_u8()
    player.seqs(r, (6,))
    map_id = r.read_u32()
    player.seqs(r, (0, 5, 7))
    bg.seqs(r, (4,))
    r.read_u32()
    player.seqs(r, (2,))
    size = r.read_u8()
    r.read_u32()
    bg.seqs(r, (3, 0))
    return {"status": "active", "slot": slot, "join_time_ms": joined, "rated": rated,
            "min_level": minimum, "max_level": maximum, "arena_size": size if size > 1 else None,
            "map_id": map_id, "team": team, "elapsed_ms": elapsed}


def _failed(r, player, bg):
    r.read_u32()  # Rejected joins may carry no valid join time.
    r.read_u32()
    slot, reason = r.read_u32(), r.read_u32()
    other = PacketGuid()
    other.masks(r, (7,))
    bg.masks(r, (2, 7))
    other.masks(r, (5,))
    player.masks(r, (2,))
    bg.masks(r, (6,))
    player.masks(r, (7, 3))
    bg.masks(r, (0, 3))
    other.masks(r, (4,))
    player.masks(r, (1,))
    other.masks(r, (0,))
    player.masks(r, (0,))
    other.masks(r, (2,))
    bg.masks(r, (4,))
    player.masks(r, (4,))
    bg.masks(r, (1,))
    other.masks(r, (3,))
    bg.masks(r, (5,))
    other.masks(r, (1,))
    player.masks(r, (6, 5))
    other.masks(r, (6,))
    other.seqs(r, (1, 2, 7))
    bg.seqs(r, (6, 0))
    player.seqs(r, (5, 0))
    bg.seqs(r, (1, 7))
    player.seqs(r, (6,))
    other.seqs(r, (0,))
    bg.seqs(r, (5,))
    other.seqs(r, (6,))
    player.seqs(r, (1,))
    bg.seqs(r, (2,))
    player.seqs(r, (7, 2, 3))
    other.seqs(r, (5,))
    player.seqs(r, (4,))
    other.seqs(r, (3,))
    bg.seqs(r, (3,))
    other.seqs(r, (4,))
    bg.seqs(r, (4,))
    return {"status": "failed", "slot": slot, "reason_id": reason, "reason": FAILURES.get(reason, "unknown")}


DECODERS = {CLEARED: _cleared, QUEUED: _queued, INVITED: _invited, ACTIVE: _active, FAILED: _failed}


def decode(opcode, reader):
    player, bg = PacketGuid(), PacketGuid()
    row = DECODERS[opcode](reader, player, bg)
    if reader.remaining():
        raise ValueError("unexpected battleground status trailer")
    if opcode != FAILED and (not player.value() or row["slot"] >= MAX_QUEUES):
        raise ValueError("invalid player or queue slot")
    if opcode != CLEARED:
        row["battleground_id"] = bg.value() & 0xFFFFFFFF
        if not row["battleground_id"]:
            raise ValueError("missing battleground ID")
    if player.value():
        row["player_guid"] = str(player.value())
    return row
