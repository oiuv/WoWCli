"""Build 18414 loot presentation and transaction packets."""

import struct

from wowcli.packet import PacketGuid


RESPONSE, REMOVED, RELEASED, RELEASE_ALL = 0x128A, 0x0C3E, 0x123F, 0x0E2B
MONEY_CLEARED, MONEY_NOTIFY, AREA_TARGETS = 0x1632, 0x14C0, 0x0C32
OPEN, RELEASE, STORE, MONEY = 0x1CE2, 0x0840, 0x0354, 0x02F6
OPEN_ITEM = 0x1D10
ASSIGNMENT = 0x1C3F
MASTER_LIST, MASTER_GIVE, ITEM_PUSH = 0x02BF, 0x1DE1, 0x0E0A
MASTER_SLOT = 2
ITEM_SPARSE_HASH = 0x919BE54E
AVAILABLE = {3, 4}


def _pair(reader, source, loot, order, *, masks=False):
    for token in order.split():
        guid = source if token[0] == "s" else loot
        index = int(token[1])
        if masks:
            guid.masks(reader, (index,))
        else:
            guid.seqs(reader, (index,))


def _exact(reader):
    if reader.remaining():
        raise ValueError("unexpected bytes at the end of a loot packet")


def decode_assignment(reader):
    """Read Group::SendLooter and the no-player form broadcast by Unit::Kill."""
    source, master, looter = PacketGuid(), PacketGuid(), PacketGuid()
    source.masks(reader, (5,))
    has_master = reader.read_bit()
    if has_master:
        master.masks(reader, (4, 6, 0, 7, 5, 2, 3, 1))
    source.masks(reader, (1,))
    has_looter = reader.read_bit()
    source.masks(reader, (4, 3, 2))
    if has_looter:
        looter.masks(reader, (2, 3, 4, 5, 6, 0, 1, 7))
    source.masks(reader, (7, 0, 6))
    looter.seqs(reader, (7, 1, 0, 6, 5, 3, 4, 2))
    master.seqs(reader, (4, 5, 6, 3, 2, 7, 0, 1))
    source.seqs(reader, (5, 1, 6, 2, 3, 0, 7, 4))
    _exact(reader)
    if not source.value() or has_master != bool(master.value()) or has_looter != bool(looter.value()):
        raise ValueError("invalid loot assignment GUID")
    return source.value(), looter.value(), master.value()


def _item(reader, slot_type):
    suffix, count, entry = (reader.read_u32() for _ in range(3))
    modifiers_size = reader.read_u32()
    if modifiers_size > reader.remaining():
        raise ValueError("invalid loot item modifier length")
    reader.skip(modifiers_size)
    random_property, slot, display = reader.read_i32(), reader.read_u8(), reader.read_u32()
    return {"slot": slot, "entry": entry, "count": count, "slot_type": slot_type,
            "available": slot_type in AVAILABLE, "display_id": display,
            "suffix_factor": suffix, "random_property_id": random_property}


