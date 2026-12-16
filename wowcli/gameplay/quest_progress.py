"""Quest log observations, live tracking, and persistent quest completion bits."""

import math
import struct
import time

from wowcli.session import emit_data


INITIAL_SETUP = 0x0A8B
SET_BIT, CLEAR_BIT, CLEAR_BITS = 0x0354, 0x03EC, 0x0364
REPLIES = {INITIAL_SETUP, SET_BIT, CLEAR_BIT, CLEAR_BITS}
PLAYER_KILL_CREDIT = 0x0256
REMOVE_QUEST = 0x0779
ITEM = 1
CURRENCY, LEARN_SPELL, MIN_REPUTATION, MAX_REPUTATION, MONEY, PLAYER_KILLS, AREA_TRIGGER = 4, 5, 6, 7, 8, 9, 10
LIVE_REQUIREMENTS = {CURRENCY, MIN_REPUTATION, MAX_REPUTATION, MONEY}
META_CONQUEST_CATEGORY = 89  # This realm omits these currencies from the wallet packets.
OPTIONAL_OBJECTIVE = 0x04
DAILY_QUEST, WEEKLY_QUEST = 0x1000, 0x8000
HISTORY_PAGE_SIZE = 20
HISTORY_MAX_PAGE = 50
HISTORY_MAX_ID = 0xFFFFFFFF
HISTORY_USAGE = "usage: quest-history [min-id=ID] [max-id=ID] [offset=N] [limit=1..50] [titles=0|1]"


def player_kill_credit(world, body):
    """The realm sends a cumulative count before updating the quest log slot."""
    quest, count = struct.unpack("<II", body)
    if not quest or not count:
        raise ValueError("invalid player kill quest credit")
    definition = world.quest_discovery.quests.get(quest, {})
    # Player::KilledPlayerCredit stops at the first matching objective.
    objective = next((row for row in definition.get("objectives", ())
                      if row["type"] == PLAYER_KILLS), {})
    emit_data(world, "quest_credit", {
        "quest": quest, "type": PLAYER_KILLS, "count": count,
        "object": objective.get("object"), "required": objective.get("amount"),
    })


def currency_requirement(world, currency_id, amount):
    try:
        currency = world.client_catalog.lookup("currency", currency_id)
    except (OSError, ValueError, struct.error):
        currency = None
    result = {"progress": None, "progress_source": None, "complete": None}
    if not currency:
        return result
    result["name"] = currency["name"]
    wallet = world.currency_wallet
    balance, _ = wallet.observation(currency_id)
    if balance is None:
        if (not wallet.received or currency["category_id"] == META_CONQUEST_CATEGORY
                or currency_id in wallet.currencies):
            return result
        return dict(result, progress=0, progress_source="currency_wallet", complete=False)

    # The realm sends whole display units but compares quest requirements to the raw count.
    precision = currency["precision"]
    lower = balance * precision
    upper = lower + precision - 1
    result["progress_source"] = "currency_wallet"
    if lower >= amount or upper < amount:
        result["complete"] = lower >= amount
    if lower == upper:
        result["progress"] = lower
    else:
        result["progress_range"] = {"min": lower, "max": upper}
    return result


def resource_progress(world, objective):
    kind, target, amount = objective["type"], objective["object"], objective["amount"]
    if kind == CURRENCY:
        return dict(currency_requirement(world, target, amount), comparison="at_least")
    if kind == MONEY:
        count = world.play.money_copper()
        return {"progress": count, "progress_source": "money" if count is not None else None,
                "complete": count >= amount if count is not None else None, "comparison": "at_least"}

    faction = world.reputation.for_faction(world, target) or {}
    count = faction.get("standing")
    maximum = kind == MAX_REPUTATION
    result = {"progress": count, "progress_source": "reputation" if count is not None else None,
              "complete": (count <= amount if maximum else count >= amount) if count is not None else None,
              "comparison": "at_most" if maximum else "at_least"}
    if faction:
        result["name"] = faction["name"]
    return result


