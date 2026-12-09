"""Read the current character's guild profile and roster from a 18414 realm."""

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


QUERY, QUERY_REPLY = 0x1AB6, 0x1B79
ROSTER, ROSTER_REPLY = 0x1459, 0x0BE0
PERMISSIONS, PERMISSIONS_REPLY = 0x145A, 0x0FF9
VIEW_OFFICER_NOTE = 0x00004000
REPLIES = {QUERY_REPLY, ROSTER_REPLY, PERMISSIONS_REPLY}
COMMANDS = {"guild-info", "guild-roster", "guild-permissions"}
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


def _member(reader, header, *, officer):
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
    if officer:
        officer_note = _text(reader, officer_length)
    else:
        reader.skip(officer_length)
    last_online_days, gender = reader.read_f32(), reader.read_u8()
    rank, realm_id = reader.read_u32(), reader.read_u32()
    guid.seqs(reader, (5, 7))
    public_note = _text(reader, public_length)
    guid.seqs(reader, (4,))
    weekly_activity, achievement_points = reader.read_u64(), reader.read_u32()
    guid.seqs(reader, (6, 1, 2))
    result = {"guid": str(guid.value()), "name": name, "class_id": class_id, "level": level,
            "rank_id": rank, "zone_id": zone, "realm_id": realm_id, "gender": gender,
            "flags": flags, "online": bool(flags & 1), "last_online_days": last_online_days,
            "public_note": public_note, "reputation": reputation, "professions": professions,
            "total_activity": total_activity, "weekly_activity": weekly_activity,
            "achievement_points": achievement_points}
    if officer:
        result["officer_note"] = officer_note
    return result


def decode_roster(reader, *, officer=False):
    count, motd_length = reader.read_bits(17), reader.read_bits(10)
    if count * 72 > reader.remaining():
        raise ValueError("invalid guild roster member count")
    headers = [_member_header(reader) for _ in range(count)]
    info_length = reader.read_bits(11)
    members = [_member(reader, header, officer=officer) for header in headers]
    accounts = reader.read_u32()
    reader.read_u32()  # Packed game-local creation time.
    description = _text(reader, info_length)
    reader.read_u32()  # Legacy weekly reputation cap.
    motd = _text(reader, motd_length)
    reader.read_u32()  # Reserved.
    if reader.remaining():
        raise ValueError("unexpected guild roster trailer")
    return {"members": members, "account_count": accounts, "description": description, "motd": motd}


def decode_permissions(reader):
    rank, money, tab_count, rights = (reader.read_u32() for _ in range(4))
    slots = reader.read_bits(21)
    if slots > 8 or tab_count > slots:
        raise ValueError("invalid guild bank tab count")
    tabs = [{"tab": number + 1, "remaining_slots": reader.read_u32(), "rights": reader.read_u32()}
            for number in range(slots)]
    if reader.remaining():
        raise ValueError("unexpected guild permissions trailer")
    return {"rank_id": rank, "rights": rights, "bank_money_limit": money, "purchased_tabs": tab_count,
            "bank_tabs": tabs[:tab_count]}


def membership(world, guid_field):
    player = world.play.me()
    return player.u64(guid_field) if player else 0


class Guild:
    def __init__(self):
        self.pending = None
        self.profile = None
        self.roster = None
        self.permissions = None
        self.permissions_rank = None
        self.officer = False

    def receive(self, world, opcode, reader):
        if self.pending is None:
            return
        if opcode == QUERY_REPLY:
            guid, profile = decode_profile(reader)
            if guid == self.pending:
                self.profile = profile
        elif opcode == PERMISSIONS_REPLY:
            permissions = decode_permissions(reader)
            if permissions["rank_id"] == self.permissions_rank:
                self.permissions = permissions
        else:
            roster = decode_roster(reader, officer=self.officer)
            if any(member["guid"] == str(world.char_guid) for member in roster["members"]):
                self.roster = roster

    def read_permissions(self, world, fields):
        guid_field, rank_field, _ = fields
        player = world.play.me()
        guid = player.u64(guid_field)
        rank = player.u32(rank_field)
        self.pending, self.permissions_rank, self.permissions = str(guid), rank, None
        try:
            world.send_packet(PERMISSIONS)
            world.play._wait(lambda: self.permissions is not None, 5.0)
        finally:
            self.pending = self.permissions_rank = None
        if player.u64(guid_field) == guid and player.u32(rank_field) == rank:
            return self.permissions
        return None

    def read(self, world, writer, fields, *, officer=False):
        guid_field, rank_field, level_field = fields
        player = world.play.me()
        if player is None:
            raise ValueError("player state has not arrived yet")
        guid = player.u64(guid_field)
        if not guid:
            return {"status": "not_in_guild", "guild": None}

        rank = player.u32(rank_field)
        if officer:
            permissions = self.read_permissions(world, fields)
            if permissions is None:
                return {"status": "permissions_unconfirmed", "guild": {"guid": str(guid)}}
            if not permissions["rights"] & VIEW_OFFICER_NOTE:
                return {"status": "permission_denied", "guild": {"guid": str(guid)}}

        self.pending, self.profile, self.roster, self.officer = str(guid), None, None, officer
        try:
            world.send_packet(QUERY, encode_query(writer, world.char_guid, guid))
            world.send_packet(ROSTER)
            world.play._wait(lambda: self.profile is not None and self.roster is not None, 5.0)
        finally:
            self.pending = None
            self.officer = False

        if player.u64(guid_field) != guid or (officer and player.u32(rank_field) != rank):
            return {"status": "membership_changed", "guild": None}
        data = {"guid": str(guid), "level": player.u32(level_field), "rank_id": player.u32(rank_field)}
        if self.profile is not None:
            data.update(self.profile)
        members = None
        if self.roster is not None:
            available = self.roster["members"]
            actor = next(row for row in available if row["guid"] == str(world.char_guid))
            data["rank_id"] = actor["rank_id"]
            rank_names = {row["id"]: row["name"] for row in data.get("ranks", ())}
            members = [dict(row, rank=rank_names.get(row["rank_id"])) for row in available]
            data.update(motd=self.roster["motd"], description=self.roster["description"],
                        account_count=self.roster["account_count"], member_count=len(available),
                        online_count=sum(member["online"] for member in available))
        status = "unconfirmed"
        if self.profile is not None or self.roster is not None:
            status = "confirmed" if self.profile is not None and self.roster is not None else "partial"
        return {"status": status, "guild": data, "members": members}

    def execute(self, world, writer, fields, verb, args):
        filters = {"online", "officer"} if verb == "guild-roster" else set()
        if set(args) - filters or len(set(args)) != len(args):
            raise ValueError("usage: guild-info, guild-roster [online] [officer], or guild-permissions")
        if verb == "guild-permissions":
            if not membership(world, fields[0]):
                result = {"status": "not_in_guild"}
            else:
                permissions = self.read_permissions(world, fields)
                result = {"status": "confirmed" if permissions is not None else "unconfirmed",
                          "permissions": permissions}
        else:
            result = self.read(world, writer, fields, officer="officer" in args)
            if verb == "guild-info":
                result.pop("members", None)
            elif "online" in args and result.get("members") is not None:
                result["members"] = [row for row in result["members"] if row["online"]]
        emit_data(world, verb.replace("-", "_"), result)
