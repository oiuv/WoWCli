"""Personal auction events from WorldSession's bidder and seller notifications."""

from collections import deque
import math

from wowcli.gameplay.auction import discard_listing
from wowcli.packet import PacketGuid
from wowcli.session import emit_data, recent_events


BIDDER = 0x11C1
OWNER = 0x1A8E
REPLIES = {BIDDER, OWNER}


def decode_bidder(reader, player):
    bidder = PacketGuid()
    bidder.masks(reader, (5, 4, 7, 6, 0, 1, 2, 3))
    bidder.seqs(reader, (7, 3))
    entry = reader.read_u32()
    bidder.seqs(reader, (1, 2))
    house = reader.read_u32()
    bidder.seqs(reader, (0,))
    reader.skip(4)  # SendAuctionBidderNotification leaves both price fields at zero.
    bidder.seqs(reader, (5, 4, 6))
    reader.skip(4)
    auction = reader.read_u32()
    guid = bidder.value()
    if reader.remaining() or not guid or not auction or not entry:
        raise ValueError("invalid auction bidder notification")
    return {"auction_id": auction, "entry": entry, "house_id": house, "bidder_guid": str(guid),
            "status": "won" if guid == player else "outbid", "bid_copper": None}


def decode_owner(reader):
    reader.skip(4)
    auction, entry = reader.read_u32(), reader.read_u32()
    reader.skip(4)
    delay, bid = reader.read_f32(), reader.read_u64()
    flag = bool(reader.read_bit())
    if reader.remaining() or not auction or not entry or not math.isfinite(delay) or delay < 0:
        raise ValueError("invalid auction owner notification")
    # Successful and expired mail both set the same flag. A winning bid is positive.
    return {"auction_id": auction, "entry": entry, "status": "sold" if bid else "expired",
            "bid_copper": bid, "reported_sold": flag, "reported_delay_seconds": delay}


class Notices:
    def __init__(self):
        self.history = deque(maxlen=50)

    def receive(self, world, opcode, reader):
        row = decode_bidder(reader, world.char_guid) if opcode == BIDDER else decode_owner(reader)
        self.history.append(row)
        discard_listing(world.npc_services, row["auction_id"], row.get("house_id"))
        emit_data(world, "auction_notice", row)

    def execute(self, world, args):
        rows = self.history
        if args and not args[0].startswith("limit="):
            if not args[0].isdecimal() or not 0 < int(args[0]) <= 0xFFFFFFFF:
                raise ValueError("auction-notices requires a positive auction ID")
            auction = int(args[0])
            rows = deque((row for row in rows if row["auction_id"] == auction), maxlen=rows.maxlen)
            args = args[1:]
        emit_data(world, "auction_notices", {"notices": recent_events(rows, "auction-notices", args)})
