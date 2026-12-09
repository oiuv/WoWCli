"""Dungeon Finder listings and lock reasons sent to a 5.4.8 character."""

import struct

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


REQUEST = 0x006B
PLAYER_INFO, PARTY_INFO = 0x1861, 0x168E
REPLIES = {PLAYER_INFO, PARTY_INFO}
COMMANDS = {"lfg-list", "lfg-locks", "lfg-party-locks"}

LOCK_REASONS = {
    1: "insufficient_expansion", 2: "level_too_low", 3: "level_too_high",
    4: "item_level_too_low", 5: "item_level_too_high", 6: "unavailable",
    10: "wrong_faction", 1001: "attunement_level_too_low", 1002: "attunement_level_too_high",
    1022: "quest_not_completed", 1025: "missing_item", 1031: "not_in_season", 1034: "missing_achievement",
}


def _entry(value):
    return {"id": value & 0x00FFFFFF, "type_id": value >> 24}


def _lock(value, code, required, current):
    return dict(_entry(value), code=code, reason=LOCK_REASONS.get(code, "unknown"),
                required_item_level=required, current_item_level=current)


def _reward_header(reader):
    first_reward, shortage_eligible = bool(reader.read_bit()), bool(reader.read_bit())
    extra_currency, shortage_count, items = reader.read_bits(21), reader.read_bits(19), reader.read_bits(20)
    if extra_currency or shortage_count > 3:
        raise ValueError("unexpected LFG reward header")
    shortage_items = []
    for _ in range(shortage_count):
        currency_before, count, currency_after = reader.read_bits(21), reader.read_bits(20), reader.read_bits(21)
        if currency_before or currency_after:
            raise ValueError("unexpected LFG role shortage currency")
        shortage_items.append(count)
    currencies = reader.read_bits(21)
    return first_reward, shortage_eligible, shortage_items, items, currencies


def _items(reader, count, *, shortage=False):
    if count * 12 > reader.remaining():
        raise ValueError("invalid LFG reward item count")
    items = []
    for _ in range(count):
        first, second, display = reader.read_u32(), reader.read_u32(), reader.read_u32()
        item_id, quantity = (first, second) if shortage else (second, first)
        items.append({"id": item_id, "count": quantity, "display_id": display})
    return items


