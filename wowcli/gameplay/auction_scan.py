"""Read one server-cursor page of public auctions on build 18414."""

import struct
import time

from wowcli.gameplay import auction
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


COMMAND = "auction-scan"
REQUEST, RESULT = 0x0743, 0x1AAB
MAX_PAGE = 100


def _header(reader):
    item, owner, bidder = PacketGuid(), PacketGuid(), PacketGuid()
    bidder.masks(reader, (3, 1))
    item.masks(reader, (0,))
    owner.masks(reader, (1, 6))
    bidder.masks(reader, (5,))
    owner.masks(reader, (4,))
    bidder.masks(reader, (7,))
    owner.masks(reader, (7,))
    item.masks(reader, (2, 1))
    owner.masks(reader, (5, 2, 3))
    bidder.masks(reader, (4,))
    item.masks(reader, (7, 5))
    bidder.masks(reader, (0,))
    owner.masks(reader, (0,))
    item.masks(reader, (3,))
    enchants = reader.read_bits(20)
    bidder.masks(reader, (2, 6))
    item.masks(reader, (6, 4))
    return item, owner, bidder, enchants


def _listing(reader, item, owner, bidder, enchants):
    reader.skip(4)
    bidder.seqs(reader, (5, 1))
    item.seqs(reader, (1,))
    owner.seqs(reader, (4, 0))
    item.seqs(reader, (5,))
    seed, duration = reader.read_u32(), reader.read_u32()
    if enchants > reader.remaining() // 13:
        raise ValueError("invalid auction enchantment count")
    effects = [{"duration": reader.read_u32(), "charges": reader.read_i32(),
                "slot": reader.read_u8(), "id": reader.read_i32()} for _ in range(enchants)]
    owner.seqs(reader, (5,))
    bidder.seqs(reader, (4,))
    owner.seqs(reader, (6,))
    prop, buyout, identifier = reader.read_i32(), reader.read_u64(), reader.read_u32()
    owner.seqs(reader, (2,))
    item.seqs(reader, (2, 0))
    bidder.seqs(reader, (7, 2))
    reader.skip(4)
    owner.seqs(reader, (7,))
    bidder.seqs(reader, (0,))
    count, bid = reader.read_u32(), reader.read_u64()
    bidder.seqs(reader, (3,))
    item.seqs(reader, (4,))
    bidder.seqs(reader, (6,))
    expires = reader.read_u32()
    item.seqs(reader, (7, 6))
    increment = reader.read_u64()
    owner.seqs(reader, (1,))
    minimum = reader.read_u64()
    item.seqs(reader, (3,))
    owner.seqs(reader, (3,))
    charges, entry, flags = reader.read_i32(), reader.read_u32(), reader.read_u32()
    return {"auction_id": identifier, "entry": entry, "count": count, "item_guid": str(item.value()),
            "start_bid_copper": minimum, "outbid_increment_copper": increment,
            "buyout_copper": buyout or None, "current_bid_copper": bid, "time_left_ms": duration,
            "expires_at": expires, "seller_guid": str(owner.value()),
            "bidder_guid": str(bidder.value()) if bidder.value() else None, "flags": flags,
            "random_property_id": prop, "suffix_factor": seed, "spell_charges": charges, "enchantments": effects}


def decode_page(reader):
    code, scan_id, delay = reader.read_u32(), reader.read_u32(), reader.read_u32()
    end, last = reader.read_u32(), reader.read_u32()
    # With no items the realm appends no byte block, leaving the final zero
    # bit of the 17-bit count unflushed. Accept the observed 22-byte reply.
    if reader.remaining() == 2:
        if reader.read_bits(16):
            raise ValueError("truncated auction scan page")
        count = 0
    else:
        count = reader.read_bits(17)
    if count > MAX_PAGE or count * 76 > reader.remaining() or delay > 50000:
        raise ValueError("invalid auction scan header")
    headers = [_header(reader) for _ in range(count)]
    rows = [_listing(reader, *header) for header in headers]
    if reader.remaining() or (rows[-1]["auction_id"] if rows else 0) != last:
        raise ValueError("invalid auction scan cursor or page length")
    return {"result_code": code, "scan_id": scan_id, "delay_ms": delay, "end_id": end, "last_id": last,
            "returned": count, "listings": rows}


def _parameters(pos, options):
    usage = "usage: auction-scan AUCTIONEER_ENTRY [limit=1..100] [cursor=SCAN:LAST:END]"
    if len(pos) != 1 or set(options) - {"limit", "cursor"}:
        raise ValueError(usage)
    entry, limit = int(pos[0]), int(options.get("limit", 50))
    if not 0 < entry <= 0xFFFFFFFF or not 1 <= limit <= MAX_PAGE:
        raise ValueError(usage)
    if "cursor" not in options:
        return entry, limit, (0, 0, 0)
    try:
        scan, last, end = map(int, options["cursor"].split(":"))
    except ValueError:
        raise ValueError(usage) from None
    if not (0 < scan <= 0xFFFFFFFF and 0 < last < end <= 0xFFFFFFFF):
        raise ValueError(usage)
    return entry, limit, (scan, last, end)


def execute(world, encode_guid, npc_flags, pos, options):
    entry, limit, (scan, last, end) = _parameters(pos, options)
    args = pos + [f"{key}={value}" for key, value in options.items()]
    npc, hello = auction.open_house(world, encode_guid, npc_flags, COMMAND, entry, args)
    services = world.npc_services
    delay = services.auction_search_ready_at - time.monotonic()
    if delay > 0:
        world.pump(delay)
    services.replies.pop(RESULT, None)
    services.latest_auction_search = None
    guid = encode_guid(npc.guid, (6, 0, 1, 5, 3, 2, 4, 7), (7, 0, 6, 4, 1, 5, 3, 2))
    world.send_packet(REQUEST, struct.pack("<4I", limit, last, scan, end) + guid)
    if not world.play._wait(lambda: RESULT in services.replies, 5.0):
        raise ValueError("the realm did not return an auction scan page")

    page = services.replies[RESULT]
    ids = [row["auction_id"] for row in page["listings"]]
    result = dict(page, auctioneer_entry=entry, house_id=hello["house_id"], next_cursor=None, next_command=None)
    if page["result_code"]:
        result.update(status="rejected")
    elif not page["scan_id"]:
        # An empty house and a rejected or throttled cursor give the same response.
        result.update(status="unavailable", search_command=f"auction-search {entry}")
    elif (scan and page["scan_id"] != scan) or len(ids) > limit or any(
            new <= old for old, new in zip([last] + ids, ids)):
        result.update(status="unconfirmed")
    elif ids and page["last_id"] < page["end_id"]:
        cursor = f'{page["scan_id"]}:{page["last_id"]}:{page["end_id"]}'
        result.update(status="more", next_cursor=cursor,
                      next_command=f"auction-scan {entry} limit={limit} cursor={cursor}")
    else:
        result.update(status="complete")
    result["listings"] = [dict(row, name=services.client_record(world, "item", row["entry"]).get("name"))
                          for row in page["listings"]]
    emit_data(world, "auction_scan", result)
