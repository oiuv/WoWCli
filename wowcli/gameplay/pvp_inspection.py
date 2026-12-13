"""Inspect one visible player's honor and rated seasons, build 18414."""

import struct

from wowcli.gameplay import inspection
from wowcli.gameplay.pvp_record import BRACKETS
from wowcli.packet import PacketGuid, packed_guid


REQUEST_HONOR, HONOR = 0x19C3, 0x1A1E
REQUEST_RATED, RATED = 0x0882, 0x041F


def decode_honor(reader):
    lifetime = reader.read_u32()
    yesterday, today = reader.read_u16(), reader.read_u16()
    reader.read_u8()  # This realm always sends rank zero.
    guid = PacketGuid()
    guid.masks(reader, (2, 1, 6, 4, 5, 3, 7, 0))
    guid.seqs(reader, (1, 3, 6, 7, 2, 4, 5, 0))
    return guid.value(), {"today": today, "yesterday": yesterday, "lifetime": lifetime}


def decode_rated(reader):
    guid = PacketGuid()
    guid.masks(reader, (4, 2, 3, 6, 0, 5, 7, 1))
    count = reader.read_bits(3)
    if count > len(BRACKETS):
        raise ValueError("too many rated brackets")
    rows = {}
    for _ in range(count):
        wins, rating, games = reader.read_u32(), reader.read_u32(), reader.read_u32()
        reader.read_string(16)  # Four reserved uint32 fields.
        slot = reader.read_u8()
        if slot >= len(BRACKETS) or BRACKETS[slot] in rows:
            raise ValueError("invalid rated bracket")
        rows[BRACKETS[slot]] = {"rating": rating, "season": {"games": games, "wins": wins}}
    guid.seqs(reader, (1, 7, 3, 2, 0, 5, 6, 4))
    return guid.value(), rows


REPLIES = {HONOR: decode_honor, RATED: decode_rated}


class PvpInspection:
    def __init__(self):
        self.pending = None
        self.replies = {}

    def receive(self, opcode, reader):
        if self.pending is None:
            return
        guid, data = REPLIES[opcode](reader)
        if reader.remaining():
            raise ValueError("unexpected PvP inspection trailer")
        if guid == self.pending:
            self.replies[opcode] = data

    def query(self, world, realm, args):
        guid = inspection.visible_player(world, args, "pvp-inspect")
        name = world.char_name if guid == world.char_guid else world.social.names.get(guid)
        self.replies.clear()
        self.pending = guid
        try:
            world.send_packet(REQUEST_HONOR, packed_guid(guid, (4, 3, 6, 1, 0, 2, 5, 7), (0, 5, 1, 4, 2, 6, 7, 3)))
            target = packed_guid(guid, (0, 2, 5, 1, 6, 4, 3, 7), (7, 3, 1, 5, 4, 0, 2, 6))
            world.send_packet(REQUEST_RATED, struct.pack("<I", realm) + target)
            world.play._wait(lambda: self.replies.keys() == REPLIES.keys(), 4.0)
        finally:
            self.pending = None
        status = "received" if len(self.replies) == 2 else "partial" if self.replies else "unconfirmed"
        return {"guid": str(guid), "name": name, "status": status,
                "honorable_kills": self.replies.get(HONOR), "brackets": self.replies.get(RATED)}
