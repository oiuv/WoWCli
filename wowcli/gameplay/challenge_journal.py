"""Challenge leaderboard and reward preview packets for build 18414."""

from wowcli.packet import PacketGuid


REQUEST_LEADERS, LEADERS = 0x15DB, 0x182E
REQUEST_REWARDS, REWARDS = 0x1452, 0x168A
REPLIES = {LEADERS, REWARDS}
GUILD_MASK = (5, 2, 3, 0, 7, 1, 4, 6)
REALM_MASK = (5, 3, 0, 1, 2, 4, 6, 7)


def _leader_headers(reader, order):
    count = reader.read_bits(19)
    if count > reader.remaining() // 20:
        raise ValueError("invalid challenge leaderboard count")
    headers = []
    for _ in range(count):
        members = reader.read_bits(20)
        if members > 5:
            raise ValueError("invalid challenge leaderboard team size")
        team = []
        for _ in range(members):
            guid = PacketGuid()
            guid.masks(reader, order)
            team.append(guid)
        headers.append(team)
    return headers


def _guild_member(reader, guid):
    guid.seqs(reader, (3,))
    specialization_id, realm_id = reader.read_u32(), reader.read_u32()
    guid.seqs(reader, (1, 5, 0))
    virtual_realm_id = reader.read_u32()
    guid.seqs(reader, (4, 7, 6, 2))
    return _member(guid, specialization_id, realm_id, virtual_realm_id)


def _realm_member(reader, guid):
    guid.seqs(reader, (4, 3, 6, 7, 2, 1))
    realm_id, specialization_id, virtual_realm_id = (reader.read_u32() for _ in range(3))
    guid.seqs(reader, (0, 5))
    return _member(guid, specialization_id, realm_id, virtual_realm_id)


def _member(guid, specialization_id, realm_id, virtual_realm_id):
    return {"guid": str(guid.value()), "specialization_id": specialization_id,
            "realm_id": realm_id, "virtual_realm_id": virtual_realm_id}


def _record(attempt, realm, elapsed, medal, completed, members):
    return {"attempt_id": attempt, "realm_id": realm, "elapsed_ms": elapsed,
            "medal_id": medal, "completed_at_unix": completed, "members": members}


def decode_leaders(reader):
    reader.skip(8)  # Server refresh timestamps for the two leaderboards.
    map_id = reader.read_u32()
    guild_headers = _leader_headers(reader, GUILD_MASK)
    realm_headers = _leader_headers(reader, REALM_MASK)
    realm_records = []
    for team in realm_headers:
        members = [_realm_member(reader, guid) for guid in team]
        completed, realm, attempt, elapsed, medal = (reader.read_u32() for _ in range(5))
        realm_records.append(_record(attempt, realm, elapsed, medal, completed, members))
    guild_records = []
    for team in guild_headers:
        members = [_guild_member(reader, guid) for guid in team]
        attempt, medal, realm, elapsed, completed = (reader.read_u32() for _ in range(5))
        guild_records.append(_record(attempt, realm, elapsed, medal, completed, members))
    if reader.remaining():
        raise ValueError("unexpected challenge leaderboard trailer")
    return {"map_id": map_id, "realm_records": realm_records, "guild_records": guild_records}


def decode_rewards(reader):
    count = reader.read_bits(21)
    if count > reader.remaining() // 4:
        raise ValueError("invalid challenge reward count")
    counts = []
    for _ in range(count):
        medals = reader.read_bits(20)
        if medals > 4:
            raise ValueError("invalid challenge reward medal count")
        for _ in range(medals):
            items, currencies = reader.read_bits(21), reader.read_bits(20)
            if items or currencies:
                raise ValueError("unsupported item or currency in challenge reward preview")
        counts.append(medals)
    if reader.read_bits(20):
        raise ValueError("unsupported challenge tier rewards")
    rows = []
    for medals in counts:
        values = [{"medal_id": medal, "money_copper": reader.read_u32()} for medal in range(medals)]
        rows.append({"map_id": reader.read_u32(), "medals": values})
    if reader.remaining():
        raise ValueError("unexpected challenge reward preview trailer")
    return rows