def _view(reader, *, denied):
    source, loot = PacketGuid(), PacketGuid()
    reader.read_bits(2)
    source.masks(reader, (4,))
    currency_count = reader.read_bits(20)
    _pair(reader, source, loot, "l2 l3 l7 l1 s6 s7", masks=True)
    has_money = not reader.read_bit()
    personal = bool(reader.read_bit())
    reader.read_bit()
    area = bool(reader.read_bit())
    _pair(reader, source, loot, "s5 l6", masks=True)
    if denied and (currency_count or has_money or not personal or area):
        raise ValueError("invalid denied loot window")
    if currency_count > 255:
        raise ValueError("invalid loot currency count")

    item_count = 0 if denied else reader.read_bits(19)
    if item_count > 255:
        raise ValueError("invalid loot item count")
    if not denied:
        loot.masks(reader, (0,))
    item_slots = []
    for _ in range(item_count):
        item_slots.append(reader.read_bits(3))
        reader.read_bits(5)
    source.masks(reader, (1, 0))
    currency_slots = [reader.read_bits(3) for _ in range(currency_count)]
    _pair(reader, source, loot, "l5 s3 l4", masks=True)
    reader.read_bit()
    source.masks(reader, (2,))

    items = [_item(reader, slot_type) for slot_type in item_slots]
    loot.seqs(reader, (2,))
    copper = reader.read_u32() if has_money else 0
    _pair(reader, source, loot, "l7 s5 l3 l4")
    loot_type = reader.read_u8()
    _pair(reader, source, loot, "s4 l5")
    currencies = []
    for slot_type in currency_slots:
        count, slot, currency_id = reader.read_u32(), reader.read_u8(), reader.read_u32()
        currencies.append({"slot": slot, "currency_id": currency_id, "count": count, "slot_type": slot_type})
    _pair(reader, source, loot, "s2 s3 l1 s0 l0 s6 s7 s1 l6")
    _exact(reader)
    slots = [row["slot"] for row in items + currencies]
    if len(slots) != len(set(slots)) or not source.value() or not loot.value():
        raise ValueError("invalid loot window identifiers")
    return {"source_guid": source.value(), "loot_guid": loot.value(), "loot_type": loot_type,
            "permitted": not denied, "personal": personal, "area": area, "money_copper": copper,
            "items": items, "currencies": currencies}


def decode_response(reader_type, body):
    try:
        return _view(reader_type(body), denied=False)
    except (IndexError, ValueError, struct.error) as exc:
        try:
            return _view(reader_type(body), denied=True)
        except (IndexError, ValueError, struct.error):
            raise exc from None


def decode_removed(reader):
    source, loot = PacketGuid(), PacketGuid()
    _pair(reader, source, loot, "s7 s0 s2 l0 l1 l2 l7 l6 l5 s1 s5 s6 l3 l4 s3 s4", masks=True)
    _pair(reader, source, loot, "l1 s7 l7 l0 s6 s2 l5 l3 l2 s0 s5 s1")
    slot = reader.read_u8()
    _pair(reader, source, loot, "l6 s3 s4 l4")
    _exact(reader)
    return source.value(), loot.value(), slot


def decode_released(reader):
    source, loot = PacketGuid(), PacketGuid()
    _pair(reader, source, loot, "l0 l7 l5 s0 l4 l6 s1 l2 s5 l3 s3 s2 s4 l1 s6 s7", masks=True)
    _pair(reader, source, loot, "s1 l1 s2 s5 l5 l7 l3 s0 l2 l0 s3 s6 l6 s4 l4 s7")
    _exact(reader)
    return source.value(), loot.value()


def decode_money_cleared(reader):
    loot = PacketGuid()
    loot.masks(reader, (6, 0, 4, 1, 3, 5, 2, 7))
    loot.seqs(reader, (0, 4, 2, 7, 1, 5, 3, 6))
    _exact(reader)
    return loot.value()


def decode_money_notify(reader):
    shared = not reader.read_bit()
    copper = reader.read_u32()
    _exact(reader)
    return {"received_copper": copper, "shared": shared}


def decode_item_flags(reader):
    entry = reader.read_u32()
    reader.skip(4)  # Hotfix timestamp.
    if reader.read_u32() != ITEM_SPARSE_HASH:
        return None
    length = reader.read_u32()
    if length != reader.remaining() or length < 12 or reader.read_u32() != entry:
        raise ValueError("invalid item template reply")
    reader.skip(4)  # Quality.
    return entry, reader.read_u32()


def decode_area_count(reader):
    count = reader.read_u32()
    _exact(reader)
    return count


