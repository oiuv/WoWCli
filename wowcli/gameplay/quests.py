"""Quest and creature queries used by a normal 5.4.8 player session."""

import math
import struct
import time

from navpath.nav import NavError, NavTimeout
from wowcli.gameplay import nearby_query, npc_approach, quest_acceptance, quest_map, quest_navigation, quest_route, quest_turnins
from wowcli.gameplay.quest_progress import quest_objectives
from wowcli.packet import PacketGuid
from wowcli.session import ActionDeadlineExceeded, emit_data


CREATURE_QUERY, CREATURE_REPLY = 0x0842, 0x048B
GAME_OBJECT_QUERY, GAME_OBJECT_REPLY = 0x1461, 0x06BF
QUEST_QUERY, QUEST_REPLY = 0x02D5, 0x0276
QUEST_LIST = 0x02D4
QUEST_STATUS_QUERY, QUEST_STATUS_REPLY = 0x02F1, 0x06CE
QUEST_POI_QUERY, QUEST_POI_REPLY = 0x10C2, 0x067F
AVAILABLE, TURN_IN, IN_PROGRESS = 0x0994, 0x3648, 0x0020
GIVER_FILTERS = {"available": AVAILABLE, "turn_in": TURN_IN, "in_progress": IN_PROGRESS}
NEARBY_USAGE = "usage: quest-nearby [RADIUS] [status=available|turn-in|in-progress] [limit=N]"
CHAIN_TIMEOUT = 12.0
CHAIN_USAGE = "usage: quest-chain QUEST_ID [limit=1..25] [timeout=SECONDS]"
COMMANDS = {"creature-info", "object-info", "quest-nearby", "quest-list", "quest-info", "quest-poi", "quest-go",
            "quest-turnins", "quest-chain", "quest-map", "quest-route"}


def decode_giver_statuses(reader):
    """Player::SendQuestGiverStatusMultiple returns the full set in view."""
    # QuestGiverStatusMultiple::Write has no final FlushBits. With no
    # rows, only the first 16 zero bits of the 21-bit count reach the wire.
    if reader.remaining() < 3:
        if reader.remaining() == 2 and reader.read_u16() == 0:
            return {}
        raise ValueError("truncated quest giver status count")
    count = reader.read_bits(21)
    if count > reader.remaining() // 5:  # one mask byte and a 32-bit status per giver
        raise ValueError("truncated quest giver status list")
    guids = []
    for _ in range(count):
        guid = PacketGuid()
        guid.masks(reader, (4, 0, 3, 6, 5, 7, 1, 2))
        guids.append(guid)
    result = {}
    for guid in guids:
        guid.seqs(reader, (6, 2, 7, 5, 4))
        status = reader.read_u32()
        guid.seqs(reader, (1, 3, 0))
        result[guid.value()] = status
    return result


def _givers(play, selected):
    mask = GIVER_FILTERS.get(selected, AVAILABLE | TURN_IN | IN_PROGRESS)
    for guid, status in play.qg_status.items():
        obj = play.objs.get(guid)
        if status & mask and obj and obj.kind in ("unit", "go"):
            flags = {key: bool(status & bit) for key, bit in GIVER_FILTERS.items()}
            yield obj, {"kind": obj.kind, "status": status, **flags}


def _read_text(reader, length):
    if reader.remaining() < length:
        raise ValueError("truncated text")
    return reader.read_string(length).decode("utf-8", errors="replace")


def _skip_words(reader, count):
    if reader.remaining() < count * 4:
        raise ValueError("truncated quest fields")
    reader.read_string(count * 4)


