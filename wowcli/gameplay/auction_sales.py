"""Manage the current player's auctions on build 18414."""

import struct

from wowcli.gameplay import auction, inventory
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


OWN_REQUEST = 0x0361
OWN_LIST = 0x1785
SELL_REQUEST = 0x02EB
CANCEL_REQUEST = 0x0259
COMMAND_RESULT = 0x1002
SELL_ACTION, CANCEL_ACTION = 0, 1
COMMANDS = {"auction-own", "auction-post", "auction-cancel"}


def decode_result(reader):
    reader.read_bits(3)
    player = PacketGuid()
    player.masks(reader, (1, 4, 0, 6, 3, 5, 2, 7))
    player.seqs(reader, (3, 0, 7, 1, 4, 6, 5, 2))
    error, action, auction_id = reader.read_u32(), reader.read_u32(), reader.read_u32()
    reader.read_u32()  # bag result
    if reader.remaining():
        raise ValueError("invalid auction command result")
    return {"player_guid": player.value(), "error_code": error, "action": action, "auction_id": auction_id}


def post_packet(writer, auctioneer, item_guid, count, bid, buyout, hours):
    npc = auctioneer.to_bytes(8, "little")
    item = item_guid.to_bytes(8, "little")
    bits = writer()
    bits.bit(bool(npc[3]))
    bits.bits(1, 5)  # one source stack
    bits.bit(bool(npc[0]))
    for index in (4, 6, 2, 3, 5, 7, 1, 0):
        bits.bit(bool(item[index]))
    for index in (6, 2, 1, 4, 5, 7):
        bits.bit(bool(npc[index]))

    return (struct.pack("<QQI", buyout, bid, hours * 60) + bits.flush()
            + bytes(item[i] ^ 1 for i in (3, 1) if item[i])
            + struct.pack("<I", count)
            + bytes(item[i] ^ 1 for i in (6, 4, 5, 0, 2, 7) if item[i])
            + bytes(npc[i] ^ 1 for i in (3, 7, 2, 5, 6, 1, 0, 4) if npc[i]))


def _read_own(world, encode_guid, npc):
    replies = world.npc_services.replies
    replies.pop(OWN_LIST, None)
    guid = encode_guid(npc.guid, (4, 5, 2, 1, 7, 0, 3, 6), (5, 7, 3, 6, 4, 2, 0, 1))
    world.send_packet(OWN_REQUEST, struct.pack("<I", 0) + guid)
    if not world.play._wait(lambda: OWN_LIST in replies, 5.0):
        raise ValueError("the realm did not return your auction list")
    return replies[OWN_LIST]


def send_action(world, opcode, body, action, completed_status, auction_id=None):
    replies = world.npc_services.replies
    replies.pop(COMMAND_RESULT, None)
    world.send_packet(opcode, body)

    def matching():
        result = replies.get(COMMAND_RESULT)
        return (result and result["player_guid"] == world.char_guid and result["action"] == action
                and (auction_id is None or result["auction_id"] == auction_id
                     or (result["error_code"] and result["auction_id"] == 0)))

    if not world.play._wait(matching, 5.0):
        return {"status": "unconfirmed", "auction_id": auction_id}
    receipt = replies[COMMAND_RESULT]
    identifier = receipt["auction_id"] or auction_id
    if receipt["error_code"]:
        return {"status": "rejected", "auction_id": identifier, "error_code": receipt["error_code"]}
    if not identifier:
        return {"status": "unconfirmed", "auction_id": None}
    return {"status": completed_status, "auction_id": identifier}


def execute(world, encode_guid, writer, npc_flags, command, pos, options):
    count_expected = {"auction-own": 1, "auction-post": 5, "auction-cancel": 2}[command]
    allowed = {"buyout", "hours"} if command == "auction-post" else set()
    if len(pos) != count_expected or set(options) - allowed:
        suffix = {"auction-own": "", "auction-post": " BAG SLOT COUNT START_BID [buyout=N] [hours=N]",
                  "auction-cancel": " AUCTION_ID"}[command]
        raise ValueError(f"usage: {command} AUCTIONEER_ENTRY{suffix}")

    entry = int(pos[0])
    if not 0 < entry <= 0xFFFFFFFF:
        raise ValueError("auctioneer entry must be a positive template ID")
    if command == "auction-post":
        bag, slot, count, bid = map(int, pos[1:])
        buyout, hours = int(options.get("buyout", 0)), int(options.get("hours", 12))
        if not (0 < count <= 1000 and 0 < bid <= 0xFFFFFFFFFFFFFFFF
                and (buyout == 0 or bid <= buyout <= 0xFFFFFFFFFFFFFFFF) and hours in (12, 24, 48)):
            raise ValueError("choose a positive bid and count, a buyout at least as large as the bid, and 12, 24 or 48 hours")
    elif command == "auction-cancel":
        auction_id = int(pos[1])
        if not 0 < auction_id <= 0xFFFFFFFF:
            raise ValueError("auction ID must be positive")

    args = pos + [f"{key}={value}" for key, value in options.items()]
    npc, hello = auction.open_house(world, encode_guid, npc_flags, command, entry, args)
    if command == "auction-own":
        result = _read_own(world, encode_guid, npc)
        items = [dict(row, name=world.npc_services.client_record(world, "item", row["entry"]).get("name"))
                 for row in result["listings"]]
        outcome = dict(result, listings=items)
    elif command == "auction-post":
        item = next((row for row in world.play.inventory() if row[:2] == (bag, slot)), None)
        if item is None or not item[3] or count > item[4]:
            raise ValueError("that carried slot must hold at least the requested number of items")
        _, _, guid, item_entry, _ = item
        body = post_packet(writer, npc.guid, guid, count, bid, buyout, hours)
        outcome = dict(send_action(world, SELL_REQUEST, body, SELL_ACTION, "posted"),
                       item=inventory.describe_item(world, guid, item_entry, count), start_bid_copper=bid,
                       buyout_copper=buyout or None, duration_hours=hours)
    else:
        own = _read_own(world, encode_guid, npc)
        if not any(row["auction_id"] == auction_id for row in own["listings"]):
            raise ValueError("auction ID is absent from your current listings")
        guid = encode_guid(npc.guid, (6, 4, 2, 3, 7, 5, 1, 0), (3, 2, 6, 5, 4, 7, 0, 1))
        body = struct.pack("<I", auction_id) + guid
        outcome = send_action(world, CANCEL_REQUEST, body, CANCEL_ACTION, "cancelled", auction_id)

    emit_data(world, command.replace("-", "_"), dict(outcome, house_id=hello["house_id"], auctioneer_entry=entry))
