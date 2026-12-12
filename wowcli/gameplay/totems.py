"""Track the four owner-specific totem slots and dismiss one observed summon."""

import time

from wowcli.gameplay import spellbook
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


CREATED, DESTROY = 0x1C8F, 0x1263
COMMANDS = {"totems", "totem-dismiss"}


def decode_created(reader):
    guid = PacketGuid()
    guid.masks(reader, (6, 1, 2, 5, 3, 4, 7, 0))
    duration = reader.read_u32()
    spell = reader.read_u32()
    guid.seqs(reader, (3, 4, 5, 6, 0, 2))
    slot = reader.read_u8() + 1
    guid.seqs(reader, (1, 7))
    if slot > 4 or not guid.value() or reader.remaining():
        raise ValueError("invalid totem creation")
    return {"slot": slot, "guid": str(guid.value()), "spell_id": spell, "duration_ms": duration}


class Totems:
    def __init__(self):
        self.slots = {}

    def receive(self, world, reader):
        row = decode_created(reader)
        row["name"] = spellbook.describe_spell(world, row["spell_id"], [])["name"]
        self.slots[row["slot"]] = (time.monotonic(), row)
        emit_data(world, "totem_created", row)

    def forget(self, guid):
        # The new summon can arrive before the old object's removal.
        for slot, (_, row) in self.slots.items():
            if int(row["guid"]) == guid:
                del self.slots[slot]
                break

    def describe(self, world, slot):
        start, row = self.slots[slot]
        elapsed = int((time.monotonic() - start) * 1000)
        remaining = max(0, row["duration_ms"] - elapsed) if row["duration_ms"] else None
        obj = world.play.objs.get(int(row["guid"]))
        return dict(row, remaining_ms=remaining, visible=obj is not None,
                    entry=obj.entry if obj else None, position=obj.position() if obj else None)

    def dismiss(self, world, pack, args):
        if len(args) not in (1, 2) or (len(args) == 2 and not args[1].startswith("guid=")):
            raise ValueError("usage: totem-dismiss SLOT [guid=GUID]")
        slot = int(args[0])
        if not 1 <= slot <= 4:
            raise ValueError("totem slot must be between 1 and 4")
        expected = int(args[1][5:]) if len(args) == 2 else None
        if slot not in self.slots:
            return {"slot": slot, "status": "empty"}
        current = self.slots[slot]
        row = self.describe(world, slot)
        guid = int(row["guid"])
        if expected is not None and expected != guid:
            return dict(row, status="different_totem")
        if world.play.vehicle or world.play.is_dead() or world.play.me() is None:
            return dict(row, status="not_controlled")
        if not row["visible"] or row["remaining_ms"] == 0:
            return dict(row, status="not_active")

        payload = pack(guid, (4, 2, 1, 3, 0, 6, 7, 5), (6, 2, 4, 1, 5, 0, 3, 7))
        map_id = world.map_id
        world.send_packet(DESTROY, bytes([slot - 1]) + payload)
        changed = world.play._wait(lambda: self.slots.get(slot) is not current, 3.0)
        status = "unconfirmed"
        if changed and world.map_id == map_id:
            status = "replaced" if slot in self.slots else "removed"
        return dict(row, status=status)

    def execute(self, world, pack, verb, args):
        if verb == "totem-dismiss":
            emit_data(world, "totem_dismiss", self.dismiss(world, pack, args))
            return
        if args:
            raise ValueError("usage: totems")
        emit_data(world, "totems", {"totems": [self.describe(world, i) for i in sorted(self.slots)]})
