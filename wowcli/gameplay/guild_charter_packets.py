"""Guild charter wire layouts for client build 18414."""

import struct

from wowcli.packet import PacketGuid


SHOW_LIST, BUY, SHOW_SIGNATURES, QUERY = 0x037B, 0x12D9, 0x136B, 0x0255
RENAME, OFFER, SIGN, DECLINE, TURN_IN = 0x1F9A, 0x15BE, 0x06DA, 0x1279, 0x0673
LIST, SIGNATURES, DETAILS = 0x10A3, 0x00AA, 0x1083
RENAMED, SIGN_RESULT, TURN_RESULT = 0x082A, 0x06AE, 0x0E13
REPLIES = {LIST, SIGNATURES, DETAILS, RENAMED, SIGN_RESULT, TURN_RESULT}
CHARTER_TYPE = 4

GUID_REQUESTS = {
    SHOW_LIST: ((1, 7, 2, 5, 4, 0, 3, 6), (6, 3, 2, 4, 1, 7, 5, 0)),
    SHOW_SIGNATURES: ((3, 7, 2, 4, 5, 6, 0, 1), (2, 4, 5, 7, 1, 0, 3, 6)),
    QUERY: ((2, 3, 1, 0, 4, 7, 6, 5), (0, 4, 7, 5, 1, 6, 3, 2)),
    SIGN: ((4, 2, 0, 1, 5, 3, 6, 7), (6, 1, 7, 2, 5, 3, 0, 4)),
    DECLINE: ((5, 6, 4, 3, 1, 7, 0, 2), (6, 2, 1, 5, 0, 7, 4, 3)),
    TURN_IN: ((1, 2, 3, 0, 5, 7, 4, 6), (2, 1, 4, 6, 0, 7, 5, 3)),
}
OFFER_MASK = ((1, 4), (1, 1), (0, 2), (1, 6), (0, 1), (1, 2), (0, 4), (1, 3),
              (1, 7), (0, 0), (0, 6), (1, 5), (1, 0), (0, 3), (0, 5), (0, 7))
OFFER_SEQ = ((1, 7), (0, 1), (0, 4), (0, 2), (1, 6), (0, 3), (0, 0), (0, 5),
             (1, 0), (1, 2), (1, 5), (1, 3), (1, 4), (0, 7), (1, 1), (0, 6))
SIGNATURE_MASK = ((1, 1), (0, 3), (1, 3), (0, 4), (0, 0), (1, 7), (1, 5), (0, 1),
                  (0, 5), (0, 7), (1, 0), (1, 6), (0, 6), (1, 2), (1, 4))
RESULT_MASK = ((1, 2), (1, 0), (0, 0), (1, 1), (0, 5), (0, 2), (0, 4), (1, 6),
               (0, 1), (0, 6), (1, 4), (0, 3), (1, 5), (1, 3), (0, 7), (1, 7))
RESULT_SEQ = ((0, 0), (0, 5), (1, 3), (1, 0), (0, 3), (1, 2), (1, 6), (1, 4),
              (1, 1), (0, 6), (0, 7), (1, 7), (0, 2), (0, 1), (1, 5), (0, 4))


def request_guid(pack, opcode, guid):
    prefix = struct.pack("<I", guid & 0xFFFFFFFF) if opcode == QUERY else (b"\x00" if opcode == SIGN else b"")
    return prefix + pack(guid, *GUID_REQUESTS[opcode])


def _mask(bits, guid, order):
    for index in order:
        bits.bit(bool((guid >> (index * 8)) & 0xFF))


def buy_packet(writer, pack, npc, name):
    bits = writer()
    _mask(bits, npc, (5, 2, 3))
    bits.bits(len(name), 7)
    _mask(bits, npc, (4, 1, 7, 0, 6))
    return bits.flush() + name + pack(npc, (), (1, 7, 4, 6, 0, 5, 2, 3))


def rename_packet(writer, pack, guid, name):
    bits = writer()
    bits.bits(len(name), 7)
    _mask(bits, guid, (7, 4, 6, 2, 0, 5, 3, 1))
    return (bits.flush() + pack(guid, (), (4, 1, 7)) + name
            + pack(guid, (), (0, 3, 2, 6, 5)))


def offer_packet(writer, charter, player):
    bits = writer()
    values = (charter.to_bytes(8, "little"), player.to_bytes(8, "little"))
    for guid, index in OFFER_MASK:
        bits.bit(bool(values[guid][index]))
    return bytes(4) + bits.flush() + bytes(values[g][i] ^ 1 for g, i in OFFER_SEQ if values[g][i])


