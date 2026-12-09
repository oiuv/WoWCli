"""Guild Finder request and response layouts for client build 18414."""

import struct

from wowcli.packet import PacketGuid


BROWSE, GET_RECRUITS, GET_POST, SET_POST = 0x159A, 0x057A, 0x1450, 0x1D9F
BROWSE_REPLY, POST, RECRUITS, RECRUITS_CHANGED = 0x0F69, 0x1B71, 0x0E68, 0x0B71
REPLIES = {BROWSE_REPLY, POST, RECRUITS, RECRUITS_CHANGED}


def post_packet(writer, level, availability, roles, interests, listed, comment):
    bits = writer()
    bits.bits(len(comment), 10)
    bits.bit(listed)
    return struct.pack("<IIII", level, availability, roles, interests) + bits.flush() + comment


def _text(reader, size):
    if size > reader.remaining():
        raise ValueError("truncated guild finder text")
    return reader.read_string(size).decode("utf-8", errors="replace")


def _done(reader):
    if reader.remaining():
        raise ValueError("unexpected guild finder trailer")


def decode_browse(reader):
    count = reader.read_bits(18)
    if count > reader.remaining() // 46:
        raise ValueError("invalid guild finder browse count")
    headers = []
    for _ in range(count):
        guild = PacketGuid()
        guild.masks(reader, (6, 5, 4, 0, 1))
        comment = reader.read_bits(10)
        guild.masks(reader, (3,))
        name = reader.read_bits(7)
        guild.masks(reader, (7, 2))
        headers.append((guild, name, comment))
    rows = []
    for guild, name, comment in headers:
        guild.seqs(reader, (3,))
        background, pending = reader.read_u32(), bool(reader.read_u8())
        guild.seqs(reader, (0,))
        achievement = reader.read_u32()
        guild.seqs(reader, (2,))
        interests, style, level, availability, roles = (reader.read_u32() for _ in range(5))
        guild.seqs(reader, (5,))
        reader.skip(4)
        title, icon = _text(reader, name), reader.read_u32()
        reader.skip(1)
        guild.seqs(reader, (7,))
        border_color = reader.read_u32()
        guild.seqs(reader, (6,))
        reader.skip(4)
        text = _text(reader, comment)
        border_style, members = reader.read_u32(), reader.read_u32()
        guild.seqs(reader, (1, 4))
        rows.append({"guild_guid": str(guild.value()), "name": title, "comment": text,
                     "guild_level": level, "pending": pending, "member_count": members,
                     "achievement_points": achievement, "roles": roles, "interests": interests,
                     "availability": availability, "emblem": {"style": style, "color": icon,
                     "background_color": background, "border_style": border_style, "border_color": border_color}})
    _done(reader)
    return rows


def decode_recruits(reader):
    count = reader.read_bits(18)
    if count > reader.remaining() // 32:
        raise ValueError("invalid guild recruit count")
    headers = []
    for _ in range(count):
        player = PacketGuid()
        player.masks(reader, (7,))
        name = reader.read_bits(6)
        player.masks(reader, (1, 0, 2, 4, 3, 6))
        comment = reader.read_bits(10)
        player.masks(reader, (5,))
        headers.append((player, name, comment))
    rows = []
    for player, name, comment in headers:
        player.seqs(reader, (2, 7, 1))
        note, age = _text(reader, comment), reader.read_i32()
        player.seqs(reader, (0,))
        reader.skip(4)
        class_id, roles = reader.read_i32(), reader.read_i32()
        player.seqs(reader, (4,))
        expiry, level = reader.read_i32(), reader.read_i32()
        player.seqs(reader, (3,))
        title, active = _text(reader, name), bool(reader.read_u32())
        player.seqs(reader, (6, 5))
        availability, interests = reader.read_i32(), reader.read_i32()
        rows.append({"player_guid": str(player.value()), "name": title, "comment": note, "class_id": class_id,
                     "level": level, "active": active, "elapsed_seconds": age, "expires_in_seconds": max(0, expiry),
                     "roles": roles, "availability": availability, "interests": interests})
    timestamp = reader.read_u32()
    _done(reader)
    return {"recruits": rows, "server_time_unix": timestamp}


def decode_post(reader):
    if not reader.read_bit():
        _done(reader)
        return None
    listed = bool(reader.read_bit())
    comment_size = reader.read_bits(10)
    comment = _text(reader, comment_size)
    interests, roles, level = (reader.read_u32() for _ in range(3))
    reader.skip(4)
    availability = reader.read_u32()
    _done(reader)
    return {"listed": listed, "comment": comment, "interests": interests,
            "roles": roles, "level_requirement": level, "availability": availability}
