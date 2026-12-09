"""Browse and bid on the native Mists of Pandaria black market."""

import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


OPEN, REQUEST_ITEMS, BID = 0x075A, 0x127A, 0x12C8
OPEN_RESULT, ITEMS_RESULT, BID_RESULT = 0x00AE, 0x128B, 0x148A
OUTBID, WON = 0x1040, 0x1060
REPLIES = {OPEN_RESULT, ITEMS_RESULT, BID_RESULT, OUTBID, WON}
NPC_FLAG = 0x80000000
COMMANDS = {"black-market-list", "black-market-bid"}
_ERRORS = {1: "auction_not_found", 2: "already_high_bidder", 4: "higher_bid_exists",
           6: "bid_rejected_by_realm", 7: "insufficient_money", 9: "restricted_account"}


def open_packet(encode_guid, guid):
    return encode_guid(guid, (4, 5, 2, 7, 0, 1, 3, 6), (3, 5, 0, 6, 4, 1, 7, 2))


def list_packet(encode_guid, guid):
    packed = encode_guid(guid, (2, 6, 0, 3, 4, 5, 1, 7), (6, 2, 3, 5, 7, 4, 1, 0))
    return struct.pack("<I", 0) + packed


def bid_packet(encode_guid, guid, auction_id, entry, amount):
    packed = encode_guid(guid, (0, 5, 4, 3, 7, 6, 1, 2), (4, 3, 6, 5, 7, 1, 0, 2))
    return struct.pack("<IIQ", entry, auction_id, amount) + packed


def decode_hello(reader):
    guid = PacketGuid()
    guid.masks(reader, (2, 0, 4, 1, 3, 6, 5, 7))
    opened = bool(reader.read_bit())
    guid.seqs(reader, (6, 1, 2, 5, 0, 7, 4, 3))
    if reader.remaining():
        raise ValueError("unexpected black market open result data")
    return guid.value(), opened


def decode_list(reader):
    updated = reader.read_u32()
    count = reader.read_bits(18)
    if count * 52 > reader.remaining():
        raise ValueError("invalid black market listing count")
    high = [bool(reader.read_bit()) for _ in range(count)]
    listings = []
    for high_bidder in high:
        random_property = reader.read_i32()
        quantity, auction_id, market_id, entry = (reader.read_u32() for _ in range(4))
        minimum, current, increment = (reader.read_u64() for _ in range(3))
        seller, remaining = reader.read_u32(), reader.read_u32()
        listings.append({"auction_id": auction_id, "market_id": market_id, "entry": entry, "count": quantity,
                         "seller_entry": seller, "seconds_remaining": remaining, "random_property_id": random_property,
                         "minimum_bid_copper": minimum, "current_bid_copper": current,
                         "increment_copper": increment, "high_bidder": high_bidder})
    if reader.remaining():
        raise ValueError("unexpected black market list data")
    return {"last_update": updated, "listings": listings}


def decode_bid(reader):
    if reader.remaining() != 12:
        raise ValueError("invalid black market bid result size")
    entry, result, auction_id = (reader.read_u32() for _ in range(3))
    return auction_id, entry, result


def decode_notice(opcode, reader):
    if reader.remaining() != 12:
        raise ValueError("invalid black market notification size")
    first, second, _ = reader.read_u32(), reader.read_u32(), reader.read_u32()
    return ("black_market_outbid", first) if opcode == OUTBID else ("black_market_won", second)


