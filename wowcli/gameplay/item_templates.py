"""Realm item templates from the build 18414 Item-sparse hotfix reply."""

from dataclasses import dataclass

from wowcli.gameplay import dialogue_text
from wowcli.gameplay.loot_packets import ITEM_SPARSE_HASH


@dataclass(frozen=True)
class ItemTemplate:
    name: str
    colors: tuple[int, int, int]
    bonus: int
    gem_properties: int
    stats: tuple[tuple[int, int], ...] = ()


def decode_template(reader):
    entry, _timestamp, table_hash, length = (reader.read_u32() for _ in range(4))
    if table_hash != ITEM_SPARSE_HASH:
        return None
    if length != reader.remaining() or reader.read_u32() != entry:
        raise ValueError("invalid Item-sparse hotfix record")
    reader.skip(24 * 4)  # Quality through ContainerSlots.
    stat_types = tuple(reader.read_u32() for _ in range(10))
    stat_values = tuple(reader.read_i32() for _ in range(10))
    stats = tuple((kind, value) for kind, value in zip(stat_types, stat_values) if kind or value)
    reader.skip(55 * 4)  # Stat allocation through Bonding.
    strings = []
    for _ in range(5):
        size = reader.read_u16()
        value = reader.read_string(size)
        if size and reader.read_u8() != 0:
            raise ValueError("invalid Item-sparse hotfix string")
        strings.append(value)
    reader.skip(14 * 4)  # PageText through TotemCategory.
    colors = tuple(reader.read_u32() for _ in range(3))
    reader.skip(3 * 4)  # Socket content fields.
    bonus, gem_properties = reader.read_u32(), reader.read_u32()
    if reader.remaining() != 7 * 4:
        raise ValueError("unexpected Item-sparse hotfix layout")
    return entry, ItemTemplate(strings[0].decode("utf-8", errors="replace"), colors, bonus, gem_properties, stats)


class ItemTemplates:
    def __init__(self):
        self.records = {}

    def receive(self, reader):
        decoded = decode_template(reader)
        if decoded:
            entry, template = decoded
            self.records[entry] = template

    def fetch(self, world, writer_type, items):
        missing = {entry: guid for guid, entry in items if entry not in self.records}
        for entry, guid in missing.items():
            body = dialogue_text.encode_hotfix(writer_type, guid, entry, ITEM_SPARSE_HASH)
            world.send_packet(dialogue_text.REQUEST_HOTFIX, body)
        if missing:
            world.play._wait(lambda: missing.keys() <= self.records.keys(), 5.0)
            unresolved = missing.keys() - self.records.keys()
            if unresolved:
                entries = ", ".join(str(entry) for entry in sorted(unresolved))
                raise ValueError(f"server item templates unavailable for entries: {entries}")
