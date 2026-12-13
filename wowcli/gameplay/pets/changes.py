"""Incremental Battle Pet Journal messages sent by BattlePetMgr, build 18414."""

from collections import deque

from wowcli.gameplay.pets.capture import quality_name
from wowcli.packet import PacketGuid
from wowcli.session import emit_data, recent_events


UPDATED, SLOT, REMOVED = 0x041A, 0x16AF, 0x18AB
MESSAGES = {
    UPDATED: "SMSG_BATTLE_PET_UPDATE", SLOT: "SMSG_BATTLE_PET_SLOT_UPDATE",
    REMOVED: "SMSG_BATTLE_PET_DELETED",
}


def _update(reader):
    # This realm sends exactly one pet per message. The bit and byte
    # layouts differ from the full journal even for the same pet.
    if reader.read_bits(19) != 1:
        raise ValueError("expected a single pet")
    guid = PacketGuid()
    guid.masks(reader, (4, 1, 7))
    quality = not reader.read_bit()
    breed = not reader.read_bit()
    guid.masks(reader, (5,))
    reader.read_bit()
    guid.masks(reader, (2,))
    flags = not reader.read_bit()
    reader.read_bit()
    guid.masks(reader, (6, 3))
    size = reader.read_bits(7)
    guid.masks(reader, (0,))
    notification = bool(reader.read_bit())
    guid.seqs(reader, (1,))
    pet = {"kind": "updated", "notification": notification,
           "nickname": reader.read_string(size).decode("utf-8", errors="replace"),
           "health": reader.read_u32(), "species": reader.read_u32()}
    guid.seqs(reader, (0,))
    pet["power"], pet["speed"] = reader.read_u32(), reader.read_u32()
    pet["breed"] = reader.read_u16() if breed else 0
    guid.seqs(reader, (4,))
    pet["creature"], pet["max_health"] = reader.read_u32(), reader.read_u32()
    guid.seqs(reader, (6,))
    pet["quality"] = reader.read_u8() if quality else 0
    pet["quality_name"] = quality_name(pet["quality"])
    guid.seqs(reader, (2, 3))
    pet["xp"] = reader.read_u16()
    guid.seqs(reader, (7,))
    pet["flags"] = reader.read_u16() if flags else 0
    guid.seqs(reader, (5,))
    pet["display"], pet["level"] = reader.read_u32(), reader.read_u16()
    pet["pet_id"] = guid.value()
    return pet


def _slot(reader):
    if reader.read_bits(25) != 1:
        raise ValueError("expected a single pet slot")
    reader.read_bit()
    if reader.read_bit():
        raise ValueError("missing pet slot number")
    reader.read_bits(3)
    guid = PacketGuid()
    guid.masks(reader, (4, 5, 2, 1, 0, 3, 7, 6))
    notification = bool(reader.read_bit())
    guid.seqs(reader, (0, 3, 2, 1, 6, 4, 5, 7))
    slot = reader.read_u8() + 1
    if slot > 3:
        raise ValueError("invalid pet slot")
    return {"kind": "slot", "notification": notification, "slot": slot, "pet_id": guid.value()}


def _removed(reader):
    guid = PacketGuid()
    guid.masks(reader, (0, 4, 7, 6, 1, 5, 2, 3))
    guid.seqs(reader, (6, 1, 7, 0, 4, 3, 5, 2))
    return {"kind": "removed", "pet_id": guid.value()}


class Changes:
    def __init__(self):
        self.history = deque(maxlen=50)

    def receive(self, world, opcode, reader):
        notice = {UPDATED: _update, SLOT: _slot, REMOVED: _removed}[opcode](reader)
        if reader.remaining() or (opcode != SLOT and not notice["pet_id"]):
            raise ValueError("invalid battle pet change")
        notice["pet_id"] = str(notice["pet_id"])
        self.history.append(notice)
        emit_data(world, "pet_change", notice)
        return notice

    def query(self, args):
        return {"changes": recent_events(self.history, "pet-changes", args)}
