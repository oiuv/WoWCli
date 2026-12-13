"""Per-character battleground and arena queue slots."""

import struct
import time

from wowcli.gameplay import battleground_packets as packets
from wowcli.session import emit_data


REPLIES = set(packets.DECODERS) | {packets.LIST}
COMMANDS = {"bg-list", "bg-info", "bg-queues", "bg-accept", "bg-queue-leave"}
LEGACY_EVENTS = {"queued": "bg_queued", "confirm": "bg_need_confirmation", "active": "bg_active",
                 "cleared": "bg_cleared", "failed": "bg_failed"}


def _view(record):
    received, row = record
    age = max(0, int((time.monotonic() - received) * 1000))
    result = dict(row, age_ms=age)
    if "invite_remaining_ms" in row:
        result["invite_remaining_ms"] = max(0, row["invite_remaining_ms"] - age)
    return result


def _list(world, args):
    try:
        entries = world.client_catalog.battlegrounds()
    except (OSError, ValueError, struct.error):
        return {"status": "data_unavailable", "source": "BattlemasterList.dbc", "entries": []}

    query = " ".join(args).strip().strip('"').casefold()
    level = world.play.player_level()
    rows = []
    for item in entries:
        if query.isdecimal():
            if item["id"] != int(query):
                continue
        elif query not in item["name"].casefold():
            continue
        in_range = None
        if level and item["max_level"]:
            in_range = item["min_level"] <= level <= item["max_level"]
        rows.append(dict(item, level_in_range=in_range))
    return {"status": "local", "character_level": level, "entries": rows}


def _name(world, battleground_id):
    try:
        return (world.client_catalog.lookup("battleground", battleground_id) or {}).get("name")
    except (OSError, ValueError, struct.error):
        return None


class Queues:
    def __init__(self):
        self.entries = {}
        self.reports = {}
        self.failure = None
        self.listing = None

    def receive(self, world, opcode, reader):
        if opcode == packets.LIST:
            self.listing = packets.decode_list(reader)
            return
        row = packets.decode(opcode, reader)
        status, slot = row["status"], row["slot"]
        if "battleground_id" in row:
            row["name"] = _name(world, row["battleground_id"])
        record = time.monotonic(), row
        if status == "failed":
            # Rejections can reference another party member and an arbitrary
            # slot. A third queue, for instance, is rejected with slot 0.
            self.failure = record
        else:
            if row["player_guid"] != str(world.char_guid):
                return
            self.reports[slot] = record
            if status == "cleared":
                self.entries.pop(slot, None)
            else:
                self.entries[slot] = record
            # Keep the single-slot runner working, prioritising an invitation.
            invited = [key for key, (_, entry) in self.entries.items() if entry["status"] == "confirm"]
            fallback = slot if slot in self.entries else next(iter(self.entries), None)
            world.bg_slot = invited[0] if invited else fallback

        world.events.append((LEGACY_EVENTS[status], row.get("reason_id", slot)))
        world.emit("bg", status="none" if status in ("cleared", "failed") else status,
                   slot=slot, map=world.map_id, outcome=status)
        emit_data(world, "bg_queue_update", row)

    def info(self, world, args):
        if not " ".join(args).strip().strip('"'):
            raise ValueError("usage: bg-info NAME_OR_ID")
        result = _list(world, args)
        if result["status"] != "local":
            return result
        matches = result["entries"]
        if not matches:
            return {"status": "not_found"}
        if len(matches) > 1:
            return {"status": "choose_battleground", "entries": matches}
        entry = matches[0]
        if entry["category"] != "battleground" or not entry["max_level"]:
            return {"status": "not_battleground_queue", "entry": entry}

        battleground_id = entry["id"]
        self.listing = None
        world.send_packet(packets.LIST_REQUEST, struct.pack("<I", battleground_id))
        if not world.play._wait(lambda: self.listing and self.listing["battleground_id"] == battleground_id
                                and self.listing["from_pvp_ui"], 4.0):
            return {"status": "unconfirmed", "entry": entry}
        return dict(self.listing, status="received", entry=entry)

    def snapshot(self, world, refresh):
        status = "observed"
        updated = set()
        if refresh:
            expected = set(self.entries)
            previous = dict(self.reports)

            def replies():
                return {slot for slot, record in self.reports.items() if previous.get(slot) is not record}

            world.send_packet(packets.REQUEST_STATUS, b"")
            # There is one reply per occupied slot and no end-of-list packet.
            # A silent refresh cannot clear a previous observation.
            world.play._wait(lambda: expected <= replies() if expected else bool(replies()), 2.0)
            if not expected and replies():
                world.pump(0.2)
            updated = replies()
            status = "unconfirmed" if not updated else "refreshed" if expected <= updated else "partial"
        return {"status": status, "refreshed_slots": sorted(updated),
                "queues": [_view(self.entries[slot]) for slot in sorted(self.entries)],
                "last_failure": _view(self.failure) if self.failure else None}

    def action(self, world, verb, args):
        if len(args) > 1 or (args and args[0] not in ("0", "1")):
            raise ValueError(f"usage: {verb} [0|1]")
        requested = int(args[0]) if args else None
        accepting = verb == "bg-accept"
        allowed = ("confirm",) if accepting else ("queued", "confirm")

        def choices():
            return [slot for slot, (_, row) in self.entries.items()
                    if row["status"] in allowed and requested in (None, slot)]

        # Let an immediately preceding join reach the queue before selecting.
        world.play._wait(lambda: bool(choices()), 1.5)
        candidates = choices()
        result = {"command": verb, "slot": requested, "request_sent": False}
        if not candidates:
            return dict(result, status="no_invitation" if accepting else "not_queued")
        if len(candidates) > 1:
            return dict(result, status="choose_slot", slots=sorted(candidates))
        slot = candidates[0]
        entry = _view(self.entries[slot])
        result.update(slot=slot, battleground_id=entry["battleground_id"])
        if accepting and entry["invite_remaining_ms"] == 0:
            return dict(result, status="expired")
        previous_failure = self.failure
        if accepting:
            world.accept_bg(slot=slot)
        else:
            world.bg_queue_leave(slot=slot)
        result["request_sent"] = True

        def outcome():
            current = self.entries.get(slot)
            if not current:
                return "cleared" if accepting else "left"
            row = current[1]
            if row["battleground_id"] != entry["battleground_id"] or row["join_time_ms"] != entry["join_time_ms"]:
                return "slot_changed"
            if row["status"] == "active" and accepting:
                return "entered"
            if self.failure is not previous_failure and self.failure[1]["battleground_id"] == entry["battleground_id"]:
                return "failed"
            return None

        world.play._wait(outcome, 4.0)
        return dict(result, status=outcome() or "unconfirmed")

    def execute(self, world, verb, args):
        if verb == "bg-list":
            emit_data(world, "bg_list", _list(world, args))
        elif verb == "bg-info":
            emit_data(world, "bg_info", self.info(world, args))
        elif verb == "bg-queues":
            if args and args != ["refresh"]:
                raise ValueError("usage: bg-queues [refresh]")
            emit_data(world, "bg_queues", self.snapshot(world, bool(args)))
        else:
            emit_data(world, "bg_queue_result", self.action(world, verb, args))
