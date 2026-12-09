"""Native saved-instance records for a 5.4.8 character."""

import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


REQUEST, REPLY = 0x0A87, 0x16BF


def decode_reply(reader):
    count = reader.read_bits(20)
    if count * 16 > reader.remaining():
        raise ValueError("invalid instance lockout count")

    headers = []
    for _ in range(count):
        guid = PacketGuid()
        guid.masks(reader, (1, 2, 6))
        extended = bool(reader.read_bit())
        guid.masks(reader, (0, 5, 4))
        expired = not reader.read_bit()
        guid.masks(reader, (7, 3))
        headers.append((guid, extended, expired))

    rows = []
    for guid, extended, expired in headers:
        guid.seqs(reader, (7, 6, 4, 2, 0))
        # The realm writes reset time minus now, which may already be negative.
        reset_seconds = max(0, reader.read_i32())
        encounter_mask = reader.read_u32()
        guid.seqs(reader, (1,))
        map_id, difficulty_id = reader.read_u32(), reader.read_u32()
        guid.seqs(reader, (3, 5))
        rows.append({"instance_guid": str(guid.value()), "map_id": map_id, "difficulty_id": difficulty_id,
                     "reset_seconds": reset_seconds, "encounter_mask": encounter_mask,
                     "extended": extended, "expired": expired})
    if reader.remaining():
        raise ValueError("unexpected instance lockout trailer")
    return rows


def _name(catalog, kind, record_id):
    try:
        record = catalog.lookup(kind, record_id)
    except (OSError, ValueError, struct.error):
        return None
    return record["name"] if record else None


class InstanceLockouts:
    def __init__(self):
        self.rows = None

    def receive(self, reader):
        self.rows = decode_reply(reader)

    def execute(self, world, args):
        if len(args) > 1 or (args and not args[0].isdecimal()):
            raise ValueError("usage: instance-lockouts [MAP_ID]")
        map_id = int(args[0]) if args else None

        self.rows = None
        world.send_packet(REQUEST, b"")
        confirmed = world.play._wait(lambda: self.rows is not None, 5)
        rows = None
        if confirmed:
            rows = [
                dict(row, map_name=_name(world.client_catalog, "map", row["map_id"]),
                     difficulty_name=_name(world.client_catalog, "difficulty", row["difficulty_id"]))
                for row in self.rows if map_id is None or row["map_id"] == map_id
            ]
        emit_data(world, "instance_lockouts", {"status": "confirmed" if confirmed else "unconfirmed",
                                              "map_id": map_id, "lockouts": rows})
