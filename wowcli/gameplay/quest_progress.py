"""Quest log observations and persistent quest completion bits."""

import math
import struct
import time

from wowcli.session import emit_data


INITIAL_SETUP = 0x0A8B
SET_BIT, CLEAR_BIT, CLEAR_BITS = 0x0354, 0x03EC, 0x0364
REPLIES = {INITIAL_SETUP, SET_BIT, CLEAR_BIT, CLEAR_BITS}
REMOVE_QUEST = 0x0779
AREA_TRIGGER, LEARN_SPELL = 10, 5
LIVE_REQUIREMENTS = {4, 6, 7, 8}  # Currency, reputation and money have their own state.


def objective_progress(objective, log_entry, known_spells):
    if log_entry is None:
        return {"progress": None, "progress_source": None, "complete": None}
    kind, index = objective["type"], objective["storage"]
    count = None
    source = None
    required = objective["amount"]
    if kind == LEARN_SPELL:
        count = int(objective["object"] in known_spells)
        source, required = "spellbook", 1
    elif kind not in LIVE_REQUIREMENTS and 0 <= index < len(log_entry["counts"]):
        count = log_entry["counts"][index]
        source = "quest_log"
        if kind == AREA_TRIGGER:
            # The live notification uses a state bit. The core can restore
            # the saved counter into a quest slot when a character logs in.
            count = int(bool(count or log_entry["state"] & (0x100 << index)))
            required = 1
    return {"progress": count, "progress_source": source,
            "complete": count >= required if count is not None and required > 0 else None}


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

    def receive(self, opcode, reader):
        if opcode == INITIAL_SETUP:
            self.bits = bytearray(decode_initial_setup(reader))
            return
        count = reader.read_bits(22) if opcode == CLEAR_BITS else 1
        if count * 4 != reader.remaining():
            raise ValueError("invalid quest completion change size")
        for _ in range(count):
            bit = reader.read_u32()
            if self.bits is None or not 0 < bit <= len(self.bits) * 8:
                continue
            offset, index = divmod(bit - 1, 8)
            if opcode == SET_BIT:
                self.bits[offset] |= 1 << index
            else:
                self.bits[offset] &= ~(1 << index)

    def completed(self, quest):
        if self.bits is None:
            return None
        try:
            bit = self.catalog.quest_completion_bit(quest)
        except (OSError, ValueError, struct.error):
            return None
        if not bit or bit > len(self.bits) * 8:
            return None
        offset, index = divmod(bit - 1, 8)
        return bool(self.bits[offset] & (1 << index))

    def journal(self, world, args):
        if len(args) > 1:
            raise ValueError("usage: quest-journal [QUEST_ID]")
        player = world.play
        ids = [int(args[0])] if args else sorted(player.quest_log())
        if any(not 0 < quest <= 0xFFFFFFFF for quest in ids):
            raise ValueError("quest ID is out of range")
        discovery = world.quest_discovery
        discovery.prime_quests(world, ids)
        log = player.quest_log()
        entries = []
        for quest in ids:
            definition = discovery.quests.get(quest, {})
            active = log.get(quest)
            objectives = [dict(row, **objective_progress(row, active, player.known_spells))
                          for row in definition.get("objectives", ())]
            entry = {"quest": quest, "title": definition.get("title"), "status": player.quest_status(quest),
                     "rewarded_bit": self.completed(quest), "objectives": objectives,
                     "slot": active["slot"] if active else None, "timer": timer_snapshot(active),
                     "receipt": player.quest_receipts.get(quest)}
            entries.append(entry)
        emit_data(world, "quest_journal", {"quests": entries})
