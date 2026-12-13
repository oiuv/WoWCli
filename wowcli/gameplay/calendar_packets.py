"""Mists of Pandaria 5.4.8 (18414) calendar packet layouts."""

from datetime import datetime, timezone
import re
import struct

from wowcli.packet import PacketGuid


# InstanceLockouts handles these alerts alongside the other save notices.
LOCKOUT_ADDED, LOCKOUT_REMOVED = 0x0CAB, 0x11E0
LOCKOUT_CHANGES = {LOCKOUT_ADDED, LOCKOUT_REMOVED}
GET_CALENDAR, CALENDAR = 0x1F9F, 0x1A0A
GET_EVENT, EVENT = 0x030C, 0x12AE
ADD_EVENT, UPDATE_EVENT, REMOVE_EVENT = 0x0A37, 0x1F8D, 0x0C61
INVITE, INVITE_RESULT, RSVP, REMOVE_INVITE = 0x1D8E, 0x15C3, 0x1FB8, 0x0962
SIGNUP = 0x01E3
GET_PENDING, PENDING, ERROR = 0x0813, 0x0A3F, 0x142A
INVITE_ALERT, UPDATE_ALERT, REMOVE_ALERT, UNINVITE_ALERT = 0x0A9F, 0x0A0E, 0x049B, 0x122B
REPLIES = {
    CALENDAR, EVENT, INVITE_RESULT, PENDING, ERROR,
    INVITE_ALERT, UPDATE_ALERT, REMOVE_ALERT, UNINVITE_ALERT,
}

TYPES = ("raid", "dungeon", "pvp", "meeting", "other", "heroic")
STATUSES = (
    "invited", "accepted", "declined", "confirmed", "out", "standby",
    "signed_up", "not_signed_up", "tentative", "removed",
)


def decode_time(value):
    if not value:
        return None
    return datetime(
        2000 + ((value >> 24) & 31), ((value >> 20) & 15) + 1,
        ((value >> 14) & 63) + 1, (value >> 6) & 31, value & 63,
    ).isoformat(timespec="minutes")