def _reward(reader, header):
    first_reward, shortage_eligible, shortage_items, item_count, currency_count = header
    experience = reader.read_u32()
    shortages = []
    for tier, count in enumerate(shortage_items):
        reader.skip(4)  # Reserved.
        items = _items(reader, count, shortage=True)
        role_mask = reader.read_u32()
        reader.skip(4)
        shortages.append({"tier": tier, "role_mask": role_mask, "items": items})
    reader.skip(8)
    copper = reader.read_i32()
    items = _items(reader, item_count)
    reader.skip(20)
    entry = _entry(reader.read_u32())
    if currency_count * 8 > reader.remaining():
        raise ValueError("invalid LFG reward currency count")
    currencies = [{"id": reader.read_u32(), "amount": reader.read_u32() // 100}
                  for _ in range(currency_count)]
    reader.skip(20)
    encounter_mask = reader.read_u32()
    reader.skip(4)
    return dict(entry, first_reward=first_reward, experience=experience, copper=copper,
                items=items, currencies=currencies, shortage_eligible=shortage_eligible,
                shortages=shortages, encounter_mask=encounter_mask)


def decode_player_info(reader):
    lock_count, has_guid, option_count = reader.read_bits(20), reader.read_bit(), reader.read_bits(17)
    if lock_count * 16 + option_count * 68 > reader.remaining():
        raise ValueError("invalid LFG player info count")
    headers = [_reward_header(reader) for _ in range(option_count)]
    guid = PacketGuid()
    if has_guid:
        guid.masks(reader, (5, 1, 2, 7, 3, 0, 6, 4))
        guid.seqs(reader, (7, 2, 3, 0, 4, 5, 6, 1))
    options = [_reward(reader, header) for header in headers]
    locks = [_lock(reader.read_u32(), reader.read_u32(), reader.read_u32(), reader.read_u32())
             for _ in range(lock_count)]
    if reader.remaining():
        raise ValueError("unexpected LFG player info trailer")
    return str(guid.value()) if has_guid else None, options, locks


def decode_party_info(reader):
    count = reader.read_bits(22)
    if count * 21 > reader.remaining() * 8 + 2:
        raise ValueError("invalid LFG party member count")
    headers = []
    for _ in range(count):
        guid = None
        if reader.read_bit():
            guid = PacketGuid()
            guid.masks(reader, (3, 6, 0, 5, 2, 7, 4, 1))
        headers.append((guid, reader.read_bits(20)))

    members = []
    for guid, lock_count in headers:
        if lock_count * 16 > reader.remaining():
            raise ValueError("invalid LFG party lock count")
        locks = []
        for _ in range(lock_count):
            current, entry, required, reason = (reader.read_u32() for _ in range(4))
            locks.append(_lock(entry, reason, required, current))
        if guid is not None:
            guid.seqs(reader, (3, 6, 0, 5, 2, 7, 4, 1))
        members.append({"guid": str(guid.value()) if guid is not None else None, "locks": locks})
    if reader.remaining():
        raise ValueError("unexpected LFG party info trailer")
    return members


def _matching_rows(catalog, rows, query):
    for row in rows:
        if query.isdecimal() and int(query) != row["id"]:
            continue
        try:
            metadata = catalog.lookup("lfg-dungeon", row["id"]) or {}
        except (OSError, ValueError, struct.error):
            metadata = {}
        name = metadata.get("name")
        if query and not query.isdecimal() and query not in (name or "").casefold():
            continue
        yield dict(row, name=name, category=metadata.get("category"), difficulty_id=metadata.get("difficulty_id"))


class LfgEligibility:
    def __init__(self):
        self.player_info = None
        self.party_info = None

    def receive(self, opcode, reader):
        if opcode == PLAYER_INFO:
            self.player_info = decode_player_info(reader)
        else:
            self.party_info = decode_party_info(reader)

    def execute(self, world, verb, args):
        query = " ".join(args).casefold()
        event = verb.replace("-", "_")
        if verb == "lfg-party-locks":
            self._party_locks(world, event, query)
            return

        self.player_info = None
        world.send_packet(REQUEST, b"\x00\x80")
        confirmed = world.play._wait(
            lambda: self.player_info is not None and self.player_info[0] == str(world.char_guid), 5
        )
        options = locks = None
        if confirmed:
            _, options, locks = self.player_info
        if verb == "lfg-list":
            by_id = {lock["id"]: lock for lock in locks or []}
            rows = None if options is None else [
                dict(row, lock=by_id.get(row["id"]))
                for row in _matching_rows(world.client_catalog, options, query)
            ]
        else:
            rows = None if locks is None else list(_matching_rows(world.client_catalog, locks, query))
        emit_data(world, event, {"status": "confirmed" if confirmed else "unconfirmed", "entries": rows})

    def _party_locks(self, world, event, query):
        if not world.party.group:
            emit_data(world, event, {"status": "not_in_group", "members": None})
            return
        self.party_info = None
        world.send_packet(REQUEST, b"\x00\x00")
        confirmed = world.play._wait(lambda: self.party_info is not None, 5)
        members = None
        if confirmed:
            names = {row["guid"]: row["name"] for row in (world.party.group or {}).get("members", ())}
            members = [
                dict(row, name=names.get(row["guid"]),
                     locks=list(_matching_rows(world.client_catalog, row["locks"], query)))
                for row in self.party_info
            ]
        emit_data(world, event, {"status": "confirmed" if confirmed else "unconfirmed", "members": members})
