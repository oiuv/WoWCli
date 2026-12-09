"""Read the current character's unlocked void storage."""

from wowcli.packet import PacketGuid


QUERY = 0x0140
CONTENTS = 0x008B
NPC_FLAG = 0x20000000
UNLOCKED_FLAG = 0x20000000
_MASKS = (
    (0, 1), (0, 3), (1, 1), (0, 2), (1, 2), (0, 5), (0, 0), (1, 6),
    (1, 5), (0, 4), (1, 7), (1, 3), (1, 4), (1, 0), (0, 6), (0, 7),
)


def decode_contents(reader):
    count = reader.read_bits(7)
    if count > 80:
        raise ValueError("too many void storage items")
    guids = [(PacketGuid(), PacketGuid()) for _ in range(count)]
    for pair in guids:
        for which, index in _MASKS:
            pair[which].masks(reader, (index,))
    items = []
    for creator, item in guids:
        creator.seqs(reader, (4, 7))
        item.seqs(reader, (6,))
        creator.seqs(reader, (6,))
        item.seqs(reader, (2,))
        upgrade = reader.read_u32()
        item.seqs(reader, (7, 3))
        creator.seqs(reader, (0,))
        entry = reader.read_u32()
        item.seqs(reader, (0,))
        random_property = reader.read_i32()
        creator.seqs(reader, (2, 5, 3))
        slot = reader.read_u32()
        item.seqs(reader, (5, 1))
        suffix_factor = reader.read_u32()
        item.seqs(reader, (4,))
        creator.seqs(reader, (1,))
        items.append({"guid": str(item.value()), "entry": entry, "slot": slot, "upgrade_id": upgrade,
                      "creator_guid": str(creator.value()), "random_property_id": random_property,
                      "suffix_factor": suffix_factor})
    if reader.remaining():
        raise ValueError("unexpected void storage contents data")
    return items


class VoidStorage:
    def __init__(self):
        self.items = None
        self.received = 0

    def receive(self, reader):
        self.items = decode_contents(reader)
        self.received += 1

    def refresh(self, world, encode_guid, npc, player_flags):
        if not world.play.me().u32(player_flags) & UNLOCKED_FLAG:
            raise ValueError("the character's void storage is locked")
        received = self.received
        body = encode_guid(npc.guid, (1, 5, 6, 0, 7, 2, 3, 4), (1, 6, 4, 3, 7, 0, 2, 5))
        world.send_packet(QUERY, body)
        world.play._wait(lambda: self.received != received, 5.0)
        if self.received == received:
            raise ValueError("the realm did not return void storage contents")
        return self.items
