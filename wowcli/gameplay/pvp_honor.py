"""Honor awards and the character's independent kill and currency counters."""

from collections import deque

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


CREDIT = 0x100A
HONOR_POINTS = 392
PRECISION = 100  # CurrencyTypes.dbc 18414, row 392 has CURRENCY_FLAG_HIGH_PRECISION.
HISTORY_LIMIT = 50


def decode_credit(reader):
    rank, honor = reader.read_u32(), reader.read_u32()
    victim = PacketGuid()
    victim.masks(reader, (4, 2, 5, 3, 0, 6, 1, 7))
    victim.seqs(reader, (6, 7, 5, 0, 1, 3, 4, 2))
    if reader.remaining():
        raise ValueError("unexpected PvP credit length")
    guid = victim.value()
    return {"honor_raw": honor, "honor": honor / PRECISION,
            "victim_guid": str(guid) if guid else None, "victim_rank": rank}


class HonorLog:
    def __init__(self):
        self.count = 0
        self.awarded_raw = 0
        self.history = deque(maxlen=HISTORY_LIMIT)

    def receive(self, world, reader):
        row = decode_credit(reader)
        self.count += 1
        self.awarded_raw += row["honor_raw"]
        row["sequence"] = self.count
        self.history.append(row)
        emit_data(world, "pvp_credit", row)

    def query(self, world, fields, args):
        limit = 10
        if args:
            size = args[0].removeprefix("limit=")
            if len(args) != 1 or size == args[0] or not size.isdecimal() or int(size) > HISTORY_LIMIT:
                raise ValueError(f"usage: pvp-honor [limit=0..{HISTORY_LIMIT}]")
            limit = int(size)
        me = world.play.me()
        if me is None:
            raise ValueError("wait for the character")
        daily, lifetime = (me.u32(field) for field in fields)
        balance, _ = world.currency_wallet.observation(HONOR_POINTS)
        return {"currency_id": HONOR_POINTS, "balance": balance,
                "honorable_kills": {"today": daily & 0xffff, "yesterday": daily >> 16,
                                    "lifetime": lifetime},
                "session_awarded_raw": self.awarded_raw, "session_awarded": self.awarded_raw / PRECISION,
                "session_credits": self.count,
                "recent": list(self.history)[-limit:] if limit else []}
