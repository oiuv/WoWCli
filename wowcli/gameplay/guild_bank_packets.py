"""The build 18414 guild bank packet layouts."""

import struct

from wowcli.packet import PacketGuid


ACTIVATE, QUERY_TAB, LIST = 0x0372, 0x1372, 0x0B79
DEPOSIT_MONEY, WITHDRAW_MONEY, MONEY_CHANGED = 0x0770, 0x07EA, 0x0F68
MONEY_LIMIT, MONEY_LIMIT_REPLY = 0x14DB, 0x0B78
SWAP, BUY_TAB = 0x136A, 0x0251
SET_TAB, QUERY_TEXT, SET_TEXT, TEXT = 0x07C2, 0x0550, 0x04D9, 0x1AE0
QUERY_LOG, LOG = 0x0CD3, 0x0FF0
REPLIES = {LIST, MONEY_CHANGED, MONEY_LIMIT_REPLY, TEXT, LOG}
SLOTS = 98
TABS = 8
EVENT_TYPES = {1: "deposit_item", 2: "withdraw_item", 3: "move_item", 4: "deposit_money", 5: "withdraw_money",
               6: "repair", 7: "move_item", 9: "buy_tab", 10: "cash_flow"}


def _mask(bits, guid, indexes):
    for i in indexes:
        bits.bit(bool(guid >> (i * 8) & 255))


def request_list(writer, pack, guid, tab=None):
    bits = writer()
    if tab is None:
        _mask(bits, guid, (3,))
        bits.bit(True)
        _mask(bits, guid, (0, 7, 1, 5, 2, 6, 4))
        return ACTIVATE, bits.flush() + pack(guid, (), (7, 1, 0, 6, 4, 2, 5, 3))
    _mask(bits, guid, (7, 3))
    bits.bit(True)
    _mask(bits, guid, (0, 2, 4, 1, 6, 5))
    return QUERY_TAB, bytes([tab]) + bits.flush() + pack(guid, (), (3, 7, 6, 4, 2, 5, 0, 1))


def money_packet(pack, guid, amount, withdraw):
    if withdraw:
        body = pack(guid, (1, 3, 7, 6, 5, 0, 4, 2), (0, 7, 4, 2, 1, 6, 3, 5))
    else:
        body = pack(guid, (2, 7, 6, 4, 0, 1, 5, 3), (1, 4, 5, 0, 2, 7, 6, 3))
    return struct.pack("<Q", amount) + body


def swap_packet(writer, pack, guid, bank, count, *, withdraw=False, bag=None, source=None):
    tab, slot, entry = bank
    within_bank = source is not None
    automatic = withdraw and bag is None
    bits = writer()
    _mask(bits, guid, (5,))
    bits.bit(not within_bank)
    _mask(bits, guid, (1,))
    bits.bit(bag is None)
    bits.bit(automatic)
    _mask(bits, guid, (0,))
    bits.bit(not within_bank)
    bits.bit(not within_bank)
    _mask(bits, guid, (2,))
    bits.bit(within_bank)
    _mask(bits, guid, (4, 7, 3))
    bits.bit(bag is None)
    _mask(bits, guid, (6,))
    bits.bit(True)  # No additional bank count field.
    body = struct.pack("<IBBIB", count, slot, int(withdraw), entry, tab)
    body += bits.flush() + pack(guid, (), (2, 6, 5, 4, 0, 3, 1, 7))
    if within_bank:
        from_tab, from_slot, from_entry = source
        body += struct.pack("<IBB", from_entry, from_slot, from_tab)
    elif bag is not None:
        body += bytes(bag)
    return body


def edit_tab_packet(writer, pack, guid, tab, name, icon):
    bits = writer()
    _mask(bits, guid, (5,))
    bits.bits(len(icon), 9)
    _mask(bits, guid, (1, 4, 2, 7, 0, 6, 3))
    bits.bits(len(name), 7)
    return (bytes([tab]) + bits.flush() + pack(guid, (), (7, 4)) + icon
            + pack(guid, (), (5, 1, 0)) + name + pack(guid, (), (2, 3, 6)))


def _text(reader, size):
    return reader.read_string(size).decode("utf-8", errors="replace")