def decode_creature(reader):
    entry = reader.read_u32()
    if not reader.read_bit():
        return {"entry": entry, "found": False}
    title_len = reader.read_bits(11)
    item_count = reader.read_bits(22)
    reader.read_bits(11)
    name_len = reader.read_bits(11)
    reader.read_bits(77)
    leader = bool(reader.read_bit())
    icon_len = reader.read_bits(6)

    first_credit = reader.read_u32()
    models = [reader.read_u32(), reader.read_u32()]
    expansion, family_type = reader.read_u32(), reader.read_u32()
    reader.read_f32()
    flags, flags2, rank, movement = (reader.read_u32() for _ in range(4))
    name = _read_text(reader, name_len).rstrip("\x00")
    title = _read_text(reader, title_len).rstrip("\x00")
    models.extend((reader.read_u32(), reader.read_u32()))
    # Empty icon names are encoded with a length of one but no byte on this core.
    icon = _read_text(reader, icon_len).rstrip("\x00") if icon_len > 1 else ""
    quest_items = [reader.read_u32() for _ in range(item_count)]
    second_credit = reader.read_u32()
    reader.read_f32()
    return {
        "entry": entry, "found": True, "name": name, "title": title, "type": family_type,
        "rank": rank, "family": reader.read_u32(), "flags": flags, "flags2": flags2,
        "models": models, "movement": movement, "expansion": expansion, "leader": leader,
        "icon": icon, "kill_credit": [first_credit, second_credit], "quest_items": quest_items,
    }


def decode_game_object(reader):
    found = bool(reader.read_bit())
    entry = reader.read_u32()
    if not found:
        return {"entry": entry, "found": False}
    size = reader.read_u32()
    if size != reader.remaining():
        raise ValueError("invalid game object size")
    result = {"entry": entry, "found": True}
    if not size:
        return result
    result["type"] = reader.read_u32()
    result["display_id"] = reader.read_u32()
    result["name"] = reader.read_cstr().decode("utf-8", errors="replace")
    for _ in range(3):
        reader.read_cstr()  # Unused alternative names
    result["icon"] = reader.read_cstr().decode("utf-8", errors="replace")
    result["cast_bar_caption"] = reader.read_cstr().decode("utf-8", errors="replace")
    reader.read_cstr()  # Reserved string
    type_data_0 = reader.read_u32()
    if result["type"] in (3, 10):  # GAMEOBJECT_TYPE_CHEST and GAMEOBJECT_TYPE_GOOBER
        result["lock_id"] = type_data_0
    type_data_1 = reader.read_u32()
    if result["type"] == 8:  # GAMEOBJECT_TYPE_SPELL_FOCUS
        result.update(focus_id=type_data_0, focus_radius=type_data_1)
    elif result["type"] == 25:  # GAMEOBJECT_TYPE_FISHINGHOLE
        result["fishing_radius"] = type_data_0
    _skip_words(reader, 5)
    type_data_7 = reader.read_u32()
    _skip_words(reader, 24)
    if result["type"] == 9:  # GAMEOBJECT_TYPE_TEXT
        result["first_page"] = type_data_0 or None
    elif result["type"] == 10:
        result["first_page"] = type_data_7 or None
    result["scale"] = reader.read_f32()
    result["quest_items"] = [reader.read_u32() for _ in range(reader.read_u8())]
    reader.read_u32()
    if reader.remaining():
        raise ValueError("invalid game object trailer")
    return result


def decode_giver_list(reader):
    _skip_words(reader, 2)
    guid = bytearray(8)
    guid[2] = reader.read_bit()
    greeting_len = reader.read_bits(11)
    guid[6], guid[0] = reader.read_bit(), reader.read_bit()
    count = reader.read_bits(19)
    if count > reader.remaining() // 20:
        raise ValueError("invalid quest list count")
    headers = [(bool(reader.read_bit()), reader.read_bits(9)) for _ in range(count)]
    for index in (1, 3, 4, 5, 7):
        guid[index] = reader.read_bit()

    for index in (1, 0, 6, 7):
        guid[index] = reader.read_byte_seq(guid[index])
    entries = []
    for repeatable, title_len in headers:
        flags, quest = reader.read_u32(), reader.read_u32()
        title = _read_text(reader, title_len)
        flags_ex, icon, level = reader.read_u32(), reader.read_u32(), reader.read_i32()
        entries.append({"quest": quest, "title": title, "level": level, "icon": icon,
                        "repeatable": repeatable, "flags": flags, "flags_ex": flags_ex})
    for index in (5, 3, 2):
        guid[index] = reader.read_byte_seq(guid[index])
    greeting = _read_text(reader, greeting_len)
    guid[4] = reader.read_byte_seq(guid[4])
    if reader.remaining():
        raise ValueError("unexpected quest list trailer")
    return {"guid": int.from_bytes(guid, "little"), "greeting": greeting, "quests": entries}


