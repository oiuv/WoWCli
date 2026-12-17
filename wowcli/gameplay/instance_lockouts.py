"""Saved-instance progress, lock warnings and manual resets in build 18414."""

import math
import struct
import time

from wowcli.gameplay import calendar_packets
from wowcli.gameplay.instance_activity import describe_encounter_mask
from wowcli.packet import PacketGuid
from wowcli.session import emit_data


COMMANDS = {"instance-lockouts", "instance-reset", "instance-reset-time", "instance-lock-warning",
            "instance-lock-response", "instance-exit-warning"}
REQUEST, REPLY = 0x0A87, 0x16BF
RESET_SCHEDULE = 0x0CAF
SAVE_CREATED, OWNERSHIP, SAVED_MAP = 0x1EAE, 0x10E0, 0x189B
SAVE_NOTICES = {SAVE_CREATED, OWNERSHIP, SAVED_MAP}
RESET_MESSAGES = {1: "hours", 2: "minutes", 3: "soon", 4: "welcome"}
WARNING, RESPOND = 0x00A7, 0x12C0
EXIT_WARNING = 0x0D82
RESET, RESET_DONE, RESET_FAILED, RESET_OCCUPIED = 0x0C69, 0x160F, 0x0026, 0x10AE
RESET_REPLIES = {RESET_DONE, RESET_FAILED, RESET_OCCUPIED}
REPLIES = {REPLY, WARNING, EXIT_WARNING, RESET_SCHEDULE, *RESET_REPLIES, *SAVE_NOTICES, *calendar_packets.LOCKOUT_CHANGES}
RESET_REASONS = {0: "players_inside", 1: "players_offline", 2: "players_entering"}


def decode_reply(reader):
    count = reader.read_bits(20)
    if count * 16 > reader.remaining():
        raise ValueError("invalid instance lockout count")

    headers = []
    for _ in range(count):
        guid = PacketGuid()
        guid.masks(reader, (1, 2, 6))
        extended = bool(reader.read_bit())
        guid.masks(reader, (0, 5, 4))
        expired = not reader.read_bit()
        guid.masks(reader, (7, 3))
        headers.append((guid, extended, expired))

    rows = []
    for guid, extended, expired in headers:
        guid.seqs(reader, (7, 6, 4, 2, 0))
        # The realm writes reset time minus now, which may already be negative.
        reset_seconds = max(0, reader.read_i32())
        encounter_mask = reader.read_u32()
        guid.seqs(reader, (1,))
        map_id, difficulty_id = reader.read_u32(), reader.read_u32()
        guid.seqs(reader, (3, 5))
        # Player::SendRaidInfo adds HighGuid::Instance to the uint32 calendar ID.
        rows.append({"instance_guid": str(guid.value()), "instance_id": guid.value() & 0xFFFFFFFF,
                     "map_id": map_id, "difficulty_id": difficulty_id,
                     "reset_seconds": reset_seconds, "encounter_mask": encounter_mask,
                     "extended": extended, "expired": expired})
    if reader.remaining():
        raise ValueError("unexpected instance lockout trailer")
    return rows


def _record(catalog, kind, record_id):
    try:
        return catalog.lookup(kind, record_id) or {}
    except (OSError, ValueError, struct.error):
        return {}


def _describe(catalog, row):
    map_id, difficulty_id = row["map_id"], row["difficulty_id"]
    return dict(row, map_name=_record(catalog, "map", map_id).get("name"),
                difficulty_name=_record(catalog, "difficulty", difficulty_id).get("name"),
                completed_encounters=describe_encounter_mask(catalog, map_id, difficulty_id, row["encounter_mask"]) or None)


