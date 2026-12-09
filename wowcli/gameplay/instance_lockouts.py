"""Saved-instance progress, lock warnings and manual resets in build 18414."""

import struct
import time

from wowcli.packet import PacketGuid
from wowcli.session import emit_data


REQUEST, REPLY = 0x0A87, 0x16BF
WARNING, RESPOND = 0x00A7, 0x12C0
RESET, RESET_DONE, RESET_FAILED, RESET_OCCUPIED = 0x0C69, 0x160F, 0x0026, 0x10AE
RESET_REPLIES = {RESET_DONE, RESET_FAILED, RESET_OCCUPIED}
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
        rows.append({"instance_guid": str(guid.value()), "map_id": map_id, "difficulty_id": difficulty_id,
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


def _completed(catalog, map_id, difficulty_id, mask):
    if not mask:
        return None
    try:
        names = catalog.dungeon_encounter_names(map_id, difficulty_id)
    except (OSError, ValueError, struct.error):
        names = {}
    rows = []
    for index in range(32):
        if mask & (1 << index):
            entry, name = names.get(index, (None, None))
            rows.append({"index": index, "encounter_id": entry, "name": name})
    return rows


def _describe(catalog, row):
    map_id, difficulty_id = row["map_id"], row["difficulty_id"]
    return dict(row, map_name=_record(catalog, "map", map_id).get("name"),
                difficulty_name=_record(catalog, "difficulty", difficulty_id).get("name"),
                completed_encounters=_completed(catalog, map_id, difficulty_id, row["encounter_mask"]))


class InstanceLockouts:
    def __init__(self):
        self.rows = None
        self.reset_results = None
        self.leave_map()

    def leave_map(self):
        self.warning = None
        self.deadline = None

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
                        "completed_encounters": _completed(catalog, world.map_id, difficulty, mask)}
        self.deadline = time.monotonic() + limit / 1000
        emit_data(world, "instance_lock_warning", self._warning_snapshot(world))

    def _warning_snapshot(self, world):
        if self.warning is None or self.warning["map_id"] != world.map_id:
            return {"status": "no_pending_warning"}
        remaining = max(0, int((self.deadline - time.monotonic()) * 1000))
        return dict(self.warning, remaining_ms=remaining, status="pending" if remaining else "expired")

    def _request(self, world):
        self.rows = None
        world.send_packet(REQUEST, b"")
        world.play._wait(lambda: self.rows is not None, 5)
        return self.rows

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

        self.leave_map()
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
        if len(args) > 1 or (args and not args[0].isdecimal()):
            raise ValueError("usage: instance-lockouts [MAP_ID]")
        map_id = int(args[0]) if args else None
        rows = self._request(world)
        lockouts = None if rows is None else [
            _describe(world.client_catalog, row) for row in rows if map_id is None or row["map_id"] == map_id
        ]
        emit_data(world, "instance_lockouts", {"status": "confirmed" if rows is not None else "unconfirmed",
                                              "map_id": map_id, "lockouts": lockouts})

    def execute_warning(self, world, verb, args):
        if verb == "instance-lock-warning":
            if args:
                raise ValueError("usage: instance-lock-warning")
            emit_data(world, "instance_lock_warning", self._warning_snapshot(world))
        else:
            if len(args) != 2 or args[0] not in {"accept", "decline"} or args[1] != "confirm=1":
                raise ValueError("usage: instance-lock-response accept|decline confirm=1")
            emit_data(world, "instance_lock_response", self._respond(world, args[0] == "accept"))