def _decode_quest_rewards(reader, text_lengths):
    # The query reply interleaves reward slots and localized strings.
    choice_ids, choice_counts = [0] * 6, [0] * 6
    fixed_ids, fixed_counts = [0] * 4, [0] * 4
    _skip_words(reader, 1)
    choice_ids[4], fixed_ids[3], fixed_counts[1], choice_counts[2] = (
        reader.read_u32() for _ in range(4)
    )
    currencies = [{"id": reader.read_u32(), "count": reader.read_u32()} for _ in range(4)]
    _skip_words(reader, 3 + 5 * 3)  # Miscellaneous fields and reputation triplets
    money = reader.read_i32()
    choice_counts[4], choice_counts[1], flags_ex = (reader.read_u32() for _ in range(3))
    area = _read_text(reader, text_lengths["area"])
    choice_ids[1] = reader.read_u32()
    _skip_words(reader, 1)
    fixed_ids[0] = reader.read_u32()
    completion = _read_text(reader, text_lengths["completion"])
    choice_ids[3] = reader.read_u32()
    _skip_words(reader, 1)
    _read_text(reader, text_lengths["giver_text"])
    summary = _read_text(reader, text_lengths["summary"])
    _skip_words(reader, 1)
    choice_ids[5] = reader.read_u32()
    suggested_players = reader.read_u32()
    _skip_words(reader, 2)
    fixed_ids[1] = reader.read_u32()
    min_level = reader.read_i32()
    _skip_words(reader, 2)
    level = reader.read_i32()
    _skip_words(reader, 2)
    xp_difficulty = reader.read_u32()
    description = _read_text(reader, text_lengths["description"])
    fixed_counts[0], choice_counts[5], fixed_counts[2] = (reader.read_u32() for _ in range(3))
    _skip_words(reader, 2)
    _read_text(reader, text_lengths["turnin_name"])
    _skip_words(reader, 4)
    title = _read_text(reader, text_lengths["title"])
    category = reader.read_u32()
    _skip_words(reader, 4)
    next_quest = reader.read_u32()
    choice_ids[0] = reader.read_u32()
    _read_text(reader, text_lengths["giver_name"])
    _skip_words(reader, 3)
    choice_ids[2] = reader.read_u32()
    _skip_words(reader, 1)
    fixed_counts[3] = reader.read_u32()
    _skip_words(reader, 1)
    fixed_ids[2] = reader.read_u32()
    _skip_words(reader, 2)
    _read_text(reader, text_lengths["turnin_text"])
    choice_counts[3] = reader.read_u32()
    _skip_words(reader, 1)
    zone_or_sort = reader.read_i32()
    _skip_words(reader, 1)
    choice_counts[0] = reader.read_u32()
    reward_spell = reader.read_u32()
    _skip_words(reader, 3)
    flags, package_id, source_item = (reader.read_u32() for _ in range(3))

    return {
        "title": title, "summary": summary, "description": description,
        "completion": completion, "area_description": area, "flags": flags, "flags_ex": flags_ex,
        "min_level": min_level, "level": level, "category": category, "zone_or_sort": zone_or_sort,
        "suggested_players": suggested_players, "next_quest": next_quest, "source_item": source_item,
        "rewards": {
            "money": money, "spell": reward_spell, "xp_difficulty": xp_difficulty, "package": package_id,
            "items": [{"id": item, "count": count} for item, count in zip(fixed_ids, fixed_counts) if item],
            "choices": [{"id": item, "count": count} for item, count in zip(choice_ids, choice_counts) if item],
            "currencies": [currency for currency in currencies if currency["id"]],
        },
    }