def _guid_fields(reader, values, order, *, payload=False):
    for guid, bit in order:
        if payload:
            values[guid].seqs(reader, (bit,))
        else:
            values[guid].masks(reader, (bit,))


def _text(reader, size):
    return reader.read_string(size).decode("utf-8", errors="replace")


def _done(reader):
    if reader.remaining():
        raise ValueError("unexpected guild charter trailer")


def decode_list(reader):
    npc = PacketGuid()
    npc.masks(reader, (3, 5, 7, 6, 1, 0, 2, 4))
    npc.seqs(reader, (6, 0, 1))
    price = reader.read_u32()
    npc.seqs(reader, (4, 3, 5, 2, 7))
    _done(reader)
    return {"npc_guid": str(npc.value()), "cost_copper": price}


def decode_details(reader):
    counter = reader.read_u32()
    if not reader.read_bit():
        _done(reader)
        return {"charter_id": counter, "found": False}
    if reader.read_bits(60):
        raise ValueError("unexpected guild charter strings")
    owner = PacketGuid()
    owner.masks(reader, (2, 4))
    if reader.read_bits(12):
        raise ValueError("unexpected guild charter fields")
    owner.masks(reader, (0, 7, 3, 6, 5))
    name_length = reader.read_bits(7)
    owner.masks(reader, (1,))
    owner.seqs(reader, (5,))
    reader.skip(4)
    name = _text(reader, name_length)
    reader.skip(4)
    owner.seqs(reader, (4,))
    charter_type = reader.read_u32()
    owner.seqs(reader, (6,))
    reader.skip(4)
    required = reader.read_u32()
    owner.seqs(reader, (1, 7, 0))
    reader.skip(8)
    owner.seqs(reader, (2,))
    deadline = reader.read_u32()
    reader.skip(6)
    owner.seqs(reader, (3,))
    reader.skip(16)
    _done(reader)
    return {"charter_id": counter, "found": True, "owner_guid": str(owner.value()), "guild_name": name,
            "type": charter_type, "required_signatures": required, "reported_deadline_unix": deadline}


def decode_signatures(reader):
    charter, sender = PacketGuid(), PacketGuid()
    _guid_fields(reader, (charter, sender), SIGNATURE_MASK)
    count = reader.read_bits(21)
    if count > 9:
        raise ValueError("invalid charter signature count")
    signed = []
    for _ in range(count):
        guid = PacketGuid()
        guid.masks(reader, (2, 0, 4, 7, 5, 1, 6, 3))
        signed.append(guid)
    charter.masks(reader, (2,))

    for guid in signed:
        guid.seqs(reader, (6, 0, 1, 3, 2, 5, 7, 4))
        reader.skip(4)
    charter.seqs(reader, (6, 5, 4))
    sender.seqs(reader, (4,))
    charter.seqs(reader, (1,))
    counter = reader.read_u32()
    charter.seqs(reader, (2, 3, 7))
    sender.seqs(reader, (5, 6, 3, 7, 1, 0))
    charter.seqs(reader, (0,))
    sender.seqs(reader, (2,))
    _done(reader)
    if not charter.value() or charter.value() & 0xFFFFFFFF != counter:
        raise ValueError("invalid guild charter GUID")
    return {"charter_guid": str(charter.value()), "recipient_guid": str(sender.value()),
            "signatures": [str(guid.value()) for guid in signed]}


def decode_signed(reader):
    charter, player = PacketGuid(), PacketGuid()
    _guid_fields(reader, (charter, player), RESULT_MASK)
    result = reader.read_bits(4)
    _guid_fields(reader, (charter, player), RESULT_SEQ, payload=True)
    _done(reader)
    return {"charter_guid": str(charter.value()), "player_guid": str(player.value()), "result_code": result}


def decode_renamed(reader):
    size = reader.read_bits(7)
    charter = PacketGuid()
    charter.masks(reader, (0, 3, 4, 2, 6, 5, 7, 1))
    charter.seqs(reader, (4, 3, 6, 0, 5, 2, 1, 7))
    name = _text(reader, size)
    _done(reader)
    return {"charter_guid": str(charter.value()), "guild_name": name}


def decode_turn(reader):
    code = reader.read_bits(4)
    _done(reader)
    return code
