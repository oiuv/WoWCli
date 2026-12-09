"""Read the current character's guild profile and roster from a 18414 realm."""

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


QUERY, QUERY_REPLY = 0x1AB6, 0x1B79
ROSTER, ROSTER_REPLY = 0x1459, 0x0BE0
REPLIES = {QUERY_REPLY, ROSTER_REPLY}
COMMANDS = {"guild-info", "guild-roster"}
QUERY_MASK = ((0, 7), (0, 3), (0, 4), (1, 3), (1, 4), (0, 2), (0, 6), (1, 2),
              (1, 5), (0, 1), (0, 5), (1, 7), (0, 0), (1, 1), (1, 6), (1, 0))
QUERY_BYTES = ((0, 7), (1, 2), (1, 4), (1, 7), (0, 6), (0, 0), (1, 6), (1, 0),
               (1, 3), (0, 2), (1, 5), (0, 3), (1, 1), (0, 4), (0, 1), (0, 5))


def encode_query(writer, player_guid, guild_guid):
    values = (player_guid.to_bytes(8, "little"), guild_guid.to_bytes(8, "little"))
    bits = writer()
    for guid, index in QUERY_MASK:
        bits.bit(values[guid][index] != 0)
    return bits.flush() + bytes(values[guid][index] ^ 1 for guid, index in QUERY_BYTES if values[guid][index])


def _text(reader, length):
    return reader.read_string(length).decode("utf-8", errors="replace")


def decode_profile(reader):
    outer = PacketGuid()
    outer.masks(reader, (5,))
    has_profile = reader.read_bit()
    ranks, result = [], None
    if has_profile:
        count = reader.read_bits(21)
        if count > 10:
            raise ValueError("invalid guild rank count")
        inner = PacketGuid()
        inner.masks(reader, (5, 1, 4, 7))
        rank_lengths = [reader.read_bits(7) for _ in range(count)]
        inner.masks(reader, (3, 2, 0, 6))
        name_length = reader.read_bits(7)
    outer.masks(reader, (3, 7, 2, 1, 0, 4, 6))

    if has_profile:
        border, emblem = reader.read_u32(), reader.read_u32()
        inner.seqs(reader, (2, 7))
        emblem_color, realm_id = reader.read_u32(), reader.read_u32()
        for length in rank_lengths:
            rank_order, rank_id = reader.read_u32(), reader.read_u32()
            ranks.append({"id": rank_id, "order": rank_order, "name": _text(reader, length)})
        name = _text(reader, name_length)
        background_color = reader.read_u32()
        inner.seqs(reader, (5, 4))
        border_color = reader.read_u32()
        inner.seqs(reader, (1, 6, 0, 3))
        result = {"name": name, "realm_id": realm_id, "ranks": ranks,
                  "emblem": {"style": emblem, "color": emblem_color, "border_style": border,
                             "border_color": border_color, "background_color": background_color}}

    outer.seqs(reader, (2, 6, 4, 0, 7, 3, 5, 1))
    if reader.remaining() or (has_profile and outer.value() != inner.value()):
        raise ValueError("invalid guild profile")
    return str(outer.value()), result


def _member_header(reader):
    guid = PacketGuid()
    officer_length = reader.read_bits(8)
    guid.masks(reader, (5,))
    reader.read_bit()  # Scroll of Resurrection eligibility.
    public_length = reader.read_bits(8)
    guid.masks(reader, (7, 0, 6))
    name_length = reader.read_bits(6)
    reader.read_bit()  # Authenticator indicator.
    guid.masks(reader, (3, 4, 1, 2))
    return guid, name_length, public_length, officer_length


