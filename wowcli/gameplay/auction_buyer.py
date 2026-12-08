"""Bid on listings, buy them out, and inspect the player's active bids."""

import struct

from wowcli.gameplay import auction, auction_sales
from wowcli.session import emit_data


BIDS_REQUEST, BIDS_RESULT = 0x12D0, 0x0B24
PLACE_BID_REQUEST, PLACE_BID_ACTION = 0x03C8, 2
COMMANDS = {"auction-bids", "auction-bid", "auction-buyout"}


def bids_packet(writer, auctioneer):
    parts = auctioneer.to_bytes(8, "little")
    bits = writer()
    for index in (3, 4, 1, 5, 6, 2):
        bits.bit(bool(parts[index]))
    bits.bits(0, 7)  # no outbid auctions supplied by the client
    for index in (7, 0):
        bits.bit(bool(parts[index]))
    values = bytes(parts[index] ^ 1 for index in (3, 4, 1, 0, 2, 5, 7, 6) if parts[index])
    return struct.pack("<I", 0) + bits.flush() + values


def bid_packet(encode_guid, auctioneer, auction_id, amount):
    guid = encode_guid(auctioneer, (1, 6, 3, 7, 2, 4, 0, 5), (3, 2, 1, 4, 6, 5, 7, 0))
    return struct.pack("<IQ", auction_id, amount) + guid


def _read_bids(world, writer, npc):
    replies = world.npc_services.replies
    replies.pop(BIDS_RESULT, None)
    world.send_packet(BIDS_REQUEST, bids_packet(writer, npc.guid))
    if not world.play._wait(lambda: BIDS_RESULT in replies, 5.0):
        raise ValueError("the realm did not return your bid list")
    page = replies[BIDS_RESULT]
    items = [dict(row, name=world.npc_services.client_record(world, "item", row["entry"]).get("name"))
             for row in page["listings"]]
    return dict(page, listings=items)


def _validate_amount(command, listing, amount):
    buyout = listing["buyout_copper"]
    if command == "auction-buyout":
        if not buyout or amount != buyout:
            raise ValueError("enter the exact buyout price from the auction search")
    elif buyout is not None and amount >= buyout:
        raise ValueError("use auction-buyout to pay the buyout price")
    else:
        minimum = max(listing["start_bid_copper"],
                      listing["current_bid_copper"] + max(1, listing["outbid_increment_copper"]))
        if amount < minimum:
            raise ValueError(f"the listing shows a minimum bid of {minimum} copper")


def execute(world, encode_guid, writer, npc_flags, command, pos, options):
    listing = command == "auction-bids"
    if len(pos) != (1 if listing else 3) or options:
        raise ValueError(f"usage: {command} AUCTIONEER_ENTRY" + ("" if listing else " AUCTION_ID AMOUNT"))
    entry = int(pos[0])
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("auctioneer entry must be a positive template ID")
    if not listing:
        auction_id, amount = map(int, pos[1:])
        if not (0 < auction_id <= 0xFFFFFFFF and 0 < amount <= 0xFFFFFFFFFFFFFFFF):
            raise ValueError("auction ID and price must be positive integers")
    npc, hello = auction.open_house(world, encode_guid, npc_flags, command, entry, pos)
    house_id = hello["house_id"]
    if listing:
        outcome = _read_bids(world, writer, npc)
    else:
        search = world.npc_services.latest_auction_search
        rows = search[1] if search and search[0] == house_id else ()
        lot = next((row for row in rows if row["auction_id"] == auction_id), None)
        if lot is None:
            raise ValueError("run auction-search to locate this auction in the current house")
        if lot["seller_guid"] == str(world.char_guid):
            raise ValueError("the listing belongs to this character")
        _validate_amount(command, lot, amount)
        body = bid_packet(encode_guid, npc.guid, auction_id, amount)
        purchased = command == "auction-buyout"
        receipt = auction_sales.send_action(world, PLACE_BID_REQUEST, body, PLACE_BID_ACTION,
                                            "bought" if purchased else "bid", auction_id)
        outcome = dict(receipt, amount_copper=amount, entry=lot["entry"], count=lot["count"])
        if purchased and receipt["status"] == "bought":
            world.npc_services.latest_auction_search = (
                house_id, [row for row in rows if row["auction_id"] != auction_id],
            )

    emit_data(world, command.replace("-", "_"), dict(outcome, house_id=house_id, auctioneer_entry=entry))