def take_packet(writer_type, entries):
    bits = writer_type()
    bits.bits(len(entries), 23)
    pending = [(guid.to_bytes(8, "little"), slot) for guid, slot in entries]
    for guid, _ in pending:
        for index in (2, 7, 0, 6, 5, 3, 1, 4):
            bits.bit(bool(guid[index]))
    body = bytearray(bits.flush())
    for guid, slot in pending:
        body.extend(guid[index] ^ 1 for index in (0, 4, 1, 7, 6, 5, 3, 2) if guid[index])
        body.append(slot)
    return bytes(body)


def decode_master_list(reader):
    loot = PacketGuid()
    loot.masks(reader, (1,))
    count = reader.read_bits(24)
    if count > 40:
        raise ValueError("invalid master loot candidate count")
    loot.masks(reader, (5,))
    candidates = [PacketGuid() for _ in range(count)]
    for player in candidates:
        player.masks(reader, (4, 1, 2, 5, 3, 7, 0, 6))
    loot.masks(reader, (2, 0, 6, 7, 3, 4))

    loot.seqs(reader, (3, 0, 2))
    for player in candidates:
        player.seqs(reader, (1, 3, 7, 2, 0, 6, 4, 5))
    loot.seqs(reader, (7, 1, 6, 4, 5))
    _exact(reader)
    guids = tuple(player.value() for player in candidates)
    if not loot.value() or 0 in guids:
        raise ValueError("invalid master loot GUID")
    return loot.value(), guids


def master_give_packet(writer_type, loot, slot, recipient):
    target, view = recipient.to_bytes(8, "little"), loot.to_bytes(8, "little")
    bits = writer_type()
    for index in (0, 2, 4, 1, 7, 6):
        bits.bit(bool(target[index]))
    bits.bits(1, 23)
    for index in (6, 1, 7, 0, 3, 4, 5, 2):
        bits.bit(bool(view[index]))
    for index in (3, 5):
        bits.bit(bool(target[index]))
    body = bytearray(bits.flush())
    body.append(slot)
    body.extend(view[index] ^ 1 for index in (3, 0, 6, 7, 1, 4, 2, 5) if view[index])
    body.extend(target[index] ^ 1 for index in (4, 5, 2, 3, 6, 0, 7, 1) if target[index])
    return bytes(body)


def decode_item_push(reader):
    item, player = PacketGuid(), PacketGuid()
    _pair(reader, item, player, "s2 l4 s5", masks=True)
    reader.read_bit()  # Display in chat.
    player.masks(reader, (1,))
    received = bool(reader.read_bit())
    _pair(reader, item, player, "s4 l6 l5 l7 l0 s0 s7 l2 s6", masks=True)
    bonus = bool(reader.read_bit())
    _pair(reader, item, player, "l3 s1", masks=True)
    created = bool(reader.read_bit())
    item.masks(reader, (3,))

    _pair(reader, item, player, "l1 s1")
    reader.skip(4)  # Pet species.
    _pair(reader, item, player, "s0 l5 l2")
    suffix = reader.read_u32()
    item.seqs(reader, (7,))
    reader.skip(4)  # Pet quality.
    entry, random_property = reader.read_u32(), reader.read_i32()
    item.seqs(reader, (6,))
    reader.skip(4)  # Pet breed.
    total = reader.read_u32()
    _pair(reader, item, player, "s2 l0")
    count = reader.read_u32()
    _pair(reader, item, player, "l7 s5 l4")
    slot, bag = reader.read_u32(), reader.read_u8()
    player.seqs(reader, (3, 6))
    reader.skip(4)  # Pet level.
    item.seqs(reader, (3, 4))
    _exact(reader)
    if not player.value() or not entry or not count:
        raise ValueError("invalid item receipt")
    return {"recipient_guid": str(player.value()), "entry": entry, "count": count,
            "inventory_total": total, "bag": bag, "slot": None if slot == 0xFFFFFFFF else slot,
            "random_property_id": random_property, "suffix_factor": suffix,
            "received": received, "created": created, "bonus": bonus}
