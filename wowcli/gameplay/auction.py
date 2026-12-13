"""Browse auction listings through an ordinary auctioneer on build 18414."""

import struct
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


AUCTIONEER_FLAG = 0x00200000
HELLO_REQUEST = 0x0379
SEARCH_REQUEST = 0x02EA
HELLO = 0x10A7
SEARCH_RESULT = 0x0982
COMMAND = "auction-search"

_PAGE_SIZE = 50
_NO_FILTER = 0xFFFFFFFF
_ENCHANTMENT_SLOTS = 8  # PROP_ENCHANTMENT_SLOT_0, Item.h
_MODIFIER_COUNT = 6     # ITEM_MODIFIER_INDEX_MAX, Item.h
_FILTERS = {
    "item-class": "item_class", "item-subclass": "item_subclass",
    "inventory-type": "inventory_type", "quality": "quality",
}
_OPTIONS = {"offset", "min-level", "max-level", "usable", *_FILTERS}


def decode_hello(reader):
    guid = PacketGuid()
    guid.masks(reader, (6, 7, 3))
    enabled = bool(reader.read_bit())
    guid.masks(reader, (4, 2, 5, 0, 1))
    guid.seqs(reader, (3,))
    house_id = reader.read_u32()
    guid.seqs(reader, (4, 2, 7, 1, 0, 6, 5))
    if reader.remaining():
        raise ValueError("invalid auction house reply")
    return {"guid": guid.value(), "house_id": house_id, "enabled": enabled}


def _decode_listing(reader):
    auction_id, entry = reader.read_u32(), reader.read_u32()
    enchantments = []
    for slot in range(_ENCHANTMENT_SLOTS):
        enchantment_id, duration, charges = reader.read_u32(), reader.read_u32(), reader.read_u32()
        if enchantment_id:
            enchantments.append({"slot": slot, "id": enchantment_id, "duration": duration, "charges": charges})

    mask = reader.read_u32()
    modifiers = [
        {"index": index, "value": reader.read_u32()}
        for index in range(_MODIFIER_COUNT) if mask & (1 << index)
    ]
    random_property = reader.read_i32()
    suffix_factor, count = reader.read_u32(), reader.read_u32()
    spell_charges = reader.read_i32()
    reader.read_u32()  # unused
    seller = reader.read_u64()
    start_bid, outbid_increment, buyout = reader.read_u64(), reader.read_u64(), reader.read_u64()
    time_left_ms = reader.read_u32()
    bidder, current_bid = reader.read_u64(), reader.read_u64()
    return {
        "auction_id": auction_id, "entry": entry, "count": count,
        "start_bid_copper": start_bid, "outbid_increment_copper": outbid_increment,
        "buyout_copper": buyout or None, "current_bid_copper": current_bid,
        "time_left_ms": time_left_ms, "seller_guid": str(seller),
        "bidder_guid": str(bidder) if bidder else None,
        "random_property_id": random_property, "suffix_factor": suffix_factor,
        "spell_charges": spell_charges, "enchantments": enchantments, "modifiers": modifiers,
    }


def decode_listings(reader, limit=None):
    count = reader.read_u32()
    # Each row needs at least 180 bytes, followed by the 8-byte page trailer.
    if (limit is not None and count > limit) or count > (reader.remaining() - 8) // 180:
        raise ValueError("invalid auction page size")
    listings = [_decode_listing(reader) for _ in range(count)]
    total, delay = reader.read_u32(), reader.read_u32()
    if total < count or delay > 10000 or reader.remaining():
        raise ValueError("invalid auction page trailer")
    return {"returned": count, "total": total, "search_delay_ms": delay, "listings": listings}


def decode_search(reader):
    return decode_listings(reader, _PAGE_SIZE)


def _number(options, name, maximum, default=0):
    value = int(options[name]) if name in options else default
    if value is not None and not 0 <= value <= maximum:
        raise ValueError(f"{name} must be between 0 and {maximum}")
    return value


