"""Realm charge snapshots and local estimates from confirmed casts."""

import math
import struct
import time
from typing import NamedTuple

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


SEND_CHARGES, CLEAR_CHARGES, CLEAR_ALL = 0x10F1, 0x00F2, 0x0C5B
REPLIES = {SEND_CHARGES, CLEAR_CHARGES, CLEAR_ALL}


class ChargeState(NamedTuple):
    consumed: int | None
    ready_at: float | None
    source: str


def decode_snapshot(reader):
    count = reader.read_bits(21)
    if reader.remaining() != count * 9:
        raise ValueError("invalid spell charge snapshot size")
    rows = {}
    for _ in range(count):
        remaining, consumed, category = reader.read_i32(), reader.read_u8(), reader.read_u32()
        if category == 0 or category in rows or consumed == 0 or remaining < 0:
            raise ValueError("invalid spell charge entry")
        rows[category] = (consumed, remaining)
    return rows


def decode_clear(reader, opcode):
    guid = PacketGuid()
    if opcode == CLEAR_ALL:
        guid.masks(reader, (0, 2, 5, 4, 3, 7, 6, 1))
        guid.seqs(reader, (6, 0, 1, 7, 3, 2, 5, 4))
        category = None
    else:
        guid.masks(reader, (6, 0, 2, 7, 5, 4, 3, 1))
        guid.seqs(reader, (7, 6, 4))
        category = reader.read_u32()
        guid.seqs(reader, (1, 3, 2, 0, 5))
    if reader.remaining():
        raise ValueError("unexpected charge reset trailer")
    return guid.value(), category


class SpellCharges:
    def __init__(self, catalog):
        self.catalog = catalog
        self.received = False
        self.watching = False
        self.states = {}
        self._spell_categories = {}
        self._categories = {}

    def _spell_category(self, spell):
        if spell not in self._spell_categories:
            try:
                self._spell_categories[spell] = self.catalog.spell_charge_category(spell)
            except (OSError, ValueError, struct.error):
                self._spell_categories[spell] = None
        return self._spell_categories[spell]

    def _category_data(self, category):
        if category not in self._categories:
            try:
                self._categories[category] = self.catalog.charge_category(category)
            except (OSError, ValueError, struct.error):
                self._categories[category] = None
        return self._categories[category]

    def set_spellbook(self, spells):
        self.watching = any(self._spell_category(spell) for spell in spells)

    def receive(self, guid, opcode, reader):
        if opcode == SEND_CHARGES:
            rows = decode_snapshot(reader)
            now = time.monotonic()
            self.states = {category: ChargeState(used, now + remaining / 1000, "realm")
                           for category, (used, remaining) in rows.items()}
            self.received = True
        else:
            owner, category = decode_clear(reader, opcode)
            if owner != guid:
                return False
            if category is None:
                self.states.clear()
                self.received = True
            else:
                self.states[category] = ChargeState(0, None, "realm")
        return True

    def _current(self, category, now):
        default = ChargeState(0, None, "realm") if self.received else ChargeState(None, None, "unknown")
        row = self.states.get(category, default)
        if row.ready_at is None or now < row.ready_at:
            return row
        if row.consumed == 1:
            return ChargeState(0, None, "estimated")
        data = self._category_data(category)
        if data is None:
            return ChargeState(None, None, "unknown")
        interval = data[1] / 1000
        regained = 1 + int((now - row.ready_at) / interval)
        if regained >= row.consumed:
            return ChargeState(0, None, "estimated")
        return ChargeState(row.consumed - regained, row.ready_at + regained * interval, "estimated")

    def observe_cast(self, guid, cast):
        if cast["caster_guid"] != str(guid) or not cast["cast_sequence"]:
            return None
        category = self._spell_category(cast["spell_id"])
        data = self._category_data(category) if category else None
        if data is None:
            return None
        now = time.monotonic()
        row = self._current(category, now)
        if row.consumed is None:
            return None
        self.states[category] = ChargeState(row.consumed + 1, row.ready_at or now + data[1] / 1000, "estimated")
        return category

    def snapshot(self, category=None, *, spell=None):
        now = time.monotonic()
        requested = category
        if spell is not None:
            requested = self._spell_category(spell)
        categories = sorted(self.states) if spell is None else []
        if requested is not None:
            categories = [requested]
        rows = []
        for charge_id in categories:
            row = self._current(charge_id, now)
            if requested is None and row.consumed == 0:
                continue
            data = self._category_data(charge_id)
            maximum, interval = data if data else (None, None)
            available = max(0, maximum - row.consumed) if maximum is not None and row.consumed is not None else None
            rows.append({"category_id": charge_id, "consumed": row.consumed, "base_max_charges": maximum,
                         "available": available, "recharge_interval_ms": interval,
                         "next_charge_remaining_ms": math.ceil((row.ready_at - now) * 1000) if row.ready_at else None,
                         "source": row.source})
        return {"received": self.received, "spell_id": spell, "category_id": requested, "charges": rows}

    def execute(self, world, args, options):
        if args or len(options) > 1 or options.keys() - {"spell", "category"}:
            raise ValueError("usage: spell-charges [spell=ID|category=ID]")
        filters = {key: int(value) for key, value in options.items()}
        if any(value <= 0 for value in filters.values()):
            raise ValueError("spell and category IDs must be positive")
        emit_data(world, "spell_charges", self.snapshot(**filters))
