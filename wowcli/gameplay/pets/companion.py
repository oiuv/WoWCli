"""Resolve a visible player's summoned Battle Pet name without opening a journal."""

import struct

from wowcli.gameplay import targeting
from wowcli.gameplay.pets import families
from wowcli.packet import BitWriter


QUERY, RESPONSE = 0x1CE0, 0x1540
# Indices 0..7 select world GUID bytes. 8..15 select journal ID bytes.
MASKS = (2, 14, 11, 3, 15, 4, 1, 0, 8, 7, 5, 6, 9, 10, 13, 12)
BYTES = (5, 9, 0, 12, 3, 11, 1, 6, 14, 8, 10, 7, 2, 15, 4, 13)


def encode(guid, pet_id):
    fields = struct.pack("<QQ", guid, pet_id)
    bits = BitWriter()
    for i in MASKS:
        bits.bit(fields[i])
    return bits.flush() + bytes(fields[i] ^ 1 for i in BYTES if fields[i])


def decode(reader):
    pet_id, timestamp, entry = reader.read_u64(), reader.read_u32(), reader.read_u32()
    if not reader.read_bit():
        return None
    size = reader.read_bits(8)
    if any(reader.read_bits(7) for _ in range(5)) or reader.read_bit() or reader.remaining() != size:
        raise ValueError("unsupported companion name fields")
    return pet_id, entry, timestamp, reader.read_string(size).decode("utf-8")


def _visible(world, owner, fields):
    # Only the creature bearing the public battle-pet ID is a valid name target.
    summoned, created, companion = fields
    matches = [obj for obj in world.play.objs.values()
               if obj.kind == "unit" and obj.u64(companion) and obj.entry
               and (obj.u64(summoned) or obj.u64(created)) == owner.guid]
    return matches[0] if len(matches) == 1 else None


class Names:
    def __init__(self):
        self.pending = self.reply = None

    def receive(self, reader):
        result = decode(reader)
        if result and result[:2] == self.pending:
            self.reply = result[2:]

    def inspect(self, world, fields, args):
        if len(args) > 1:
            raise ValueError("usage: pet-inspect [NAME_OR_GUID]")
        owner = targeting.visible_unit(world, args[0] if args else None)
        if owner.kind != "player":
            raise ValueError("choose the visible player who summoned the companion")
        result = {"owner_guid": str(owner.guid), "request_sent": False}
        unit = _visible(world, owner, fields)
        if unit is None:
            return dict(result, status="not_observed")

        pet_id, entry = unit.u64(fields[2]), unit.entry
        try:
            species, family = world.client_catalog.battle_pet_species_by_creature.get(entry, (None, None))
        except (OSError, ValueError, struct.error):
            species = family = None
        record = world.quest_discovery.creature(world, entry)
        result.update(guid=str(unit.guid), pet_id=str(pet_id), entry=entry,
                      species=species, family=family, family_name=families.name(family),
                      name=(record or {}).get("name"))

        def changed():
            return (world.play.objs.get(owner.guid) is not owner or _visible(world, owner, fields) is not unit
                    or unit.u64(fields[2]) != pet_id or unit.entry != entry)

        if changed():
            return dict(result, status="changed")
        self.pending, self.reply = (pet_id, entry), None
        try:
            world.send_packet(QUERY, encode(unit.guid, pet_id))
            result["request_sent"] = True
            world.play._wait(lambda: self.reply is not None or changed(), 3., step=.05)
            if changed():
                return dict(result, status="changed")
            if self.reply is None:
                return dict(result, status="unconfirmed")
            timestamp, nickname = self.reply
            return dict(result, status="confirmed", nickname=nickname, name_timestamp=timestamp)
        finally:
            self.pending = self.reply = None