class BlackMarket:
    def __init__(self):
        self.hello = None
        self.listing_page = None
        self.bid_result = None

    def receive(self, world, opcode, reader):
        if opcode == OPEN_RESULT:
            self.hello = decode_hello(reader)
        elif opcode == ITEMS_RESULT:
            self.listing_page = decode_list(reader)
        elif opcode == BID_RESULT:
            self.bid_result = decode_bid(reader)
        else:
            event, entry = decode_notice(opcode, reader)
            name = world.npc_services.client_record(world, "item", entry).get("name")
            emit_data(world, event, {"entry": entry, "name": name})

    def read_market(self, world, encode_guid, npc):
        self.hello = None
        world.send_packet(OPEN, open_packet(encode_guid, npc.guid))
        if not world.play._wait(lambda: self.hello is not None and self.hello[0] == npc.guid, 5):
            raise ValueError("the black market NPC did not return an open result")
        if not self.hello[1]:
            return {"status": "closed", "last_update": None, "listings": []}
        self.listing_page = None
        world.send_packet(REQUEST_ITEMS, list_packet(encode_guid, npc.guid))
        if not world.play._wait(lambda: self.listing_page is not None, 5):
            raise ValueError("the realm did not return black market listings")
        return dict(self.listing_page, status="open")

    def bid(self, world, encode_guid, npc, page, auction_id, entry, amount):
        details = {"auction_id": auction_id, "entry": entry, "amount_copper": amount}
        if page["status"] == "closed":
            return dict(details, status="closed")
        lot = next((row for row in page["listings"] if row["auction_id"] == auction_id), None)
        if lot is None or not lot["seconds_remaining"]:
            return dict(details, status="not_listed")
        if lot["entry"] != entry:
            return dict(details, status="listing_changed", listed_entry=lot["entry"])
        if lot["high_bidder"]:
            return dict(details, status="already_high_bidder")
        if amount < lot["minimum_bid_copper"]:
            return dict(details, status="bid_too_low", minimum_bid_copper=lot["minimum_bid_copper"])
        wallet = world.play.money_copper()
        if wallet is None or wallet < amount:
            return dict(details, status="balance_unavailable" if wallet is None else "insufficient_money",
                        balance_copper=wallet)

        self.bid_result = None
        world.send_packet(BID, bid_packet(encode_guid, npc.guid, auction_id, entry, amount))

        def matching():
            return self.bid_result is not None and self.bid_result[:2] == (auction_id, entry)

        if not world.play._wait(matching, 5):
            return dict(details, status="unconfirmed")
        result = self.bid_result[2]
        if result:
            return dict(details, status="rejected", result_code=result, reason=_ERRORS.get(result, "unknown"))

        def debited():
            balance = world.play.money_copper()
            return balance is not None and wallet - balance == amount

        if not world.play._wait(debited, 5):
            return dict(details, status="unconfirmed", result_code=result)
        return dict(details, status="bid_accepted", result_code=result, spent_copper=amount,
                    balance_copper=world.play.money_copper())

    def execute(self, world, encode_guid, npc_flags, command, args):
        pos = [arg for arg in args if "=" not in arg]
        options = [arg for arg in args if "=" in arg]
        listing = command == "black-market-list"
        if listing:
            if len(pos) not in (1, 2) or options not in ([], ["mine=1"]):
                raise ValueError("usage: black-market-list NPC_ENTRY [ITEM_ENTRY] [mine=1]")
        elif len(pos) != 4 or options:
            raise ValueError("usage: black-market-bid NPC_ENTRY AUCTION_ID ITEM_ENTRY AMOUNT_COPPER")
        numbers = [int(value) for value in pos]
        ids = numbers if listing else numbers[:3]
        if not all(0 < id_ <= 0xFFFFFFFF for id_ in ids):
            raise ValueError("NPC, auction, and item IDs must be positive 32-bit integers")
        if not listing and not 0 < numbers[3] <= 0x7FFFFFFFFFFFFFFF:
            raise ValueError("the bid must be a positive copper amount")
        if world.play.me() is None or world.play.is_dead():
            raise ValueError("the player must be alive and in the world")
        npc_entry = numbers[0]
        npc = world.play.goto_object(command, args, npc_entry, ("unit",), 3.5, 90.0, 15.0,
                                     pred=lambda obj: bool(obj.u32(npc_flags) & NPC_FLAG))
        page = self.read_market(world, encode_guid, npc)
        if listing:
            entry = numbers[1] if len(numbers) == 2 else None
            rows = [row for row in page["listings"] if (entry is None or row["entry"] == entry)
                    and (not options or row["high_bidder"])]
            result = dict(page, listings=[dict(row, name=world.npc_services.client_record(
                world, "item", row["entry"]).get("name")) for row in rows])
        else:
            result = self.bid(world, encode_guid, npc, page, *numbers[1:])
        emit_data(world, command.replace("-", "_"), dict(result, npc_entry=npc.entry))
