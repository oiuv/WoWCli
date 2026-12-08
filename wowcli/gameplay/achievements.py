"""Observe completed achievements and the separate character and account progress."""

import struct

from wowcli.gameplay import achievement_packets as packets
from wowcli.session import emit_data


PLAYER_SNAPSHOT, ACCOUNT_SNAPSHOT = 0x180A, 0x0A9E
PLAYER_PROGRESS, ACCOUNT_PROGRESS = 0x0E9B, 0x189E
EARNED, ACHIEVEMENT_DELETED, CRITERIA_DELETED = 0x080B, 0x1A2F, 0x1C33
REPLIES = {PLAYER_SNAPSHOT, ACCOUNT_SNAPSHOT, PLAYER_PROGRESS, ACCOUNT_PROGRESS,
           EARNED, ACHIEVEMENT_DELETED, CRITERIA_DELETED}
COMMANDS = {"achievements", "achievement-info", "achievement-progress"}


def _lookup(world, achievement_id):
    try:
        return world.client_catalog.lookup("achievement", achievement_id)
    except (OSError, ValueError, struct.error):
        return None


class Achievements:
    def __init__(self):
        self.completed = {}
        self.progress = {"character": {}, "account": {}}
        self.player_loaded = False
        self.account_loaded = False

    def receive(self, world, opcode, reader):
        if opcode == PLAYER_SNAPSHOT:
            completed, progress = packets.player_snapshot(reader)
            self.completed = {row["achievement_id"]: row for row in completed}
            self.progress["character"] = {row["criterion_id"]: row for row in progress}
            self.player_loaded = True
        elif opcode == ACCOUNT_SNAPSHOT:
            rows = packets.account_snapshot(reader)
            self.progress["account"] = {row["criterion_id"]: row for row in rows}
            self.account_loaded = True
        elif opcode == EARNED:
            actor, row = packets.earned(reader)
            if actor == world.char_guid and row["achievement_id"] not in self.completed:
                self.completed[row["achievement_id"]] = row
                emit_data(world, "achievement_earned", dict(row, name=(_lookup(world, row["achievement_id"]) or {}).get("name")))
        elif opcode == ACHIEVEMENT_DELETED:
            self.completed.pop(reader.read_u32(), None)
        elif opcode == CRITERIA_DELETED:
            criterion_id = reader.read_u32()
            for entries in self.progress.values():
                entries.pop(criterion_id, None)
        else:
            if opcode == PLAYER_PROGRESS:
                actor, row = packets.character_update(reader)
                scope = "character"
            else:
                actor, row = packets.account_update(reader)
                scope = "account"
            if actor == world.char_guid:
                rows = self.progress[scope]
                criterion_id = row["criterion_id"]
                if rows.get(criterion_id) != row:
                    rows[criterion_id] = row
                    emit_data(world, "achievement_criterion", dict(row, scope=scope))

    def list_completed(self, world, query):
        rows = []
        requested_id = int(query) if query.isdecimal() else None
        name_filter = query.casefold() if requested_id is None else ""
        for achievement_id, completed in sorted(self.completed.items()):
            if requested_id is not None and requested_id != achievement_id:
                continue
            record = _lookup(world, achievement_id) or {}
            name = record.get("name")
            if name_filter and name_filter not in (name or "").casefold():
                continue
            rows.append(dict(completed, name=name, points=record.get("points")))
        return {"snapshot_received": self.player_loaded, "count": len(rows), "achievements": rows}

    def detail(self, world, achievement_id):
        record = _lookup(world, achievement_id)
        requirements = None
        if record is not None:
            try:
                requirements = world.client_catalog.achievement_requirements(record["criteria_tree_id"])
            except (OSError, ValueError, struct.error):
                pass
        for item in requirements or []:
            criterion_id = item["criterion_id"]
            item["progress"] = {scope: rows.get(criterion_id) for scope, rows in self.progress.items()}
        completion = self.completed.get(achievement_id)
        completed = bool(completion) if self.player_loaded or completion is not None else None
        return {"achievement_id": achievement_id, "definition": record, "completed": completed,
                "completion": completion, "criteria": requirements,
                "character_snapshot_received": self.player_loaded, "account_snapshot_received": self.account_loaded}

    def progress_snapshot(self, criterion_id):
        return {"character_snapshot_received": self.player_loaded, "account_snapshot_received": self.account_loaded,
                **{scope: [row for key, row in sorted(rows.items()) if criterion_id is None or key == criterion_id]
                   for scope, rows in self.progress.items()}}

    def execute(self, world, command, args):
        if command == "achievements":
            query = " ".join(args).strip().strip(chr(34))
            emit_data(world, "achievements", self.list_completed(world, query))
            return
        if len(args) > 1 or (command == "achievement-info" and not args):
            raise ValueError(f"invalid arguments for {command}. Use help for the command syntax.")
        entry = int(args[0]) if args else None
        if entry is not None and not 0 < entry <= 0xFFFFFFFF:
            raise ValueError("achievement and criterion IDs must be positive")
        if command == "achievement-info":
            emit_data(world, "achievement_info", self.detail(world, entry))
        else:
            emit_data(world, "achievement_progress", self.progress_snapshot(entry))