def observed_utc_offset(local_time, unix_time):
    """Both timestamps come from the same calendar snapshot, one with minute precision."""
    if not local_time or not unix_time:
        return None
    utc = datetime.fromtimestamp(unix_time, timezone.utc).replace(tzinfo=None, second=0)
    minutes = int((datetime.fromisoformat(local_time) - utc).total_seconds() // 60)
    return minutes if abs(minutes) <= 14 * 60 else None


def encode_time(value):
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", value):
        raise ValueError("Enter realm-local time as YYYY-MM-DDTHH:MM.")
    date = datetime.fromisoformat(value)
    if not 2000 <= date.year <= 2031:
        raise ValueError("The 18414 calendar supports years 2000 through 2031.")
    weekday = (date.weekday() + 1) % 7
    return (
        (date.year - 2000) << 24 | (date.month - 1) << 20 | (date.day - 1) << 14
        | weekday << 11 | date.hour << 6 | date.minute
    )


def _text(reader, size):
    if reader.remaining() < size:
        raise ValueError("Truncated calendar string.")
    return reader.read_string(size).decode("utf-8", errors="replace")


def _packed_bytes(value):
    return int(value).to_bytes(8, "little")


def _bit_fields(writer, *fields):
    for guid, index in fields:
        writer.bit(guid[index] != 0)


def _byte_fields(*fields):
    return bytes(guid[index] ^ 1 for guid, index in fields if guid[index])


def _masks(reader, *fields):
    for guid, index in fields:
        guid.parts[index] = reader.read_bit()


def _seqs(reader, *fields):
    for guid, index in fields:
        guid.parts[index] = reader.read_byte_seq(guid.parts[index])


def _enum(labels, value):
    return labels[value] if value < len(labels) else value


def _event(reader, c, g, title_size):
    _seqs(reader, (c, 5), (g, 3))
    title = _text(reader, title_size)
    g.seqs(reader, (7,))
    dungeon = reader.read_i32()
    _seqs(reader, (c, 0), (c, 4), (g, 2), (c, 7), (c, 2))
    date = decode_time(reader.read_u32())
    _seqs(reader, (c, 3), (c, 1), (g, 6), (g, 1), (c, 6))
    flags = reader.read_u32()
    g.seqs(reader, (4, 5, 0))
    return {
        "event_id": str(reader.read_u64()), "title": title, "at": date,
        "creator_guid": str(c.value()), "guild_guid": str(g.value()),
        "dungeon": dungeon, "flags": flags, "type": _enum(TYPES, reader.read_u8()),
    }


def decode_lockout_change(opcode, reader):
    # CalendarHandler.cpp uses the raw uint32 InstanceSave ID.
    guid = PacketGuid()
    if opcode == LOCKOUT_ADDED:
        guid.masks(reader, (3, 1, 2, 0, 4, 7, 5, 6))
        guid.seqs(reader, (6,))
        difficulty = reader.read_u32()
        guid.seqs(reader, (0, 4, 5, 3, 2))
        map_id = reader.read_u32()
        guid.seqs(reader, (1,))
        timestamp = decode_time(reader.read_u32())
        reset = max(0, reader.read_i32())
        guid.seqs(reader, (7,))
        row = {"action": "added", "realm_time": timestamp, "reset_seconds": reset}
    elif opcode == LOCKOUT_REMOVED:
        difficulty, map_id = reader.read_u32(), reader.read_u32()
        guid.masks(reader, (2, 0, 4, 6, 5, 7, 3, 1))
        guid.seqs(reader, (6, 1, 7, 3, 4, 5, 0, 2))
        row = {"action": "removed"}
    else:
        raise ValueError("unknown calendar lockout change")
    if reader.remaining() or not 0 < guid.value() <= 0xFFFFFFFF:
        raise ValueError("invalid calendar lockout change")
    return dict(row, instance_id=guid.value(), map_id=map_id, difficulty_id=difficulty)


def _lockout(reader, guid):
    difficulty = reader.read_u32()
    guid.seqs(reader, (3, 0, 1, 5))
    remaining = reader.read_u32()
    map_id = reader.read_u32()
    guid.seqs(reader, (2, 7, 6, 4))
    return {
        "instance_guid": str(guid.value()), "instance_id": guid.value(), "map_id": map_id,
        "difficulty": difficulty, "remaining_seconds": remaining,
    }


def _holiday(reader, texture_size):
    # HandleCalendarGetCalendar interleaves dates, durations, flags and a
    # variable-length texture name. The word indices below exclude the string.
    words = [reader.read_u32() for _ in range(35)]
    texture = _text(reader, texture_size)
    words.extend(reader.read_u32() for _ in range(16))
    dates = (1, 35, 29, 38, 25, 43, 15, 0, 7, 21, 13, 48, 3, 11, 6, 39, 4, 44, 28, 18, 27, 5, 34, 16, 9, 30)
    durations = (26, 22, 12, 41, 33, 50, 14, 10, 20, 37)
    return {"holiday_id": words[32], "texture": texture, "looping": bool(words[49]),
            "filter_type": words[8] if words[8] < 0x80000000 else words[8] - (1 << 32),
            "packed_dates": [words[i] for i in dates], "durations": [words[i] for i in durations]}


def _invite(reader, sender):
    sender.seqs(reader, (2,))
    invite_id = str(reader.read_u64())
    status = _enum(STATUSES, reader.read_u8())
    sender.seqs(reader, (6, 3, 4, 1, 0))
    event_id = str(reader.read_u64())
    sender.seqs(reader, (7, 5))
    return {
        "invite_id": invite_id, "event_id": event_id, "sender_guid": str(sender.value()),
        "invite_status": status, "rank": reader.read_u8(), "guild_invite": bool(reader.read_u8()),
    }


def decode_calendar(reader):
    reset_count = reader.read_bits(20)
    holiday_count = reader.read_bits(16)
    lockouts = []
    for _ in range(reader.read_bits(20)):
        guid = PacketGuid()
        guid.masks(reader, (6, 7, 2, 1, 5, 4, 0, 3))
        lockouts.append(guid)
    textures = [reader.read_bits(6) for _ in range(holiday_count)]
    invitations = []
    for _ in range(reader.read_bits(19)):
        sender = PacketGuid()
        sender.masks(reader, (1, 2, 6, 7, 3, 0, 4, 5))
        invitations.append(sender)
    events = []
    for _ in range(reader.read_bits(19)):
        c, g = PacketGuid(), PacketGuid()
        _masks(reader, (c, 2), (g, 1), (g, 7), (c, 4), (g, 5), (g, 6), (g, 3), (g, 4), (c, 7))
        title_size = reader.read_bits(8)
        _masks(reader, (c, 1), (g, 2), (g, 0), (c, 0), (c, 3), (c, 6), (c, 5))
        events.append((c, g, title_size))
    event_rows = [_event(reader, *event) for event in events]
    lockout_rows = [_lockout(reader, guid) for guid in lockouts]
    holidays = [_holiday(reader, length) for length in textures]
    invite_rows = [_invite(reader, sender) for sender in invitations]
    realm_time = decode_time(reader.read_u32())
    resets = [
        {"map_id": reader.read_i32(), "remaining_seconds": reader.read_i32(), "offset": reader.read_i32()}
        for _ in range(reset_count)
    ]
    reader.read_u32()  # Calendar base date
    unix_time = reader.read_u32()
    return {
        "events": event_rows, "invitations": invite_rows, "realm_time": realm_time,
        "server_unix_time": unix_time, "lockouts": lockout_rows,
        "observed_utc_offset_minutes": observed_utc_offset(realm_time, unix_time),
        "holidays": holidays, "raid_resets": resets,
    }


def _attendee(reader, guid, note_size):
    packed_response_time = reader.read_u32()
    guid.seqs(reader, (5,))
    guild_member = bool(reader.read_u8())
    guid.seqs(reader, (1, 2, 6))
    note = _text(reader, note_size)
    level = reader.read_u8()
    guid.seqs(reader, (7,))
    rank = reader.read_u8()
    invite_id = str(reader.read_u64())
    guid.seqs(reader, (0, 3, 4))
    status = _enum(STATUSES, reader.read_u8())
    # The creator's initial confirmed row carries a fixed time from the realm.
    response_time = None if rank == 2 and status == "confirmed" else decode_time(packed_response_time)
    return {
        "invitee_guid": str(guid.value()), "invite_id": invite_id, "rank": rank,
        "invite_status": status, "responded_at": response_time,
        "level": level, "note": note, "guild_member": guild_member,
    }


def decode_event(reader):
    attendees = []
    for _ in range(reader.read_bits(20)):
        guid = PacketGuid()
        guid.masks(reader, (1, 2, 0, 7, 3, 5, 6))
        note_size = reader.read_bits(8)
        guid.masks(reader, (4,))
        attendees.append((guid, note_size))
    title_size = reader.read_bits(8)
    c, g = PacketGuid(), PacketGuid()
    _masks(reader, (c, 2), (c, 0), (g, 4), (g, 5), (c, 1), (c, 5), (c, 3), (g, 6))
    description_size = reader.read_bits(11)
    _masks(reader, (g, 1), (g, 7), (c, 6), (g, 2), (g, 0), (c, 4), (g, 3), (c, 7))
    invites = [_attendee(reader, *row) for row in attendees]
    c.seqs(reader, (0, 5))
    flags = reader.read_u32()
    _seqs(reader, (g, 1), (c, 7), (c, 3))
    date = decode_time(reader.read_u32())
    _seqs(reader, (g, 6), (c, 4))
    dungeon = reader.read_i32()
    lock_date = decode_time(reader.read_u32())
    g.seqs(reader, (4,))
    kind = _enum(TYPES, reader.read_u8())
    title = _text(reader, title_size)
    _seqs(reader, (c, 6), (g, 3), (c, 2), (g, 7), (c, 1))
    description = _text(reader, description_size)
    g.seqs(reader, (2, 5, 0))
    return {
        "event_id": str(reader.read_u64()), "send_type": reader.read_u8(),
        "creator_guid": str(c.value()), "guild_guid": str(g.value()), "flags": flags,
        "title": title, "description": description, "at": date, "lock_at": lock_date,
        "type": kind, "dungeon": dungeon, "invites": invites,
    }


def decode_invite_result(reader):
    reader.read_u8()  # Signup
    status = _enum(STATUSES, reader.read_u8())
    invite_id = str(reader.read_u64())
    level = reader.read_u8()
    event_id = str(reader.read_u64())
    invitee = PacketGuid()
    invitee.masks(reader, (6, 4, 1, 3, 7, 0, 2, 5))
    has_response_time = not reader.read_bit()
    reader.read_bit()  # Clear pending
    invitee.seqs(reader, (7, 0, 5))
    response_time = decode_time(reader.read_u32()) if has_response_time else None
    invitee.seqs(reader, (2, 3, 4, 1, 6))
    return {
        "event_id": event_id, "invite_id": invite_id, "invitee_guid": str(invitee.value()),
        "invite_status": status, "level": level, "responded_at": response_time,
    }


def decode_invite_alert(reader):
    event_id = str(reader.read_u64())
    dungeon = reader.read_i32()
    kind = _enum(TYPES, reader.read_u8())
    invite_id = str(reader.read_u64())
    flags = reader.read_u32()
    status = _enum(STATUSES, reader.read_u8())
    date = decode_time(reader.read_u32())
    rank = reader.read_u8()
    c, g, s = PacketGuid(), PacketGuid(), PacketGuid()
    _masks(
        reader, (g, 7), (c, 6), (g, 4), (g, 0), (c, 3), (s, 1), (g, 5), (c, 2),
        (c, 0), (g, 1), (c, 5), (g, 6), (g, 3), (s, 6), (s, 2), (c, 4), (c, 7),
        (s, 4), (c, 1), (s, 3), (g, 2), (s, 0),
    )
    title_size = reader.read_bits(8)
    s.masks(reader, (5, 7))
    _seqs(reader, (c, 5), (g, 6), (g, 0), (c, 6), (s, 5), (s, 4))
    title = _text(reader, title_size)
    _seqs(
        reader, (c, 0), (c, 1), (g, 2), (g, 7), (s, 6), (g, 1), (c, 2), (s, 3), (s, 7),
        (s, 0), (c, 3), (s, 2), (c, 7), (g, 5), (g, 4), (g, 3), (s, 1), (c, 4),
    )
    return {
        "event_id": event_id, "invite_id": invite_id, "title": title, "at": date,
        "type": kind, "dungeon": dungeon, "flags": flags, "rank": rank, "invite_status": status,
        "creator_guid": str(c.value()), "guild_guid": str(g.value()), "sender_guid": str(s.value()),
    }


def decode_update_alert(reader):
    flags = reader.read_u32()
    kind = _enum(TYPES, reader.read_u8())
    lock_date = decode_time(reader.read_u32())
    old_date = decode_time(reader.read_u32())
    event_id = str(reader.read_u64())
    date = decode_time(reader.read_u32())
    dungeon = reader.read_i32()
    reader.read_bit()  # Clear pending
    description_size = reader.read_bits(11)
    title_size = reader.read_bits(8)
    return {
        "event_id": event_id, "at": date, "old_at": old_date, "lock_at": lock_date,
        "flags": flags, "type": kind, "dungeon": dungeon,
        "title": _text(reader, title_size), "description": _text(reader, description_size),
    }


def decode_remove_alert(reader):
    return {"event_id": str(reader.read_u64()), "at": decode_time(reader.read_u32())}


def decode_uninvite_alert(reader):
    flags = reader.read_u32()
    status = _enum(STATUSES, reader.read_u8())
    return dict(decode_remove_alert(reader), flags=flags, invite_status=status)


def decode_error(reader):
    size = reader.read_bits(8) * 2 + reader.read_bit()
    command, error = reader.read_u8(), reader.read_u8()
    return {"command_code": command, "error_code": error, "detail": _text(reader, size)}


def encode_add(writer, own_guid, event, flags):
    title = event["title"].encode()
    description = event["description"].encode()
    guid = _packed_bytes(own_guid)
    header = struct.pack(
        "<IIiIB", 100, flags, event["dungeon"], encode_time(event["at"]), TYPES.index(event["type"]),
    )
    bits = writer()
    bits.bits(1, 22)
    bits.bits(len(description), 11)
    _bit_fields(bits, *((guid, index) for index in (7, 2, 6, 3, 5, 1, 0, 4)))
    bits.bits(len(title), 8)
    before_status = _byte_fields(*((guid, index) for index in (4, 2, 3, 1, 0, 6, 7)))
    return header + bits.flush() + before_status + b"\x03" + _byte_fields((guid, 5)) + b"\x02" + title + description


def encode_edit(writer, event_id, own_invite_id, event):
    title = event["title"].encode()
    description = event["description"].encode()
    e, i = _packed_bytes(event_id), _packed_bytes(own_invite_id)
    kind = event["type"]
    type_id = TYPES.index(kind) if isinstance(kind, str) else kind
    header = struct.pack(
        "<IiIIB", 100, event["dungeon"], encode_time(event["at"]), event["flags"], type_id,
    )
    bits = writer()
    _bit_fields(
        bits, (e, 4), (e, 5), (e, 2), (i, 4), (e, 7), (e, 0), (i, 5), (i, 3),
        (e, 6), (e, 1), (i, 6), (i, 2), (i, 7), (i, 1), (i, 0),
    )
    bits.bits(len(description), 11)
    bits.bits(len(title), 8)
    _bit_fields(bits, (e, 3))
    before_title = _byte_fields((i, 6), (e, 0), (i, 7), (i, 3), (e, 6), (i, 1), (e, 2))
    before_description = _byte_fields((i, 5), (i, 4), (e, 5), (e, 3), (i, 0), (e, 4))
    tail = _byte_fields((e, 1), (i, 2), (e, 7))
    return header + bits.flush() + before_title + title + before_description + description + tail


def encode_invite(writer, event_id, own_invite_id, name, guild_event):
    name = name.encode()
    bits = writer()
    bits.bit(False)
    bits.bits(len(name), 9)
    bits.bit(guild_event)
    return struct.pack("<QQ", int(event_id), int(own_invite_id)) + bits.flush() + name


def encode_signup(writer, event_id, tentative):
    bits = writer()
    bits.bit(tentative)
    return struct.pack("<Q", int(event_id)) + bits.flush()


def encode_uninvite(writer, event_id, own_invite_id, invite):
    guid = _packed_bytes(invite["invitee_guid"])
    bits = writer()
    _bit_fields(bits, *((guid, index) for index in (6, 3, 2, 4, 5, 7, 0, 1)))
    sequence = _byte_fields(*((guid, index) for index in (0, 4, 7, 3, 5, 1, 2, 6)))
    return struct.pack("<QQQ", int(invite["invite_id"]), int(own_invite_id), int(event_id)) + bits.flush() + sequence
