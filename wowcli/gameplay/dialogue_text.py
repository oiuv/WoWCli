"""Resolve the realm's NPC dialogue IDs to BroadcastText records."""

import re
import struct


NPC_TEXT_QUERY, NPC_TEXT_UPDATE = 0x0287, 0x140A
REQUEST_HOTFIX, DB_REPLY = 0x158D, 0x103B
BROADCAST_TEXT_HASH = 35137211

COLOR_CONTROL = re.compile(r"\|c[0-9a-fA-F]{8}|\|r")


def display_text(value):
    return COLOR_CONTROL.sub("", value).replace("$B", "\n").replace("$b", "\n")


def decode_npc_text(reader):
    text_id, length = reader.read_u32(), reader.read_u32()
    if length != 64 or reader.remaining() != length + 1:
        raise ValueError("invalid NPC text data size")
    weights = [reader.read_f32() for _ in range(8)]
    ids = [reader.read_u32() for _ in range(8)]
    if not reader.read_bit():
        return text_id, []
    return text_id, [(record, weight) for record, weight in zip(ids, weights) if record]


def _hotfix_string(reader):
    length = reader.read_u16()
    if not length:
        return ""
    value = reader.read_string(length).decode("utf-8", errors="replace")
    if reader.read_u8() != 0:
        raise ValueError("missing BroadcastText string terminator")
    return value


def decode_hotfix(reader):
    record_id = reader.read_u32()
    reader.skip(4)  # Hotfix timestamp.
    if reader.read_u32() != BROADCAST_TEXT_HASH:
        return None
    length = reader.read_u32()
    if length != reader.remaining() or record_id != reader.read_u32():
        raise ValueError("invalid BroadcastText record size or ID")
    reader.skip(4)  # Language.
    variants = [_hotfix_string(reader), _hotfix_string(reader)]
    if reader.remaining() != 36:
        raise ValueError("invalid BroadcastText trailer")
    return record_id, variants


def encode_hotfix(writer, guid, record, table_hash=BROADCAST_TEXT_HASH):
    return encode_hotfix_records(writer, [(guid, record)], table_hash)


def encode_hotfix_records(writer, records, table_hash):
    records = [(guid.to_bytes(8, "little"), record) for guid, record in records]
    bits = writer()
    bits.bits(len(records), 21)
    for parts, _ in records:
        for index in (6, 3, 0, 1, 4, 5, 7, 2):
            bits.bit(parts[index])

    data = bytearray(struct.pack("<I", table_hash) + bits.flush())
    for parts, record in records:
        if parts[1]:
            data.append(parts[1] ^ 1)
        data.extend(struct.pack("<I", record))
        data.extend(parts[index] ^ 1 for index in (0, 5, 6, 4, 7, 2, 3) if parts[index])
    return bytes(data)


class DialogueText:
    def __init__(self):
        self.records = {}
        self.broadcasts = {}

    def receive(self, opcode, reader):
        if opcode == NPC_TEXT_UPDATE:
            text_id, entries = decode_npc_text(reader)
            self.records[text_id] = entries
        else:
            reply = decode_hotfix(reader)
            if reply is not None:
                record, variants = reply
                self.broadcasts[record] = variants, "realm"

    def resolve(self, world, writer, packed_guid, guid, text_id):
        if not text_id:
            return []
        if text_id not in self.records:
            packed = packed_guid(guid, (4, 5, 1, 7, 0, 2, 6, 3), (4, 0, 2, 5, 1, 7, 3, 6))
            world.send_packet(NPC_TEXT_QUERY, struct.pack("<I", text_id) + packed)
            world.play._wait(lambda: text_id in self.records, 2.0)
        lines = []
        for record_id, weight in self.records.get(text_id, []):
            if record_id not in self.broadcasts:
                try:
                    local = world.client_catalog.broadcast_text(record_id)
                except (OSError, ValueError, struct.error):
                    local = None
                if local:
                    self.broadcasts[record_id] = local, "client_data"
                else:
                    world.send_packet(REQUEST_HOTFIX, encode_hotfix(writer, guid, record_id))
                    world.play._wait(lambda: record_id in self.broadcasts, 2.0)
            variants, source = self.broadcasts.get(record_id, ([], None))
            display = (display_text(text) for text in variants if text)
            lines.append({"broadcast_text_id": record_id, "probability": weight,
                          "variants": list(dict.fromkeys(display)), "source": source})
        return lines
