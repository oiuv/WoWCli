"""Native character currency balances and caps from the 18414 realm."""

import struct
from typing import NamedTuple

from wowcli.session import emit_data


INITIAL, UPDATE, WEEK_LIMIT = 0x1A8B, 0x129E, 0x0E2A
REPLIES = {INITIAL, UPDATE, WEEK_LIMIT}


class Currency(NamedTuple):
    balance: int | None = None
    week_earned: int | None = None
    week_limit: int | None = None
    season_earned: int | None = None
    flags: int | None = None


def decode_initial(reader):
    count = reader.read_bits(21)
    if count * 9 > reader.remaining():
        raise ValueError("invalid initial currency count")
    headers = [(bool(reader.read_bit()), reader.read_bits(5), bool(reader.read_bit()),
                bool(reader.read_bit())) for _ in range(count)]
    rows = {}
    for has_season, flags, has_limit, has_week in headers:
        week_earned = reader.read_u32() if has_week else 0
        currency_id = reader.read_u32()
        season_earned = reader.read_u32() if has_season else None
        balance = reader.read_u32()
        week_limit = reader.read_u32() if has_limit else 0
        rows[currency_id] = Currency(balance, week_earned, week_limit, season_earned, flags)
    if reader.remaining():
        raise ValueError("unexpected initial currency trailer")
    return rows


def decode_update(reader):
    currency_id = reader.read_u32()
    reader.read_u32()  # Reserved.
    balance = reader.read_u32()
    has_week_limit = bool(reader.read_bit())
    show_gain = not reader.read_bit()
    has_season = bool(reader.read_bit())
    week_earned = reader.read_u32() if has_week_limit else None
    season_earned = reader.read_u32() if has_season else None
    if reader.remaining():
        raise ValueError("unexpected currency update trailer")
    return currency_id, balance, has_week_limit, week_earned, season_earned, show_gain


class CurrencyWallet:
    def __init__(self):
        self.received = False
        self.currencies = {}
        self.names = {}
        self._updates = {}

    def observation(self, currency_id):
        currency = self.currencies.get(currency_id, Currency())
        return currency.balance, self._updates.get(currency_id, 0)

    def describe(self, world, currency_id):
        if currency_id not in self.names:
            try:
                item = world.client_catalog.lookup("currency", currency_id)
            except (OSError, ValueError, struct.error):
                item = None
            self.names[currency_id] = item["name"] if item else None
        return dict(self.currencies[currency_id]._asdict(), id=currency_id, name=self.names[currency_id])

    def receive(self, world, opcode, reader):
        if opcode == INITIAL:
            # The same packet can also introduce a single new currency.
            self.currencies.update(decode_initial(reader))
            self.received = True
        elif opcode == WEEK_LIMIT:
            if reader.remaining() != 8:
                raise ValueError("unexpected currency limit packet length")
            limit, currency_id = reader.read_u32(), reader.read_u32()
            old = self.currencies.get(currency_id, Currency())
            self.currencies[currency_id] = old._replace(week_limit=limit)
            emit_data(world, "currency_week_limit", self.describe(world, currency_id))
        else:
            currency_id, balance, has_week_limit, week_earned, season_earned, show_gain = decode_update(reader)
            old = self.currencies.get(currency_id, Currency())
            if has_week_limit:
                week_limit = old.week_limit or None
            else:
                week_limit = 0
            self.currencies[currency_id] = Currency(balance, week_earned, week_limit, season_earned, old.flags)
            self._updates[currency_id] = self._updates.get(currency_id, 0) + 1
            change = balance - old.balance if old.balance is not None else None
            emit_data(world, "currency_changed",
                      dict(self.describe(world, currency_id), change=change, show_gain=show_gain))

    def query(self, world, args):
        query = " ".join(args).strip().casefold()
        ids = sorted(self.currencies)
        if query.isdecimal():
            currency_id = int(query)
            ids = [currency_id] if currency_id in self.currencies else []
        rows = [self.describe(world, currency_id) for currency_id in ids]
        if query and not query.isdecimal():
            rows = [row for row in rows if query in (row["name"] or "").casefold()]
        return {"received": self.received, "currencies": rows}