def objective_progress(world, objective, log_entry):
    kind, index = objective["type"], objective["storage"]
    if kind in LIVE_REQUIREMENTS:
        return resource_progress(world, objective)
    if log_entry is None:
        return {"progress": None, "progress_source": None, "complete": None}
    count = None
    source = None
    required = objective["amount"]
    if kind == ITEM:
        # A source item can already be in the bags while its log slot stays at zero.
        # Match Player::CanRewardQuest -> GetItemCount without the personal bank.
        entry = objective["object"]
        carried = world.play.item_count(entry)
        carried += sum(qty for _, _, _, item, qty in world.play.equipped_inventory() if item == entry)
        raw = log_entry["counts"][index] if 0 <= index < len(log_entry["counts"]) else None
        return {"progress": min(carried, required) if required > 0 else carried,
                "progress_source": "inventory", "carried_count": carried, "quest_log_progress": raw,
                "complete": carried >= required if required > 0 else None}
    if kind == LEARN_SPELL:
        count = int(objective["object"] in world.play.known_spells)
        source, required = "spellbook", 1
    elif 0 <= index < len(log_entry["counts"]):
        count = log_entry["counts"][index]
        source = "quest_log"
        if kind == AREA_TRIGGER:
            # The live notification uses a state bit. The core can restore
            # the saved counter into a quest slot when a character logs in.
            count = int(bool(count or log_entry["state"] & (0x100 << index)))
            required = 1
    return {"progress": count, "progress_source": source,
            "complete": count >= required if count is not None and required > 0 else None}


def _raid_credit_risk(world, definition):
    # Quest::IsRaidQuest. Avoid guessing the instance size for 10/25-player raids.
    if "flags" not in definition or "category" not in definition:
        return False
    if definition["flags"] & 0x40 or definition["category"] in (62, 88, 89):
        return False
    if definition["category"] == 83 and definition.get("quest") in (30107, 30118, 32431, 32389):
        return False
    group = world.party.group
    return group is not None and group["raid"]


def quest_objectives(world, definition, log_entry, status):
    # KilledMonsterCredit and KilledPlayerCredit consult Quests.IgnoreRaid.
    # The client cannot see that setting, so leave the observed counters intact.
    warn = log_entry is not None and status == "incomplete" and _raid_credit_risk(world, definition)
    rows = []
    for objective in definition.get("objectives", ()):
        row = dict(objective, **objective_progress(world, objective, log_entry))
        if warn and row["type"] in (0, PLAYER_KILLS) and row["complete"] is False:
            row["credit_warning"] = "raid_group"
        rows.append(row)
    return rows


def snapshot(world, quest, definition):
    player = world.play
    active = player.quest_log().get(quest)
    return {
        "status": player.quest_status(quest),
        "objectives": [
            {"id": row["id"], "object": row["object"], "required": row["amount"],
             **objective_progress(world, row, active)}
            for row in definition["objectives"]
        ],
    }


def timer_snapshot(log_entry):
    # The realm sends an absolute Unix deadline, zero for untimed quests, or one on failure.
    deadline = log_entry.get("deadline_unix", 0) if log_entry else 0
    if deadline <= 1:
        return None
    return {"deadline_unix": deadline,
            "remaining_seconds": max(0, deadline - int(time.time())),
            "source": "quest_log"}


def decode_initial_setup(reader):
    has_date = not reader.read_bit()
    size = reader.read_bits(24)
    reader.read_u32()
    reader.read_u8()
    if has_date:
        reader.read_u32()
    if reader.remaining() != size + 1:
        raise ValueError("invalid quest completion bitmap size")
    bits = reader.read_string(size)
    reader.read_u8()  # realm expansion
    return bits


def _bit_is_set(bits, bit):
    if not bit or not 0 < bit <= len(bits) * 8:
        return None
    offset, index = divmod(bit - 1, 8)
    return bool(bits[offset] & (1 << index))