def search_parameters(query, options):
    if set(options) - _OPTIONS:
        raise ValueError("unknown auction search option")
    if len(query) >= 2 and query[0] == query[-1] and query[0] in ("'", '"'):
        query = query[1:-1]
    if len(query.encode("utf-8")) > 255 or "\x00" in query:
        raise ValueError("auction search text must fit in 255 UTF-8 bytes")
    minimum = _number(options, "min-level", 255)
    maximum = _number(options, "max-level", 255)
    if maximum and (not minimum or maximum < minimum):
        raise ValueError("max-level requires a min-level from 1 through max-level")
    filters = {value: _number(options, key, _NO_FILTER - 1, None) for key, value in _FILTERS.items()}
    return dict(filters, query=query, offset=_number(options, "offset", _NO_FILTER),
                min_level=minimum, max_level=maximum, usable=bool(_number(options, "usable", 1)))


def search_packet(writer, auctioneer, search):
    def filter_value(key):
        value = search[key]
        return _NO_FILTER if value is None else value

    query = search["query"].encode("utf-8")
    header = struct.pack(
        "<IIIBBBIII", filter_value("inventory_type"), search["offset"], filter_value("item_class"),
        0, search["max_level"], search["min_level"], filter_value("quality"),
        filter_value("item_subclass"), 0,
    )
    parts = auctioneer.to_bytes(8, "little")
    bits = writer()
    for index in (3, 4, 5, 2):
        bits.bit(bool(parts[index]))
    bits.bit(0)  # request one page
    bits.bit(search["usable"])
    for index in (7, 0):
        bits.bit(bool(parts[index]))
    bits.bits(len(query), 8)
    for index in (1, 6):
        bits.bit(bool(parts[index]))
    before = bytes(parts[index] ^ 1 for index in (6, 3, 4, 0, 7, 2) if parts[index])
    after = bytes(parts[index] ^ 1 for index in (1, 5) if parts[index])
    return header + bits.flush() + before + query + after


def discard_listing(services, auction_id, house_id=None):
    search = services.latest_auction_search
    if search and (house_id is None or search[0] == house_id):
        services.latest_auction_search = (search[0], [row for row in search[1] if row["auction_id"] != auction_id])


def open_house(world, encode_guid, npc_flags, command, entry, args):
    if world.play.is_dead():
        raise ValueError("the player must be alive")

    npc = world.play.goto_object(command, args, entry, ("unit",), 3.5, 90.0, 15.0,
                                 pred=lambda obj: obj.alive() and bool(obj.u32(npc_flags) & AUCTIONEER_FLAG))
    if npc is None:
        raise ValueError("auctioneer is no longer visible")

    services = world.npc_services
    replies = services.replies
    replies.pop(HELLO, None)
    request = encode_guid(npc.guid, (1, 5, 2, 0, 3, 6, 4, 7), (2, 7, 1, 3, 5, 0, 4, 6))
    world.send_packet(HELLO_REQUEST, request)
    if not world.play._wait(lambda: replies.get(HELLO, {}).get("guid") == npc.guid, 5.0):
        raise ValueError("the realm did not open the auction house")
    hello = replies[HELLO]
    if not hello["enabled"]:
        raise ValueError("the realm reports the auction house is closed")
    return npc, hello


def execute(world, encode_guid, writer, npc_flags, pos, options):
    if not pos:
        raise ValueError("usage: auction-search AUCTIONEER_ENTRY [NAME] [offset=N] [filters]")
    entry = int(pos[0])
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("auctioneer entry must be a positive template ID")
    search = search_parameters(" ".join(pos[1:]), options)
    args = pos + [f"{key}={value}" for key, value in options.items()]
    npc, hello = open_house(world, encode_guid, npc_flags, COMMAND, entry, args)
    services = world.npc_services
    replies = services.replies
    delay = services.auction_search_ready_at - time.monotonic()
    if delay > 0:
        world.pump(delay)
    replies.pop(SEARCH_RESULT, None)
    services.latest_auction_search = None
    world.send_packet(SEARCH_REQUEST, search_packet(writer, npc.guid, search))
    if not world.play._wait(lambda: SEARCH_RESULT in replies, 5.0):
        raise ValueError("the realm did not return an auction page")

    page = replies[SEARCH_RESULT]
    services.latest_auction_search = hello["house_id"], page["listings"]
    listings = [
        dict(row, name=services.client_record(world, "item", row["entry"]).get("name"))
        for row in page["listings"]
    ]
    after_page = search["offset"] + page["returned"]
    next_offset = after_page if page["returned"] and after_page < page["total"] else None
    emit_data(world, "auction_search", dict(page, listings=listings, filters=search,
                                            house_id=hello["house_id"], auctioneer_entry=entry,
                                            auctioneer_guid=str(npc.guid), next_offset=next_offset))
