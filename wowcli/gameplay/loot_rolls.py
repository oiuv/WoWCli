"""Track each active group loot roll and confirm the winner's item receipt."""

from collections import deque
import re
import time

from wowcli.gameplay import inventory
from wowcli.gameplay import loot_roll_packets as packets
from wowcli.session import emit_data


COMMANDS = {"loot-auto-pass", "loot-roll", "loot-rolls", "roll"}
_ACK_NUMBERS = {"pass": -1, "need": 0, "greed": -7, "disenchant": -8}
_RECEIPT_SECONDS = 6.0
_EXPIRED_RETENTION_SECONDS = 30.0


def _key(row):
    return row["loot_guid"], row["slot"]


class LootRolls:
    def __init__(self):
        self.active = {}
        self.recent = deque(maxlen=30)
        self.receipts = {}
        self.last_guid = 0
        self.pass_requested = None
        self.last_auto_pass = None
        self.early_passes = deque(maxlen=128)

    def _view(self, row, now):
        visible = {key: value for key, value in row.items() if key not in {"deadline", "visit_token", "group_guid"}}
        if "deadline" in row:
            visible["remaining_ms"] = max(0, int(1000 * (row["deadline"] - now)))
            if visible["status"] == "open" and now >= row["deadline"]:
                visible["status"] = "expired"
        return visible

    def _emit(self, world, event, row):
        emit_data(world, event, self._view(row, time.monotonic()))

    def _discard_expired(self, now):
        for key, roll in list(self.active.items()):
            if now >= roll["deadline"] + _EXPIRED_RETENTION_SECONDS:
                del self.active[key]
                roll.pop("deadline")
                roll["status"] = "expired"
                self.recent.append(roll)

    def _auto_pass(self, world, args):
        if len(args) > 1 or args and args[0] not in {"on", "off"}:
            raise ValueError("usage: loot-auto-pass [on|off]")
        if args:
            enabled = args[0] == "on"
            world.send_packet(packets.OPT_OUT, bytes([0x80 if enabled else 0]))
            self.pass_requested = enabled
            self.last_auto_pass = None
        emit_data(world, "loot_auto_pass", {"request_sent": bool(args), "requested": self.pass_requested,
                                            "last_auto_pass": self.last_auto_pass})

    def _observe_pass(self, world, info):
        # Group::SendLootRoll(..., 128, ROLL_PASS, ...) precedes START.
        # The passing player never gets a voting window for this slot.
        mine = info["player_guid"] == str(world.char_guid)
        observation = dict(info, is_self=mine)
        if mine:
            self.last_auto_pass = observation
        else:
            group_guid = (world.party.group or {}).get("guid")
            self.early_passes.append((time.monotonic(), group_guid, info))
        emit_data(world, "loot_auto_passed", observation)

    def _take_passes(self, roll, now):
        remaining = deque(maxlen=self.early_passes.maxlen)
        for when, group_guid, info in self.early_passes:
            if group_guid != roll["group_guid"] or now - when > 5.0:
                continue
            if _key(info) == _key(roll) and info["entry"] == roll["entry"]:
                roll["votes"][info["player_guid"]] = "pass"
            else:
                remaining.append((when, group_guid, info))
        self.early_passes = remaining

    def _start(self, world, info):
        now = time.monotonic()
        self._discard_expired(now)
        if info["map_id"] != world.map_id or _key(info) in self.active:
            return
        obj = world.play.objs.get(int(info["loot_guid"]))
        source_guid = info["loot_guid"] if obj is not None and obj.kind in {"unit", "go"} else None
        window = world.loot_state.windows.get(int(info["loot_guid"]))
        if window is not None:
            source_guid = str(window["source_guid"])
        group = world.party.group or {}
        name = inventory.describe_item(world, 0, info["entry"], info["count"])["name"]
        roll = dict(
            info, status="open", vote_status="unvoted", vote=None, votes={}, rolls={},
            source_guid=source_guid, name=name, group_guid=group.get("guid"),
            deadline=now + info["countdown_ms"] / 1000, visit_token=world.instance_progress.visit_token,
            allowed=[choice for i, choice in enumerate(packets.CHOICES) if info["vote_mask"] & (1 << i)],
        )
        self._take_passes(roll, now)
        self.active[_key(roll)] = roll
        self.last_guid = int(info["loot_guid"])
        world.emit("roll_start", item=info["entry"], slot=info["slot"], guid=self.last_guid, countdown=info["countdown_ms"])
        self._emit(world, "loot_roll_started", roll)

    def _update(self, world, info):
        world.emit("roll", item=info["entry"], slot=info["slot"], by=int(info["player_guid"]), choice=info["choice"],
                   number=info["number"], guid=int(info["loot_guid"]))
        if info["choice"] == "pass" and info["number"] == 128:
            self._observe_pass(world, info)
            return
        roll = self.active.get(_key(info))
        if roll is None or roll["entry"] != info["entry"]:
            return
        player, choice, number = info["player_guid"], info["choice"], info["number"]
        if choice in _ACK_NUMBERS and number == _ACK_NUMBERS[choice]:
            roll["votes"][player] = choice
            if player == str(world.char_guid):
                roll["vote"], roll["vote_status"] = choice, "confirmed"
                self._emit(world, "loot_roll_vote_confirmed", roll)
        elif 1 <= number <= 100:
            roll["rolls"][player] = number

    def _finish(self, world, info, status):
        roll = self.active.get(_key(info))
        if roll is None or ("entry" in info and roll["entry"] != info["entry"]):
            return
        del self.active[_key(info)]
        roll.pop("deadline")
        roll.update(info, status=status)
        self.recent.append(roll)
        if status == "won":
            roll["winner_is_self"] = roll["winner_guid"] == str(world.char_guid)
            if roll["winner_is_self"]:
                if roll["choice"] in {"need", "greed"}:
                    self._expect_receipt(world, roll)
                else:
                    roll["receipt"] = "materials_unconfirmed" if roll["choice"] == "disenchant" else "unconfirmed"
        self._emit(world, "loot_roll_result", roll)

    def _expect_receipt(self, world, roll):
        entry = roll["entry"]
        if entry not in self.receipts:
            self.receipts[entry] = (inventory.carried_counts(world.play)[entry], time.monotonic() + _RECEIPT_SECONDS, [])
        roll["receipt"] = "pending"
        self.receipts[entry][2].append(roll)

    def check_receipts(self, world):
        if not self.receipts:
            return
        counts = inventory.carried_counts(world.play)
        now = time.monotonic()
        for entry, (before, until, rolls) in list(self.receipts.items()):
            count = sum(row["count"] for row in rolls)
            if now >= until:
                del self.receipts[entry]
                for roll in rolls:
                    roll["receipt"] = "unconfirmed"
                    self._emit(world, "loot_roll_receipt", roll)
            elif counts[entry] - before == count:
                del self.receipts[entry]
                for roll in rolls:
                    self._received(world, roll)

    def _received(self, world, roll):
        roll["receipt"] = "received"
        if getattr(world, "instance_journal", None) is not None:
            record = {field: roll[field] for field in (
                "loot_guid", "slot", "entry", "count", "name", "source_guid", "choice", "number",
            )}
            world.instance_progress.observe_loot(
                world, roll["visit_token"], "items", [dict(record, status="taken", source="party_roll")],
            )
        self._emit(world, "loot_roll_receipt", roll)

    def leave_map(self):
        self.active.clear()
        self.early_passes.clear()
        self.last_guid = 0
        for _, _, rolls in self.receipts.values():
            for roll in rolls:
                roll["receipt"] = "unconfirmed"
        self.receipts.clear()

    def receive(self, world, opcode, reader):
        info = packets.DECODERS[opcode](reader)
        if reader.remaining():
            raise ValueError("Unexpected loot roll packet trailer.")
        if opcode == packets.START:
            self._start(world, info)
        elif opcode == packets.UPDATE:
            self._update(world, info)
        elif opcode == packets.WON:
            world.emit("roll_won", item=info["entry"], slot=info["slot"], winner=int(info["winner_guid"]),
                       choice=info["choice"], number=info["number"], guid=int(info["loot_guid"]))
            self._finish(world, info, "won")
        else:
            self._finish(world, info, "all_passed" if opcode == packets.ALL_PASSED else "closed")

    def _eligible(self, world, row, now):
        return (
            row["vote_status"] == "unvoted" and now < row["deadline"] and row["map_id"] == world.map_id
            and world.play.pending_worldport is None and row["group_guid"] is not None
            and row["group_guid"] == (world.party.group or {}).get("guid")
        )

    def execute(self, world, writer, verb, args):
        now = time.monotonic()
        self._discard_expired(now)
        if verb == "loot-auto-pass":
            self._auto_pass(world, args)
            return
        if verb == "loot-rolls":
            if args:
                raise ValueError("Usage: loot-rolls")
            self.check_receipts(world)
            emit_data(world, "loot_rolls", {
                "active": [self._view(row, now) for row in self.active.values()],
                "recent": [self._view(row, now) for row in reversed(self.recent)],
            })
            return

        if len(args) not in (1, 3) or args[0].lower() not in packets.CHOICES:
            raise ValueError("Usage: loot-roll pass|need|greed|disenchant [LOOT_GUID SLOT]")
        choice = args[0].lower()
        if len(args) == 3:
            if not re.fullmatch(r"[0-9]{1,20}", args[1]) or not re.fullmatch(r"[0-9]{1,3}", args[2]):
                raise ValueError("Use the loot GUID and slot from loot-rolls.")
            row = self.active.get((str(int(args[1])), int(args[2])))
            candidates = [row] if row is not None else []
        else:
            candidates = [row for row in self.active.values() if self._eligible(world, row, now)]
        if len(candidates) != 1:
            emit_data(world, "loot_roll_vote", {
                "status": "ambiguous" if candidates else "no_pending_roll", "choice": choice,
                "candidates": [{"loot_guid": row["loot_guid"], "slot": row["slot"], "entry": row["entry"]} for row in candidates],
            })
            return
        roll = candidates[0]
        if not self._eligible(world, roll, now):
            emit_data(world, "loot_roll_vote", dict(self._view(roll, now), status="not_pending", requested_choice=choice))
            return
        if choice not in roll["allowed"]:
            emit_data(world, "loot_roll_vote", dict(self._view(roll, now), status="choice_unavailable", requested_choice=choice))
            return

        roll["vote"], roll["vote_status"] = choice, "submitted"
        guid = int(roll["loot_guid"])
        world.send_packet(packets.VOTE, packets.encode_vote(writer, guid, roll["slot"], choice))
        world.emit("roll_sent", choice=choice, item=roll["entry"])
        world.play._wait(lambda: roll["vote_status"] == "confirmed" or roll["status"] != "open", 2)
        emit_data(world, "loot_roll_vote", dict(
            self._view(roll, time.monotonic()),
            status="confirmed" if roll["vote_status"] == "confirmed" else "unconfirmed", requested_choice=choice,
        ))