def wait_objective(world, args, options):
    usage = "usage: wait-quest QUEST_ID objective=ID [count=N] [timeout=SECONDS]"
    if len(args) != 1 or "objective" not in options or set(options) - {"count", "objective", "timeout"}:
        raise ValueError(usage)
    quest, key = int(args[0]), int(options["objective"])
    count = int(options["count"]) if "count" in options else None
    timeout = float(options.get("timeout", 60))
    if not (0 < quest <= 0xFFFFFFFF and 0 < key <= 0xFFFFFFFF and math.isfinite(timeout) and timeout > 0):
        raise ValueError(usage)
    definition = world.quest_discovery.quest(world, quest)
    if not definition or not definition.get("found"):
        raise ValueError("quest details unavailable")
    objective = next((row for row in definition["objectives"] if row["id"] == key), None)
    if objective is None:
        raise ValueError("choose an objective id from quest-journal for this quest")
    if count is not None:
        if objective["type"] not in (0, 1, 2, 3, PLAYER_KILLS) or not 1 <= count <= objective["amount"]:
            raise ValueError("count must be within the required amount of a countable objective")

    player = world.play
    result = {"quest": quest, "objective_id": key, "requested_count": count}

    def finished():
        status = player.quest_status(quest)
        active = player.quest_log().get(quest)
        result["quest_status"] = status
        if status == "failed" or not active:
            result["status"] = "failed" if status == "failed" else "not_in_log"
            return True
        observation = objective_progress(world, objective, active)
        result.setdefault("initial_progress", observation["progress"])
        result["objective"] = dict(objective, **observation)
        if count is None:
            reached = observation["complete"] is True
        else:
            reached = observation["progress"] is not None and observation["progress"] >= count
        if reached:
            result["status"] = "reached"
        return reached

    if not player._wait(finished, timeout):
        result["status"] = "timeout"
    emit_data(world, "quest_objective_wait", result)
    return result


def abandon(world, args, options):
    if len(args) != 1 or set(options) - {"timeout"}:
        raise ValueError("usage: abandon QUEST_ID [timeout=SECONDS]")
    quest = int(args[0])
    if not 0 < quest <= 0xFFFFFFFF:
        raise ValueError("quest ID is out of range")
    timeout = float(options.get("timeout", 8))
    if not math.isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be a positive number")

    player = world.play
    if player.me() is None:
        raise ValueError("player state has not arrived yet")
    active = player.quest_log().get(quest)
    result = {"quest": quest, "status": "not_in_log"}
    if active is not None:
        slot = active["slot"]
        world.send_packet(REMOVE_QUEST, struct.pack("<B", slot))
        removed = player._wait(lambda: player.me() is not None and quest not in player.quest_log(), timeout)
        result.update(slot=slot, status="abandoned" if removed else "unconfirmed")
    emit_data(world, "quest_abandon_result", result)
    return result


