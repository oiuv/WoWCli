"""Native character currency balances and caps from the 18414 realm."""

import struct
from typing import NamedTuple

from wowcli.session import emit_data


INITIAL, UPDATE, WEEK_LIMIT = 0x1A8B, 0x129E, 0x0E2A
WEEKLY_RESET = 0x023E
REPLIES = {INITIAL, UPDATE, WEEK_LIMIT, WEEKLY_RESET}
SET_FLAGS = 0x03E4
FLAGS = {"backpack": 0x04, "inactive": 0x08}
BACKPACK_LIMIT = 3


def flag_values(flags):
    return {key: bool(flags & bit) if flags is not None else None for key, bit in FLAGS.items()}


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


def observed_balance(wallet, currency_id):
    # An absent currency is zero after the login snapshot. A cap-only entry
    # still leaves the starting balance unknown.
    if currency_id not in wallet.currencies and wallet.received:
        return 0
    return wallet.observation(currency_id)[0]


class CurrencyWallet:
    def __init__(self):
        self.received = False
        self.currencies = {}
        self.names = {}
        self._updates = {}
        self.pending_flags = {}

    def observation(self, currency_id):
        currency = self.currencies.get(currency_id, Currency())
        return currency.balance, self._updates.get(currency_id, 0)

    def name(self, world, currency_id):
        if currency_id not in self.names:
            try:
                item = world.client_catalog.lookup("currency", currency_id)
            except (OSError, ValueError, struct.error):
                item = None
            self.names[currency_id] = item["name"] if item else None
        return self.names[currency_id]

    def describe(self, world, currency_id):
        name = self.name(world, currency_id)
        currency = self.currencies[currency_id]
        row = dict(currency._asdict(), id=currency_id, name=name, **flag_values(currency.flags))
        if currency_id in self.pending_flags:
            pending = self.pending_flags[currency_id]
            row["pending_flags"] = dict(flags=pending, **flag_values(pending))
        return row

    def receive(self, world, opcode, reader):
        if opcode == INITIAL:
            # The same packet can also introduce a single new currency.
            rows = decode_initial(reader)
            self.currencies.update(rows)
            for currency_id in rows:
                self.pending_flags.pop(currency_id, None)
            self.received = True
        elif opcode == WEEKLY_RESET:
            if reader.remaining():
                raise ValueError("unexpected weekly currency reset payload")
            # The realm resets every weekly counter, including uncapped ones.
            # A reset says nothing about a pending purchase or a flag change.
            cleared = []
            for currency_id, row in self.currencies.items():
                if row.week_earned:
                    cleared.append(currency_id)
                self.currencies[currency_id] = row._replace(week_earned=0)
            emit_data(world, "currency_week_reset", {"cleared_ids": sorted(cleared)})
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

    def change_flag(self, world, args):
        if len(args) < 3 or args[-2] not in FLAGS or args[-1] not in ("on", "off"):
            raise ValueError("usage: currency-flag NAME_OR_ID backpack|inactive on|off")
        rows = self.query(world, args[:-2])["currencies"]
        if len(rows) != 1 or not " ".join(args[:-2]).strip():
            raise ValueError("choose one currency from currencies by name or ID")
        row = rows[0]
        if row["flags"] is None:
            raise ValueError("currency flags unavailable, check currencies after logging in again")

        key = args[-2]
        wanted = args[-1] == "on"
        currency_id = row["id"]
        current = self.pending_flags.get(currency_id, row["flags"])
        updated = current | FLAGS[key] if wanted else current & ~FLAGS[key]
        result = {"id": currency_id, "name": row["name"], "flag": key,
                  "observed": row[key], "requested": wanted, "request_sent": False}
        if current == updated:
            return dict(result, status="unchanged" if row[key] == wanted else "pending")

        if key == "backpack" and wanted:
            tracked = sum(bool(self.pending_flags.get(cid, value.flags or 0) & FLAGS[key])
                          for cid, value in self.currencies.items())
            if tracked >= BACKPACK_LIMIT:
                return dict(result, status="backpack_full", limit=BACKPACK_LIMIT)

        # This realm replaces the complete mask. Only an initial wallet row
        # (including a single-currency refresh) reports the saved bits.
        world.send_packet(SET_FLAGS, struct.pack("<II", updated, currency_id))
        self.pending_flags[currency_id] = updated
        return dict(result, status="requested", request_sent=True, requested_flags=updated)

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