class InstanceLockouts:
    def __init__(self):
        self.rows = None
        self.reset_results = None
        self.last_created = None
        self.last_calendar_change = None
        self.leave_map()

    def leave_map(self):
        self.ownership = None
        self.warning = None
        self.deadline = None
        self.exit_warning = None
        self.reset_schedule = None

    def handle_packet(self, world, opcode, reader):
        if opcode == REPLY:
            self.receive(reader)
        elif opcode == WARNING:
            self.receive_warning(world, reader)
        elif opcode == EXIT_WARNING:
            self._receive_exit(world, reader)
        elif opcode in calendar_packets.LOCKOUT_CHANGES:
            self.last_calendar_change = calendar_packets.decode_lockout_change(opcode, reader)
            emit_data(world, "calendar_lockout_change", self.last_calendar_change)
        elif opcode in SAVE_NOTICES:
            self._receive_save_notice(world, opcode, reader)
        elif opcode == RESET_SCHEDULE:
            self._receive_schedule(world, reader)
        elif opcode in RESET_REPLIES:
            self.receive_reset(world, opcode, reader)

    def _receive_save_notice(self, world, opcode, reader):
        # Player::BindToInstance and InstanceMap::PermBindAllPlayers send
        # one flag. Only a fresh lockout query identifies the save itself.
        if opcode == SAVE_CREATED:
            flag = bool(reader.read_bit())
            if reader.remaining():
                raise ValueError("unexpected instance save notice trailer")
            row = {"observed_map_id": world.map_id, "flag": flag}
            self.last_created = row, time.monotonic()
            emit_data(world, "instance_save_created", row)
            return

        # Player::SendSavedInstances starts a new list at each far transfer.
        # It sends one map ID per permanent bind, without a count or terminator.
        value = reader.read_u32()
        if reader.remaining():
            raise ValueError("unexpected instance ownership trailer")
        if opcode == OWNERSHIP:
            if value not in (0, 1):
                raise ValueError("invalid instance ownership flag")
            self.ownership = {"has_saves": bool(value), "reported_map_ids": []}
            emit_data(world, "instance_ownership", self.ownership)
        elif self.ownership and self.ownership["has_saves"]:
            self.ownership["reported_map_ids"].append(value)
            emit_data(world, "instance_saved_map", {"map_id": value})

    def _save_snapshot(self):
        created = None
        if self.last_created is not None:
            row, received = self.last_created
            created = dict(row, age_ms=int((time.monotonic() - received) * 1000))
        return {"last_created": created, "on_transfer": self.ownership,
                "last_calendar_change": self.last_calendar_change}

    def _receive_schedule(self, world, reader):
        # SendInstanceResetWarning always writes both flag bits, even for
        # an unsaved visitor. Personal lockouts come from a separate reply.
        locked, extended = bool(reader.read_bit()), bool(reader.read_bit())
        map_id, kind = reader.read_u32(), reader.read_u8()
        seconds, difficulty = reader.read_u32(), reader.read_u32()
        if reader.remaining():
            raise ValueError("unexpected instance schedule trailer")
        if map_id != world.map_id:
            return
        catalog = world.client_catalog
        record = {"map_id": map_id, "map_name": _record(catalog, "map", map_id).get("name"),
                  "difficulty_id": difficulty, "difficulty_name": _record(catalog, "difficulty", difficulty).get("name"),
                  "message": RESET_MESSAGES.get(kind, "unknown"), "message_code": kind,
                  "reported_seconds": seconds, "reported_locked": locked, "reported_extended": extended}
        self.reset_schedule = (record, time.monotonic() + seconds)
        emit_data(world, "instance_reset_time", self._schedule_snapshot(world))

    def _schedule_snapshot(self, world):
        if self.reset_schedule is None or self.reset_schedule[0]["map_id"] != world.map_id:
            return {"status": "unobserved", "map_id": world.map_id}
        record, deadline = self.reset_schedule
        remaining = max(0, math.ceil(deadline - time.monotonic()))
        return dict(record, status="scheduled" if remaining else "elapsed", estimated_remaining_seconds=remaining)

    def _receive_exit(self, world, reader):
        # Player::UpdateHomebindTime sends a duration and a show/hide flag.
        limit, show = reader.read_u32(), reader.read_u32()
        if reader.remaining() or show != int(limit > 0):
            raise ValueError("invalid instance exit warning")
        self.exit_warning = (world.map_id, limit, time.monotonic() + limit / 1000)
        emit_data(world, "instance_exit_warning", self._exit_snapshot(world))

    def _exit_snapshot(self, world):
        if self.exit_warning is None or self.exit_warning[0] != world.map_id:
            return {"status": "unobserved", "map_id": world.map_id}
        map_id, limit, deadline = self.exit_warning
        remaining = max(0, int((deadline - time.monotonic()) * 1000))
        status = "cleared" if not limit else "active" if remaining else "elapsed"
        return {"status": status, "map_id": map_id, "time_limit_ms": limit,
                "estimated_remaining_ms": remaining}

    def receive(self, reader):
        self.rows = decode_reply(reader)

    def receive_warning(self, world, reader):
        limit, mask = reader.read_u32(), reader.read_u32()
        flags = [reader.read_u8(), reader.read_u8()]
        if reader.remaining():
            raise ValueError("unexpected instance lock warning trailer")
        catalog = world.client_catalog
        map_info = _record(catalog, "map", world.map_id)
        group = world.party.group or {}
        mode_fields = {1: "dungeon_difficulty", 2: "raid_difficulty"}
        difficulty = group.get(mode_fields.get(map_info.get("instance_type")))
        self.warning = {"map_id": world.map_id, "map_name": map_info.get("name"), "difficulty_id": difficulty,
                        "encounter_mask": mask, "time_limit_ms": limit, "flags": flags,
                        "completed_encounters": describe_encounter_mask(catalog, world.map_id, difficulty, mask) or None}
        self.deadline = time.monotonic() + limit / 1000
        emit_data(world, "instance_lock_warning", self._warning_snapshot(world))

    def _warning_snapshot(self, world):
        if self.warning is None or self.warning["map_id"] != world.map_id:
            return {"status": "no_pending_warning"}
        remaining = max(0, int((self.deadline - time.monotonic()) * 1000))
        return dict(self.warning, remaining_ms=remaining, status="pending" if remaining else "expired")

    def _request(self, world, timeout=5):
        self.rows = None
        world.send_packet(REQUEST, b"")
        world.play._wait(lambda: self.rows is not None, timeout)
        return self.rows

    def current_progress(self, world, difficulty_id, *, timeout=5):
        """Read the active instance's authoritative encounter mask when available."""
        if difficulty_id is None:
            return {"status": "difficulty_unconfirmed"}
        if (world.party.group or {}).get("lfg"):
            return {"status": "finder_lockout_unavailable"}

        map_id = world.map_id
        warning = self._warning_snapshot(world)
        if warning["status"] == "pending" and warning["difficulty_id"] in (None, difficulty_id):
            mask = warning["encounter_mask"]
            return {"status": "confirmed", "source": "instance_lock_warning", "encounter_mask": mask,
                    "completed_encounters": describe_encounter_mask(world.client_catalog, map_id, difficulty_id, mask)}

        rows = self._request(world, timeout)
        if rows is None:
            return {"status": "lockouts_unconfirmed"}
        # The realm only admits a permanently bound character to that save
        # at the current map and difficulty, except in Finder instances.
        matching = [row for row in rows if row["map_id"] == map_id and row["difficulty_id"] == difficulty_id
                    and not row["expired"] and row["reset_seconds"] > 0]
        if len(matching) != 1:
            return {"status": "ambiguous_lockout" if matching else "no_matching_lockout"}
        row = matching[0]
        mask = row["encounter_mask"]
        return {"status": "confirmed", "source": "instance_lockout", "instance_guid": row["instance_guid"],
                "encounter_mask": mask,
                "completed_encounters": describe_encounter_mask(world.client_catalog, map_id, difficulty_id, mask)}

    def _respond(self, world, accept):
        pending = self._warning_snapshot(world)
        result = {"choice": "accept" if accept else "decline", "warning": pending}
        if pending["status"] != "pending":
            return dict(result, status=pending["status"])

        warning = self.warning
        before = self._request(world) if accept else None
        if accept and before is None:
            return dict(result, status="lockouts_unconfirmed")
        if self.warning is not warning or self._warning_snapshot(world)["status"] != "pending":
            return dict(result, status="no_pending_warning")

        # Answering a bind warning does not end this visit.
        self.warning = self.deadline = None
        world.send_packet(RESPOND, bytes([0x80 if accept else 0]))
        if accept:
            previous = {row["instance_guid"] for row in before}
            observed = self._request(world)
            added = next((row for row in observed or () if row["map_id"] == pending["map_id"]
                          and row["instance_guid"] not in previous), None)
            return dict(result, status="accepted" if added else "unconfirmed",
                        lockout=_describe(world.client_catalog, added) if added else None)

        def departed():
            return world.map_id != pending["map_id"] and world.play.pending_worldport is None

        world.play._wait(departed, 12)
        return dict(result, status="declined" if departed() else "unconfirmed", current_map_id=world.map_id)

    def receive_reset(self, world, opcode, reader):
        failure = opcode != RESET_DONE
        reason = reader.read_bits(2) if opcode == RESET_FAILED else None
        map_id = world.map_id if opcode == RESET_OCCUPIED else reader.read_u32()
        if reader.remaining():
            raise ValueError("unexpected instance reset trailer")
        row = {"map_id": map_id, "map_name": _record(world.client_catalog, "map", map_id).get("name"),
               "status": "failed" if failure else "reset"}
        if failure:
            row["reason_code"] = reason
            row["reason"] = "players_inside" if opcode == RESET_OCCUPIED else RESET_REASONS.get(reason, "unknown")
        if self.reset_results is not None:
            self.reset_results[map_id] = row
        emit_data(world, "instance_reset_notice", row)

    def execute_reset(self, world, args):
        if args != ["confirm=1"]:
            raise ValueError("usage: instance-reset confirm=1")
        group = world.party.group
        if group and group["leader_guid"] != str(world.char_guid):
            emit_data(world, "instance_reset_result", {"status": "not_leader", "results": []})
            return

        self.reset_results = {}
        try:
            world.send_packet(RESET, b"")
            # Both requests use the realm's world-session queue. The read reply
            # follows the reset notices, including when the reset produced none.
            replied = self._request(world) is not None
            rows = list(self.reset_results.values())
        finally:
            self.reset_results = None
        emit_data(world, "instance_reset_result", {
            "status": "confirmed" if replied and rows else "unconfirmed", "results": rows,
        })

    def execute(self, world, args):
        if args == ["notices"]:
            emit_data(world, "instance_save_notices", self._save_snapshot())
            return
        if len(args) > 1 or (args and not args[0].isdecimal()):
            raise ValueError("usage: instance-lockouts [MAP_ID|notices]")
        map_id = int(args[0]) if args else None
        emit_data(world, "instance_lockouts", self.query(world, map_id))

    def query(self, world, map_id):
        rows = self._request(world)
        lockouts = None if rows is None else [
            _describe(world.client_catalog, row) for row in rows if map_id is None or row["map_id"] == map_id
        ]
        return {"status": "confirmed" if rows is not None else "unconfirmed", "map_id": map_id, "lockouts": lockouts}

    def command(self, world, verb, args):
        if verb == "instance-lockouts":
            self.execute(world, args)
        elif verb == "instance-reset":
            self.execute_reset(world, args)
        elif verb == "instance-reset-time":
            if args:
                raise ValueError("usage: instance-reset-time")
            emit_data(world, "instance_reset_time", self._schedule_snapshot(world))
        else:
            self.execute_warning(world, verb, args)

    def execute_warning(self, world, verb, args):
        if verb in {"instance-lock-warning", "instance-exit-warning"}:
            if args:
                raise ValueError(f"usage: {verb}")
            if verb == "instance-exit-warning":
                emit_data(world, "instance_exit_warning", self._exit_snapshot(world))
            else:
                emit_data(world, "instance_lock_warning", self._warning_snapshot(world))
        else:
            if len(args) != 2 or args[0] not in {"accept", "decline"} or args[1] != "confirm=1":
                raise ValueError("usage: instance-lock-response accept|decline confirm=1")
            emit_data(world, "instance_lock_response", self._respond(world, args[0] == "accept"))