def decode_quest(reader):
    quest = reader.read_u32()
    if not reader.read_bit():
        return {"quest": quest, "found": False}
    text_lengths = {
        key: reader.read_bits(bits) for key, bits in (
            ("turnin_text", 10), ("title", 9), ("completion", 11), ("description", 12),
            ("turnin_name", 8), ("giver_name", 8), ("giver_text", 10), ("area", 9),
        )
    }
    objective_count = reader.read_bits(19)
    text_lengths["summary"] = reader.read_bits(12)
    headers = [(reader.read_bits(8), reader.read_bits(22)) for _ in range(objective_count)]
    objectives = []
    for desc_len, visual_count in headers:
        amount, objective = reader.read_i32(), reader.read_u32()
        description = _read_text(reader, desc_len)
        flags = reader.read_u32()
        storage = reader.read_u8()
        kind, object_id = reader.read_u8(), reader.read_u32()
        effects = [reader.read_u32() for _ in range(visual_count)]
        objectives.append({
            "id": objective, "type": kind, "object": object_id, "amount": amount,
            "storage": storage if storage < 128 else storage - 256, "description": description,
            "flags": flags, "visual_effects": effects,
        })
    result = _decode_quest_rewards(reader, text_lengths)
    result.update(quest=quest, found=True, objectives=objectives)
    if reader.remaining():
        raise ValueError("unexpected data after quest reply")
    return result


def decode_poi(reader):
    count = reader.read_bits(20)
    sizes = [[reader.read_bits(21) for _ in range(reader.read_bits(18))] for _ in range(count)]
    result = {}
    for blobs in sizes:
        markers = []
        for length in blobs:
            floor = reader.read_u32()
            points = [[reader.read_i32(), reader.read_i32()] for _ in range(length)]
            index, blob_id, objective = reader.read_i32(), reader.read_u32(), reader.read_u32()
            _skip_words(reader, 1)
            map_id, repeated, area_id = (reader.read_u32() for _ in range(3))
            if repeated != length:
                raise ValueError("quest POI point count differs from header")
            _skip_words(reader, 1)
            flags, priority = reader.read_u32(), reader.read_u32()
            markers.append({"floor": floor, "points": points, "objective_index": index,
                            "blob": blob_id, "objective": objective, "map": map_id,
                            "area": area_id, "flags": flags, "priority": priority})
        quest = reader.read_u32()
        if reader.read_u32() != len(blobs):
            raise ValueError("quest POI blob count differs from header")
        result[quest] = markers
    if reader.read_u32() != count or reader.remaining():
        raise ValueError("invalid quest POI trailer")
    return result


DECODERS = {
    CREATURE_REPLY: decode_creature, GAME_OBJECT_REPLY: decode_game_object,
    QUEST_LIST: decode_giver_list, quest_turnins.REPLY: quest_turnins.decode,
    QUEST_REPLY: decode_quest, QUEST_POI_REPLY: decode_poi,
}