def _member(reader, header):
    guid, name_length, public_length, officer_length = header
    class_id, reputation = reader.read_u8(), reader.read_u32()
    name = _text(reader, name_length)
    guid.seqs(reader, (0,))
    professions = []
    for _ in range(2):
        rank, skill, value = reader.read_u32(), reader.read_u32(), reader.read_u32()
        if skill:
            professions.append({"rank": rank, "skill_id": skill, "value": value})
    level, flags, zone = reader.read_u8(), reader.read_u8(), reader.read_u32()
    reader.read_u32()  # Legacy weekly reputation cap.
    guid.seqs(reader, (3,))
    total_activity = reader.read_u64()
    reader.skip(officer_length)  # Officer notes are not part of the ordinary member view.
    last_online_days, gender = reader.read_f32(), reader.read_u8()
    rank, realm_id = reader.read_u32(), reader.read_u32()
    guid.seqs(reader, (5, 7))
    public_note = _text(reader, public_length)
    guid.seqs(reader, (4,))
    weekly_activity, achievement_points = reader.read_u64(), reader.read_u32()
    guid.seqs(reader, (6, 1, 2))
    return {"guid": str(guid.value()), "name": name, "class_id": class_id, "level": level,
            "rank_id": rank, "zone_id": zone, "realm_id": realm_id, "gender": gender,
            "flags": flags, "online": bool(flags & 1), "last_online_days": last_online_days,
            "public_note": public_note, "reputation": reputation, "professions": professions,
            "total_activity": total_activity, "weekly_activity": weekly_activity,
            "achievement_points": achievement_points}


def decode_roster(reader):
    count, motd_length = reader.read_bits(17), reader.read_bits(10)
    if count * 72 > reader.remaining():
        raise ValueError("invalid guild roster member count")
    headers = [_member_header(reader) for _ in range(count)]
    info_length = reader.read_bits(11)
    members = [_member(reader, header) for header in headers]
    accounts = reader.read_u32()
    reader.read_u32()  # Packed game-local creation time.
    description = _text(reader, info_length)
    reader.read_u32()  # Legacy weekly reputation cap.
    motd = _text(reader, motd_length)
    reader.read_u32()  # Reserved.
    if reader.remaining():
        raise ValueError("unexpected guild roster trailer")
    return {"members": members, "account_count": accounts, "description": description, "motd": motd}


class Guild:
    def __init__(self):
        self.pending = None
        self.profile = None
        self.roster = None

    def receive(self, world, opcode, reader):
        if self.pending is None:
            return
        if opcode == QUERY_REPLY:
            guid, profile = decode_profile(reader)
            if guid == self.pending:
                self.profile = profile
        else:
            roster = decode_roster(reader)
            if any(member["guid"] == str(world.char_guid) for member in roster["members"]):
                self.roster = roster

    def execute(self, world, writer, fields, verb, args):
        if (verb == "guild-info" and args) or (verb == "guild-roster" and args not in ([], ["online"])):
            raise ValueError("usage: guild-info or guild-roster [online]")
        player = world.play.me()
        if player is None:
            raise ValueError("player state has not arrived yet")
        guid_field, rank_field, level_field = fields
        guid = player.u64(guid_field)
        event = verb.replace("-", "_")
        if not guid:
            emit_data(world, event, {"status": "not_in_guild", "guild": None})
            return

        self.pending, self.profile, self.roster = str(guid), None, None
        try:
            world.send_packet(QUERY, encode_query(writer, world.char_guid, guid))
            world.send_packet(ROSTER)
            world.play._wait(lambda: self.profile is not None and self.roster is not None, 5.0)
        finally:
            self.pending = None

        if player.u64(guid_field) != guid:
            emit_data(world, event, {"status": "membership_changed", "guild": None})
            return
        data = {"guid": str(guid), "level": player.u32(level_field), "rank_id": player.u32(rank_field)}
        if self.profile is not None:
            data.update(self.profile)
        if self.roster is not None:
            available = self.roster["members"]
            data.update(motd=self.roster["motd"], description=self.roster["description"],
                        account_count=self.roster["account_count"], member_count=len(available),
                        online_count=sum(member["online"] for member in available))
        status = "unconfirmed"
        if self.profile is not None or self.roster is not None:
            status = "confirmed" if self.profile is not None and self.roster is not None else "partial"
        result = {"status": status, "guild": data}
        if verb == "guild-roster":
            rank_names = {rank["id"]: rank["name"] for rank in data.get("ranks", ())}
            result["members"] = None if self.roster is None else [
                dict(row, rank=rank_names.get(row["rank_id"])) for row in self.roster["members"]
                if not args or row["online"]
            ]
        emit_data(world, event, result)