class QuestProgress:
    def __init__(self, catalog):
        self.catalog = catalog
        self.bits = None
        self.tracked_quest = None
        self.last_observation = None

    def receive(self, opcode, reader):
        if opcode == INITIAL_SETUP:
            self.bits = bytearray(decode_initial_setup(reader))
            return
        count = reader.read_bits(22) if opcode == CLEAR_BITS else 1
        if count * 4 != reader.remaining():
            raise ValueError("invalid quest completion change size")
        cleared = set()
        for _ in range(count):
            bit = reader.read_u32()
            if not bit or (self.bits is not None and bit > len(self.bits) * 8):
                continue
            if opcode != SET_BIT:
                cleared.add(bit)
            if self.bits is not None:
                offset, index = divmod(bit - 1, 8)
                if opcode == SET_BIT:
                    self.bits[offset] |= 1 << index
                else:
                    self.bits[offset] &= ~(1 << index)
        return cleared

    def clear_rewards(self, world, bits):
        quests_by_bit = {bit: [] for bit in sorted(bits)}
        try:
            mapping = self.catalog.quest_completion_bits
        except (OSError, ValueError, struct.error):
            mapping = {}
        for quest, bit in mapping.items():
            if bit in quests_by_bit:
                quests_by_bit[bit].append(quest)

        player = world.play
        invalidated = []
        for quests in quests_by_bit.values():
            for quest in quests:
                if quest in player.quest_rewarded or quest in player.quest_receipts:
                    invalidated.append(quest)
                player.quest_rewarded.discard(quest)
                player.quest_receipts.pop(quest, None)
        emit_data(world, "quest_completion_reset", {
            "entries": [{"completion_bit": bit, "quest_ids": sorted(quests)} for bit, quests in quests_by_bit.items()],
            "invalidated_receipts": sorted(invalidated),
        })

    def completed(self, quest):
        if self.bits is None:
            return None
        try:
            bit = self.catalog.quest_completion_bit(quest)
        except (OSError, ValueError, struct.error):
            return None
        return _bit_is_set(self.bits, bit)

    def _history_page(self, world, first, last, offset, limit, titles):
        result = {"status": "unavailable", "character_guid": str(world.char_guid),
                  "min_id": first, "max_id": last, "offset": offset, "limit": limit, "next_offset": None,
                  "total_entries": None, "unmapped_set_bits": None, "titles_requested": titles,
                  "titles_missing": None, "entries": []}
        if self.bits is None:
            world.play._wait(lambda: self.bits is not None, 2.0)
        if self.bits is None:
            return dict(result, reason="completion_bitmap_unavailable")
        try:
            mapping = self.catalog.quest_completion_bits
        except (OSError, ValueError, struct.error):
            return dict(result, reason="quest_v2_unavailable")

        bits = bytes(self.bits)
        by_bit = {}
        for quest, bit in mapping.items():
            if _bit_is_set(bits, bit):
                by_bit.setdefault(bit, []).append(quest)
        matching = []
        for bit, quests in by_bit.items():
            ids = sorted(quest for quest in quests if first <= quest <= last)
            if ids:
                matching.append((bit, len(quests), ids))
        matching.sort(key=lambda row: row[2][0])
        page = matching[offset:offset + limit]

        known_titles = {}
        if titles and page:
            discovery = world.quest_discovery
            quest_ids = [quest for _, _, ids in page for quest in ids]
            # A single completion bit can represent many faction or class variants.
            missing = [quest for quest in quest_ids if quest not in discovery.quests]
            discovery.prime_quests(world, missing[:HISTORY_MAX_PAGE])
            known_titles = {quest: discovery.quests.get(quest, {}).get("title") for quest in quest_ids}
        entries = [{"completion_bit": bit, "shared": count > 1, "mapped_quest_count": count,
                    "quests": [{"quest": quest, "title": known_titles.get(quest)} for quest in ids]}
                   for bit, count, ids in page]
        unmapped = sum(byte.bit_count() for byte in bits) - len(by_bit)
        next_offset = offset + limit if offset + limit < len(matching) else None
        return dict(result, status="partial" if unmapped else "ok", total_entries=len(matching),
                    unmapped_set_bits=unmapped, next_offset=next_offset, entries=entries,
                    titles_missing=sum(not title for title in known_titles.values()) if titles else None)

    def history(self, world, args, options):
        if (len(args) != len(options) or options.keys() - {"min-id", "max-id", "offset", "limit", "titles"}
                or any(not value.isdecimal() or len(value) > 10 for value in options.values())):
            raise ValueError(HISTORY_USAGE)
        first = int(options.get("min-id", 1))
        last = int(options.get("max-id", HISTORY_MAX_ID))
        offset = int(options.get("offset", 0))
        limit = int(options.get("limit", HISTORY_PAGE_SIZE))
        titles = options.get("titles", "1")
        if not (0 < first <= last <= HISTORY_MAX_ID and offset <= HISTORY_MAX_ID
                and 1 <= limit <= HISTORY_MAX_PAGE and titles in ("0", "1")):
            raise ValueError(HISTORY_USAGE)
        result = self._history_page(world, first, last, offset, limit, titles == "1")
        emit_data(world, "quest_history", result)
        return result

    def _entry(self, world, quest, active):
        player = world.play
        definition = world.quest_discovery.quests.get(quest, {})
        status = player.quest_status(quest)
        objectives = quest_objectives(world, definition, active, status)
        flags = definition.get("flags", 0)
        repeat_cycle = "daily" if flags & DAILY_QUEST else ("weekly" if flags & WEEKLY_QUEST else None)
        return {
            "quest": quest, "title": definition.get("title"), "status": status,
            "rewarded_bit": self.completed(quest), "repeat_cycle": repeat_cycle, "objectives": objectives,
            "slot": active["slot"] if active else None, "timer": timer_snapshot(active),
            "receipt": player.quest_receipts.get(quest),
        }

    def journal(self, world, args):
        if len(args) > 1:
            raise ValueError("usage: quest-journal [QUEST_ID]")
        player = world.play
        ids = [int(args[0])] if args else sorted(player.quest_log())
        if any(not 0 < quest <= 0xFFFFFFFF for quest in ids):
            raise ValueError("quest ID is out of range")
        world.quest_discovery.prime_quests(world, ids)
        log = player.quest_log()
        emit_data(world, "quest_journal", {"quests": [self._entry(world, quest, log.get(quest)) for quest in ids]})

    def _tracking_snapshot(self, world, quest):
        active = world.play.quest_log().get(quest)
        snapshot = self._entry(world, quest, active)
        definition = world.quest_discovery.quests.get(quest, {})
        timer = snapshot.pop("timer")
        snapshot["deadline_unix"] = timer["deadline_unix"] if timer else None
        snapshot["next_quest"] = definition.get("next_quest") or None
        if active:
            required = [row for row in snapshot["objectives"] if not row["flags"] & OPTIONAL_OBJECTIVE]
            snapshot["remaining_objectives"] = [row["id"] for row in required if row["complete"] is False]
            snapshot["unobserved_objectives"] = [row["id"] for row in required if row["complete"] is None]
        else:
            snapshot["remaining_objectives"] = []
            snapshot["unobserved_objectives"] = []
        return snapshot

    def track(self, world, args):
        if len(args) > 1:
            raise ValueError("usage: quest-track [QUEST_ID|off]")
        if args and args[0].lower() == "off":
            previous = self.tracked_quest
            self.tracked_quest = self.last_observation = None
            emit_data(world, "quest_track", {"status": "stopped", "quest": previous})
            return
        quest = self.tracked_quest
        if args:
            quest = int(args[0])
            if not 0 < quest <= 0xFFFFFFFF:
                raise ValueError("quest ID is out of range")
            definition = world.quest_discovery.quest(world, quest)
            if not definition:
                raise ValueError("quest details did not arrive from the realm")
            if not definition["found"]:
                raise ValueError("quest was not found on this realm")
        if quest is None:
            emit_data(world, "quest_track", {"status": "inactive", "quest": None})
            return
        self.last_observation = self._tracking_snapshot(world, quest)
        self.tracked_quest = quest
        emit_data(world, "quest_track", {"status": "tracking", "progress": self.last_observation})

    def observe_tracking(self, world):
        if self.tracked_quest is None:
            return
        current = self._tracking_snapshot(world, self.tracked_quest)
        previous = self.last_observation
        if current == previous:
            return
        self.last_observation = current
        before = {row["id"]: row for row in previous["objectives"]}
        changed = [row["id"] for row in current["objectives"] if row != before.get(row["id"])]
        emit_data(world, "quest_progress_changed", {
            "previous_status": previous["status"], "changed_objectives": changed, "progress": current,
        })