class QuestDiscovery:
    def __init__(self, catalog):
        self.creatures = {}
        self.game_objects = {}
        self.quests = {}
        self.pois = {}
        self.turnins = None
        self.menu = None
        self.catalog = catalog

    def receive(self, op, reader):
        result = DECODERS[op](reader)
        if op == CREATURE_REPLY:
            self.creatures[result["entry"]] = result
        elif op == GAME_OBJECT_REPLY:
            self.game_objects[result["entry"]] = result
        elif op == QUEST_REPLY:
            self.quests[result["quest"]] = result
        elif op == quest_turnins.REPLY:
            self.turnins = result
        elif op == QUEST_LIST:
            self.menu = result
        else:
            self.pois.update(result)

    def prime_givers(self, world, entries):
        pending = []
        for kind, entry in entries:
            cache = self.creatures if kind == "unit" else self.game_objects
            if entry in cache:
                continue
            pending.append((cache, entry))
            if kind == "unit":
                world.send_packet(CREATURE_QUERY, struct.pack("<I", entry))
            else:
                world.send_packet(GAME_OBJECT_QUERY, struct.pack("<I", entry) + b"\x00")
        if pending:
            world.play._wait(lambda: all(entry in cache for cache, entry in pending), 4.0)

    def template_names(self, world, entries):
        keys = dict.fromkeys(entries)
        self.prime_givers(world, keys)
        names = {}
        for kind, entry in keys:
            cache = self.creatures if kind == "unit" else self.game_objects
            names[kind, entry] = (cache.get(entry) or {}).get("name")
        return names

    def creature(self, world, entry):
        self.prime_givers(world, [("unit", entry)])
        return self.creatures.get(entry)

    def game_object(self, world, entry):
        self.prime_givers(world, [("go", entry)])
        return self.game_objects.get(entry)

    def prime_quests(self, world, quests, *, timeout=4.0):
        missing = [quest for quest in dict.fromkeys(quests) if quest not in self.quests]
        for quest in missing:
            world.send_packet(QUEST_QUERY, struct.pack("<I", quest) + b"\x00")
        if missing:
            world.play._wait(lambda: all(quest in self.quests for quest in missing), timeout)

    def quest(self, world, quest):
        self.prime_quests(world, [quest])
        return self.quests.get(quest)

    def nearby(self, world, args):
        radius, selected, limit = nearby_query.parse(args, NEARBY_USAGE, "status", GIVER_FILTERS)
        previous = world.play.qg_status
        world.send_packet(QUEST_STATUS_QUERY, b"")
        world.pump(4.0, stop_on=(QUEST_STATUS_REPLY,))
        if world.play.qg_status is previous:
            raise ValueError("quest giver status reply not received")
        summary, rows = nearby_query.closest(world, _givers(world.play, selected), radius, limit)
        return {**summary, "status": selected, "givers": rows}

    def list_at(self, world, npc, *, is_go=False):
        player = world.play
        self.menu = None
        world.gossip = None
        player.quest_details = None
        previous_offer, previous_request = player.offer, player.request_items

        def turnin_window():
            # A single active quest can open a turn-in window without a menu.
            for kind, record, previous in (("quest_reward", player.offer, previous_offer),
                                           ("quest_request_items", player.request_items, previous_request)):
                if record is not None and record is not previous and record["giver_guid"] == str(npc.guid):
                    row = {"quest": record["quest"], "title": record["title"], "window": kind}
                    if "can_complete" in record:
                        row["can_complete"] = record["can_complete"]
                    return row

        if is_go:
            world.gameobject_use(npc.guid)
        else:
            player.questgiver_hello(npc.guid)
        player._wait(lambda: (self.menu is not None and self.menu["guid"] == npc.guid)
                     or (world.gossip is not None and world.gossip["guid"] == npc.guid)
                     or quest_acceptance.matches(player.quest_details, npc.guid) or turnin_window() is not None, 5.0)
        if self.menu is not None and self.menu["guid"] == npc.guid:
            return self.menu["quests"]
        if world.gossip is not None and world.gossip["guid"] == npc.guid:
            return [{**quest, "quest": quest["id"]} for quest in world.gossip["quests"]]
        if quest_acceptance.matches(player.quest_details, npc.guid):
            details = player.quest_details
            return [{"quest": details["quest"], "title": details["title"], "window": "quest_details",
                     "flags": details["flags"]}]
        if window := turnin_window():
            return [window]
        raise ValueError("no quest dialog received from this giver")

    def observe_list(self, world, giver, *, is_go=False):
        player = world.play
        before = set(player.quest_log())
        rows = self.list_at(world, giver, is_go=is_go)
        menu = self.menu if self.menu and self.menu["guid"] == giver.guid else None
        if len(rows) == 1 and rows[0].get("window") == "quest_details":
            quest = rows[0]["quest"]
            # SendPreparedQuest can add a single quest before sending its details.
            # The player's updated fields may arrive in the next world tick.
            if quest not in before and rows[0]["flags"] & quest_acceptance.QUEST_FLAGS_AUTO_ACCEPT:
                player._wait(lambda: quest in player.quest_log(), 1.0)

        observed = []
        for row in rows:
            status = player.quest_status(row["quest"])
            added = row["quest"] not in before and status in quest_acceptance.IN_LOG
            observed.append(dict(row, quest_status=status, added_to_log=added))
        if menu:
            return {"window": "quest_list", "quests": observed, "greeting": menu["greeting"]}
        window = rows[0].get("window") if rows else None
        return {"window": window or "gossip", "quests": observed}

    def chain(self, world, args):
        if not args or not args[0].isdecimal() or len(args[0]) > 10:
            raise ValueError(CHAIN_USAGE)
        start = int(args[0])
        options = {}
        for token in args[1:]:
            key, separator, value = token.partition("=")
            if key not in ("limit", "timeout") or key in options or not separator:
                raise ValueError(CHAIN_USAGE)
            options[key] = value
        try:
            limit = int(options.get("limit", 10))
            timeout = float(options.get("timeout", CHAIN_TIMEOUT))
        except ValueError:
            raise ValueError(CHAIN_USAGE) from None
        if not (0 < start <= 0xFFFFFFFF and 1 <= limit <= 25 and math.isfinite(timeout) and timeout > 0):
            raise ValueError(CHAIN_USAGE)

        deadline = time.monotonic() + timeout
        quest = start
        found = {}
        while quest and quest not in found and len(found) < limit:
            if quest not in self.quests:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    reason = "timeout"
                    break
                self.prime_quests(world, (quest,), timeout=min(remaining, 4.0))
            info = self.quests.get(quest)
            if info is None:
                reason = "timeout" if time.monotonic() >= deadline else "no_reply"
                break
            if not info["found"]:
                reason = "quest_not_found"
                break
            found[quest] = info
            quest = info["next_quest"]
        else:
            reason = "end_of_chain" if not quest else ("cycle" if quest in found else "limit")

        active = world.play.quest_log()
        steps = [{"quest": identifier, "title": info["title"], "min_level": info["min_level"],
                  "quest_status": world.play.quest_status(identifier), "in_log": identifier in active,
                  "next_quest": info["next_quest"] or None}
                 for identifier, info in found.items()]
        status = "complete" if reason == "end_of_chain" else ("partial" if steps else "unavailable")
        return {"starting_quest": start, "status": status, "stop_reason": reason,
                "continuation_quest": quest or None, "steps": steps}

    def lookup_marker_batch(self, world, writer, quests):
        requested = tuple(dict.fromkeys(quests))
        if not requested:
            return {}
        if len(requested) > 25:
            raise ValueError("the realm accepts at most 25 quest POI IDs")
        for quest in requested:
            self.pois.pop(quest, None)
        bits = writer()
        bits.bits(len(requested), 22)
        world.send_packet(QUEST_POI_QUERY, bits.flush() + struct.pack(f"<{len(requested)}I", *requested))
        world.play._wait(lambda: all(quest in self.pois for quest in requested), 4.0)
        return {quest: self.pois[quest] for quest in requested if quest in self.pois}

    def lookup_markers(self, world, writer, quest):
        result = self.lookup_marker_batch(world, writer, (quest,))
        if quest not in result:
            raise ValueError("quest map reply not received")
        return result[quest]

    def go(self, world, writer, nav, quest, objective_index, height=None, timeout=quest_navigation.DEFAULT_TIMEOUT,
           preview=False, blob=None):
        def failed(status, message):
            if not preview:
                raise ValueError(message)
            return quest_navigation.route_result(world, quest, objective_index, preview, status=status)

        if nav is None:
            return failed("navigation_unavailable", "quest-go requires the local navigation helper")
        if world.pos is None or world.map_id is None:
            return failed("position_unavailable", "wait for the player's map and position")
        deadline = time.monotonic() + timeout
        try:
            with world.action_budget(timeout):
                reply = self.lookup_marker_batch(world, writer, (quest,))
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ActionDeadlineExceeded
                if quest not in reply:
                    return failed("marker_reply_unconfirmed", "quest map reply not received")
                markers = reply[quest]
                if blob is not None:
                    markers = [marker for marker in markers if marker["blob"] == blob]
                return quest_navigation.walk(world, nav, markers, quest, objective_index, height,
                                             remaining, preview=preview)
        except (ActionDeadlineExceeded, NavTimeout):
            return failed("navigation_timeout", "quest navigation timed out")
        except NavError:
            return failed("navigation_unavailable", "quest-go could not query the local navigation helper")

    def describe(self, world, quest_id):
        info = self.quest(world, quest_id)
        if not info or not info["found"]:
            raise ValueError("quest details unavailable")
        result = dict(info)
        result["status"] = world.play.quest_status(quest_id)
        log_entry = world.play.quest_log().get(quest_id)
        objectives = quest_objectives(world, info, log_entry, result["status"])
        for objective in objectives:
            if objective["type"] in (0, 3, 11):  # Creature, talk-to, battle pet trainer
                if objective["object"] > 0:
                    creature = self.creature(world, objective["object"]) or {}
                    objective["name"] = creature.get("name")
            elif objective["type"] == 2 and objective["object"] > 0:
                game_object = self.game_object(world, objective["object"]) or {}
                objective["name"] = game_object.get("name")
            elif objective["type"] == 1:
                try:
                    item = self.catalog.lookup("item", objective["object"])
                except (OSError, ValueError, struct.error):
                    item = None
                if item:
                    objective["name"] = item["name"]
        result["objectives"] = objectives
        return result

    def execute(self, world, writer, command, args, navigation=None):
        if command == "quest-go":
            data = self.go(world, writer, navigation, *quest_navigation.arguments(args))
        elif command == "quest-route":
            data = quest_route.preview(world, self, writer, navigation, args)
        elif command == "quest-turnins":
            data = quest_turnins.query(world, self, args)
        elif command == "quest-chain":
            data = self.chain(world, args)
        elif command == "quest-map":
            data = quest_map.overview(world, self, writer, args)
        elif command == "quest-list":
            with npc_approach.dialogue_source(world, command, args) as (giver, requested, is_go, _):
                data = self.observe_list(world, giver, is_go=is_go)
                data.update(entry=giver.entry, giver_guid=str(giver.guid), requested_guid=requested,
                            kind="go" if is_go else "unit")
        elif command == "quest-nearby":
            data = self.nearby(world, args)
        else:
            if len(args) != 1:
                raise ValueError(f"{command} requires one numeric ID")
            entry = int(args[0])
            if not 0 < entry <= 0xFFFFFFFF:
                raise ValueError("ID is out of range")
            if command in ("creature-info", "object-info"):
                query = self.creature if command == "creature-info" else self.game_object
                data = query(world, entry)
                if data is None:
                    raise ValueError(f"{command} query reply not received")
            elif command == "quest-info":
                data = self.describe(world, entry)
            else:
                data = {"quest": entry, "markers": self.lookup_markers(world, writer, entry)}
        emit_data(world, command.replace("-", "_"), data)
        return data
