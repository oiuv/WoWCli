"""Query the realm's visible online characters through the 18414 Who list."""

import shlex
import struct
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


REQUEST, REPLY = 0x18A3, 0x161B
INTERVAL = 5.0
OPTIONS = {"min", "max", "zone", "race", "class", "guild"}


def _ids(value, label, max_id, max_entries):
    if value is None:
        return []
    ids = list(dict.fromkeys(int(part) for part in value.split(",")))
    if len(ids) > max_entries or not all(1 <= item <= max_id for item in ids):
        raise ValueError(f"who {label} accepts up to {max_entries} IDs from 1 to {max_id}")
    return ids


def parse(line):
    options = {}
    name = ""
    terms = []
    for arg in shlex.split(line)[1:]:
        key, given, value = arg.partition("=")
        if not given and not name and arg:
            name = arg
        elif key == "text" and given and value:
            terms.append(value)
        elif key in OPTIONS and given and value and key not in options:
            options[key] = value
        else:
            raise ValueError("invalid who filter. Use help for the command syntax.")
    low, high = int(options.get("min", 1)), int(options.get("max", 255))
    if not 1 <= low <= high <= 255:
        raise ValueError("who levels must satisfy 1 <= min <= max <= 255")
    if len(terms) > 4:
        raise ValueError("who accepts up to four text filters")
    return {"name": name, "min_level": low, "max_level": high,
            "zones": _ids(options.get("zone"), "zone", 0x7FFFFFFF, 10),
            "classes": _ids(options.get("class"), "class", 31, 31),
            "races": _ids(options.get("race"), "race", 31, 31),
            "guild": options.get("guild", ""), "text": terms}


def _text(value, max_bytes):
    data = value.encode("utf-8")
    if len(data) > max_bytes or bytes(1) in data:
        raise ValueError(f"who search text must fit in {max_bytes} UTF-8 bytes and contain no NUL")
    return data


def encode_request(writer, query):
    name, guild = _text(query["name"], 63), _text(query["guild"], 127)
    terms = [_text(term, 127) for term in query["text"]]
    zones = query["zones"]
    classes = sum(1 << item for item in query["classes"]) if query["classes"] else 0xFFFFFFFF
    races = sum(1 << item for item in query["races"]) if query["races"] else 0xFFFFFFFF

    bits = writer()
    bits.bits(0, 3)  # Show enemies, exact-name flag, extra server information.
    bits.bits(0, 9)  # Guild realm name length.
    bits.bit(0)      # Show arena players.
    bits.bits(len(name), 6)
    bits.bits(len(zones), 4)
    bits.bits(0, 9)  # Player realm name length.
    bits.bits(len(guild), 7)
    bits.bits(len(terms), 3)
    for term in terms:
        bits.bits(len(term), 7)
    limits = struct.pack("<4I", classes, races, query["max_level"], query["min_level"])
    return limits + bits.flush() + b"".join(terms) + struct.pack(f"<{len(zones)}I", *zones) + name + guild


def _header(reader):
    account, player, guild = PacketGuid(), PacketGuid(), PacketGuid()
    account.masks(reader, (2,))
    player.masks(reader, (2,))
    account.masks(reader, (7,))
    guild.masks(reader, (5,))
    guild_length = reader.read_bits(7)
    account.masks(reader, (1, 5))
    guild.masks(reader, (7,))
    player.masks(reader, (5,))
    reader.read_bit()
    guild.masks(reader, (1,))
    player.masks(reader, (6,))
    guild.masks(reader, (2,))
    player.masks(reader, (4,))
    guild.masks(reader, (0, 3))
    account.masks(reader, (6,))
    reader.read_bit()
    player.masks(reader, (1,))
    guild.masks(reader, (4,))
    account.masks(reader, (0,))
    declined_length = sum(reader.read_bits(7) for _ in range(5))
    player.masks(reader, (3,))
    guild.masks(reader, (6,))
    player.masks(reader, (0,))
    account.masks(reader, (4, 3))
    player.masks(reader, (7,))
    return account, player, guild, guild_length, declined_length, reader.read_bits(6)


def _row(reader, header):
    account, player, guild, guild_length, declined_length, name_length = header
    player.seqs(reader, (1,))
    reader.skip(4)  # Player realm ID.
    player.seqs(reader, (7,))
    reader.skip(4)  # Guild realm ID.
    player.seqs(reader, (4,))
    name = reader.read_string(name_length).decode("utf-8", errors="replace")
    guild.seqs(reader, (1,))
    player.seqs(reader, (0,))
    guild.seqs(reader, (2, 0, 4))
    player.seqs(reader, (3,))
    guild.seqs(reader, (6,))
    reader.skip(4)  # Account ID.
    guild_name = reader.read_string(guild_length).decode("utf-8", errors="replace")
    guild.seqs(reader, (3,))
    account.seqs(reader, (4,))
    class_id = reader.read_u8()
    account.seqs(reader, (7,))
    player.seqs(reader, (6, 2))
    reader.skip(declined_length)
    account.seqs(reader, (2, 3))
    race_id = reader.read_u8()
    guild.seqs(reader, (7,))
    account.seqs(reader, (1, 5, 6))
    player.seqs(reader, (5,))
    account.seqs(reader, (0,))
    gender = reader.read_u8()
    guild.seqs(reader, (5,))
    level, zone = reader.read_u8(), reader.read_i32()
    return {"guid": str(player.value()), "name": name, "guild": guild_name or None,
            "class_id": class_id, "race_id": race_id, "gender": gender, "level": level, "zone_id": zone}


def decode_reply(reader):
    count = reader.read_bits(6)
    headers = [_header(reader) for _ in range(count)]
    players = [_row(reader, header) for header in headers]
    if reader.remaining():
        raise ValueError("unexpected Who list trailer")
    return players


class WhoQuery:
    def __init__(self):
        self.players = None
        self.next_request = 0.0

    def execute(self, world, writer, line):
        query = parse(line)
        payload = encode_request(writer, query)
        remaining = self.next_request - time.monotonic()
        if remaining > 0:
            emit_data(world, "who_result", {"status": "cooldown", "query": query,
                                            "retry_after_seconds": round(remaining, 3)})
            return
        self.next_request = time.monotonic() + INTERVAL
        self.players = None
        world.send_packet(REQUEST, payload)
        received = world.play._wait(lambda: self.players is not None, INTERVAL)
        players = [row for row in self.players or [] if query["min_level"] <= row["level"] <= query["max_level"]]
        for row in players:
            try:
                zone = world.client_catalog.lookup("area", row["zone_id"]) or {}
            except (OSError, ValueError, struct.error):
                zone = {}
            row["zone_name"] = zone.get("name")
        emit_data(world, "who_result", {"status": "returned" if received else "unconfirmed",
                                       "query": query, "count": len(players), "players": players})
