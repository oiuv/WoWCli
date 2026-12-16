"""Dungeon Finder listings and lock reasons sent to a 5.4.8 character."""

import struct

from wowcli.gameplay.instance_activity import describe_encounter_mask
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


REQUEST = 0x006B
PLAYER_INFO, PARTY_INFO = 0x1861, 0x168E
REPLIES = {PLAYER_INFO, PARTY_INFO}
COMMANDS = {"lfg-list", "lfg-locks", "lfg-party-locks", "lfr-progress"}
RAID_FINDER_DIFFICULTY = 7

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


def _lookup(catalog, kind, record_id):
    try:
        return catalog.lookup(kind, record_id) or {}
    except (OSError, ValueError, struct.error):
        return {}


def _matching_rows(catalog, rows, query):
    for row in rows:
        if query.isdecimal() and int(query) != row["id"]:
            continue
        metadata = _lookup(catalog, "lfg-dungeon", row["id"])
        name = metadata.get("name")
        if query and not query.isdecimal() and query not in (name or "").casefold():
            continue
        yield dict(row, name=name, category=metadata.get("category"), difficulty_id=metadata.get("difficulty_id"),
                   map_id=metadata.get("map_id"))


def _raid_progress(catalog, options, locks, query):
    locks_by_id = {lock["id"]: lock for lock in locks}
    entries = []
    missing_metadata = []
    name_query = query if not query.isdecimal() else ""
    for option in _matching_rows(catalog, options, "" if name_query else query):
        if option["difficulty_id"] is None:
            missing_metadata.append(option["id"])
            continue
        if option["difficulty_id"] != RAID_FINDER_DIFFICULTY:
            continue
        if name_query and name_query not in (option["name"] or "").casefold():
            continue
        map_id = option["map_id"]
        mask = option["encounter_mask"]
        entries.append({
            "id": option["id"], "name": option["name"], "map_id": map_id,
            "map_name": _lookup(catalog, "map", map_id).get("name"),
            "difficulty_id": RAID_FINDER_DIFFICULTY, "lock": locks_by_id.get(option["id"]),
            "personal_loot": {
                "scope": "map", "encounter_mask": mask,
                "locked_encounters": describe_encounter_mask(catalog, map_id, RAID_FINDER_DIFFICULTY, mask),
            },
            "reward_preview": {field: option[field] for field in (
                "first_reward", "copper", "experience", "items", "currencies", "shortage_eligible", "shortages",
            )},
        })
    return {
        "status": "partial" if missing_metadata else "confirmed", "entries": entries,
        "unresolved_entry_ids": missing_metadata,
    }


def join_leader(world):
    group = world.party.group or {}
    leader = group.get("leader_guid")
    # The handler treats groups already formed by the Finder differently.
    return leader if leader and not group.get("lfg") and leader != str(world.char_guid) else None


def _roster_signature(group):
    if group is None:
        return None
    return (group["guid"], group["leader_guid"], group["lfg"],
            frozenset(member["guid"] for member in group["members"]))


def _entry_locks(rows, dungeon_id):
    return None if rows is None else [row for row in rows if row["id"] == dungeon_id]


class LfgEligibility:
    def __init__(self):
        self.player_info = None
        self.party_info = None

    def receive(self, opcode, reader):
        if opcode == PLAYER_INFO:
            self.player_info = decode_player_info(reader)
        else:
            self.party_info = decode_party_info(reader)

    def preview_join(self, world, dungeon_id):
        own = str(world.char_guid)
        group = world.party.group
        roster = _roster_signature(group)
        leader = join_leader(world)
        metadata = _lookup(world.client_catalog, "lfg-dungeon", dungeon_id)
        result = {"dungeon_id": dungeon_id, "name": metadata.get("name"), "map_id": metadata.get("map_id"),
                  "difficulty_id": metadata.get("difficulty_id"), "in_party": group is not None,
                  "leader_guid": group["leader_guid"] if group else None,
                  "join_blocker": "not_leader" if leader else None, "listed_for_rewards": None, "members": None}
        self.player_info = self.party_info = None
        world.send_packet(REQUEST, b"\x00\x80")
        if group is not None:
            world.send_packet(REQUEST, b"\x00\x00")

        def player_seen():
            return self.player_info is not None and self.player_info[0] == own

        def roster_changed():
            return _roster_signature(world.party.group) != roster

        world.play._wait(lambda: roster_changed() or (player_seen() and (group is None or self.party_info is not None)), 5)
        if roster_changed():
            return dict(result, status="roster_changed")

        _, options, own_locks = self.player_info if player_seen() else (None, None, None)
        if options is not None:
            result["listed_for_rewards"] = any(row["id"] == dungeon_id for row in options)
        members = [{"guid": own, "name": world.char_name, "self": True, "locks": _entry_locks(own_locks, dungeon_id)}]
        party_replies = {row["guid"]: row["locks"] for row in self.party_info or []}
        for member in group["members"] if group else ():
            guid = member["guid"]
            if guid != own:
                members.append({"guid": guid, "name": member["name"], "self": False,
                                "locks": _entry_locks(party_replies.get(guid), dungeon_id)})
        result["members"] = members
        if leader or any(member["locks"] for member in members):
            status = "blocked"
        elif (not metadata and not result["listed_for_rewards"]) or any(member["locks"] is None for member in members):
            status = "unconfirmed"
        else:
            status = "no_reported_locks"
        return dict(result, status=status)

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
        if verb == "lfr-progress":
            result = (_raid_progress(world.client_catalog, options, locks, query) if confirmed else
                      {"status": "unconfirmed", "entries": None, "unresolved_entry_ids": []})
            emit_data(world, event, result)
            return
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