def decode_list(reader):
    tab, money, allowance = reader.read_u32(), reader.read_u64(), reader.read_i32()
    full = bool(reader.read_bit())
    tab_count, item_count = reader.read_bits(21), reader.read_bits(18)
    if tab >= TABS or tab_count > TABS or item_count > SLOTS:
        raise ValueError("invalid guild bank list size")
    labels = [(reader.read_bits(9), reader.read_bits(7)) for _ in range(tab_count)]
    headers = [(bool(reader.read_bit()), reader.read_bits(21)) for _ in range(item_count)]
    items = {}
    for locked, gem_count in headers:
        if gem_count > 3:
            raise ValueError("invalid guild bank socket count")
        flags = reader.read_u32()
        reader.read_u32()
        socket_enchants = [{"index": reader.read_u32(), "id": reader.read_u32()} for _ in range(gem_count)]
        enchantment = reader.read_u32()
        modifier_length = reader.read_u32()
        if modifier_length > 132 or modifier_length % 4:
            raise ValueError("invalid guild bank item modifiers")
        modifiers = {}
        if modifier_length:
            mask = reader.read_u32()
            if mask.bit_count() * 4 + 4 != modifier_length:
                raise ValueError("inconsistent guild bank item modifier size")
            modifiers = {i: reader.read_u32() for i in range(32) if mask & (1 << i)}
        entry, charges, count, slot = (reader.read_u32() for _ in range(4))
        suffix, seed = reader.read_i32(), reader.read_u32()
        if slot >= SLOTS or slot in items:
            raise ValueError("invalid or duplicate guild bank slot")
        items[slot] = ({"entry": entry, "count": count, "locked": locked, "flags": flags, "charges": charges,
                        "socket_enchants": socket_enchants, "enchantment": enchantment, "modifiers": modifiers,
                        "random_property": suffix, "suffix_factor": seed} if entry else None)
    tabs = []
    for icon_size, name_size in labels:
        index = reader.read_u32()
        if index >= TABS:
            raise ValueError("invalid guild bank tab")
        tabs.append({"tab": index + 1, "icon": _text(reader, icon_size), "name": _text(reader, name_size)})
    if reader.remaining():
        raise ValueError("unexpected guild bank list trailer")
    return {"tab": tab, "money_copper": money, "remaining_slots": allowance, "full": full,
            "tabs": tabs, "items": items}


def decode_text(reader):
    tab = reader.read_u32()
    result = _text(reader, reader.read_bits(14))
    if tab >= TABS or reader.remaining():
        raise ValueError("invalid guild bank note")
    return tab, result


def decode_log(reader):
    tab = reader.read_u32()
    cash_flow, count = bool(reader.read_bit()), reader.read_bits(21)
    if tab > TABS or count > reader.remaining() // 5:
        raise ValueError("invalid guild bank log size")
    headers = []
    for _ in range(count):
        money = reader.read_bit()
        guid = PacketGuid()
        guid.masks(reader, (0, 2, 3, 6, 5, 4))
        stack, item = reader.read_bit(), reader.read_bit()
        guid.masks(reader, (7, 1))
        moved = reader.read_bit()
        headers.append((guid, money, stack, item, moved))
    rows = []
    for guid, money, stack, item, moved in headers:
        guid.seqs(reader, (1, 7))
        destination = reader.read_u8() + 1 if moved else None
        guid.seqs(reader, (2,))
        age, event = reader.read_u32(), reader.read_u8()
        guid.seqs(reader, (0, 4))
        entry = reader.read_u32() if item else None
        amount = reader.read_u64() if money else None
        guid.seqs(reader, (6,))
        quantity = reader.read_u32() if stack else (1 if item else None)
        guid.seqs(reader, (5, 3))
        rows.append({"actor_guid": str(guid.value()), "event": EVENT_TYPES.get(event, "unknown"),
                     "event_code": event, "age_seconds": age, "item_id": entry, "count": quantity,
                     "money_copper": amount, "destination_tab": destination})
    value = reader.read_u64() if cash_flow else None
    if reader.remaining():
        raise ValueError("unexpected guild bank log trailer")
    return {"tab": tab, "cash_flow_copper": value, "events": rows}
