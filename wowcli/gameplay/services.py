"""Find NPC services and interact with trainers."""

import math
import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


TRAINER_LIST_REQUEST, TRAINER_LIST = 0x034B, 0x189F
TRAINER_FLAG, FLIGHT_MASTER_FLAG = 0x10, 0x2000
COMMANDS = {"npc-services", "trainer-list"}


def decode_trainer(reader):
    guid = PacketGuid()
    guid.masks(reader, (4, 5))
    count, title_length = reader.read_bits(19), reader.read_bits(11)
    guid.masks(reader, (6, 2, 7, 1, 3, 0))
    guid.seqs(reader, (4,))
    if count * 30 + title_length + 8 > reader.remaining():
        raise ValueError("invalid trainer list size")
    spells = []
    for _ in range(count):
        level, price, spell = reader.read_u8(), reader.read_u32(), reader.read_u32()
        prerequisites = [reader.read_u32() for _ in range(3)]
        skill, rank, state = reader.read_u32(), reader.read_u32(), reader.read_u8()
        spells.append({"spell_id": spell, "cost_copper": price, "required_level": level,
                       "required_spells": [item for item in prerequisites if item],
                       "required_skill": skill, "required_rank": rank, "state": state})
    title = reader.read_string(title_length).decode("utf-8", errors="replace")
    guid.seqs(reader, (6, 7, 1, 3))
    entry = reader.read_u32()
    guid.seqs(reader, (5, 0, 2))
    return {"guid": str(guid.value()), "entry": entry, "title": title,
            "trainer_type": reader.read_u32(), "spells": spells}


DECODERS = {TRAINER_LIST: decode_trainer}


class NpcServices:
    def __init__(self):
        self.replies = {}

    def receive(self, opcode, reader):
        self.replies[opcode] = DECODERS[opcode](reader)

    def list_nearby(self, world, field, radius):
        found = []
        for obj in world.play.objs.values():
            if obj.kind != "unit" or not obj.position():
                continue
            flags = obj.u32(field)
            distance = math.dist(world.pos, obj.position())
            if distance > radius or not flags & (TRAINER_FLAG | FLIGHT_MASTER_FLAG):
                continue
            found.append({"guid": str(obj.guid), "entry": obj.entry, "position": obj.position(),
                          "distance": round(distance, 1), "trainer": bool(flags & TRAINER_FLAG),
                          "flightmaster": bool(flags & FLIGHT_MASTER_FLAG)})
        for item in found:
            item["name"] = (world.quest_discovery.creature(world, item["entry"]) or {}).get("name")
        return sorted(found, key=lambda item: item["distance"])

    def open_trainer(self, world, encode, npc):
        self.replies.pop(TRAINER_LIST, None)
        request = encode(npc.guid, (0, 2, 7, 6, 1, 4, 5, 3), (3, 6, 7, 5, 1, 0, 2, 4))
        world.send_packet(TRAINER_LIST_REQUEST, request)
        if not world.play._wait(lambda: self.replies.get(TRAINER_LIST, {}).get("guid") == str(npc.guid), 5.0):
            raise ValueError("trainer list not received")
        return self.replies[TRAINER_LIST]

    def client_record(self, world, kind, record_id):
        try:
            return world.client_catalog.lookup(kind, record_id) or {}
        except (OSError, ValueError, struct.error):
            return {}

    def execute(self, world, encode, npc_flags, command, args):
        if command == "npc-services":
            if len(args) > 1:
                raise ValueError("usage: npc-services [RADIUS]")
            radius = float(args[0]) if args else 100.0
            if not math.isfinite(radius) or radius <= 0:
                raise ValueError("radius must be positive")
            data = {"nearby": self.list_nearby(world, npc_flags, radius)}
        else:
            if len(args) != 1:
                raise ValueError("trainer-list requires an NPC entry")
            entry = int(args[0])
            npc = world.play.goto_object(command, args, entry, ("unit",), 3.5, 90.0, 15.0,
                                         pred=lambda obj: bool(obj.u32(npc_flags) & TRAINER_FLAG))
            data = self.open_trainer(world, encode, npc)
            for spell in data["spells"]:
                record = self.client_record(world, "spell", spell["spell_id"])
                spell["name"] = record.get("name")
        emit_data(world, command.replace("-", "_"), data)
