"""Track the realm's cinematic sequences and prerendered movie requests."""

from collections import deque
from itertools import islice
import struct
from time import monotonic

from wowcli.session import emit_data


TRIGGER_CINEMATIC, TRIGGER_MOVIE = 0x0B01, 0x1C2E
NEXT_CAMERA = 0x1124
COMPLETE = {"cinematic": 0x1F34, "movie": 0x1362}
TRIGGERS = {TRIGGER_CINEMATIC: "cinematic", TRIGGER_MOVIE: "movie"}
AUTO_SKIP_SECONDS = 3.0
HISTORY_SIZE = 50
USAGE = "cutscene status [limit=N] | skip [cinematic|movie]"


class Cutscenes:
    def __init__(self):
        self.active = {}
        self.recent = deque(maxlen=HISTORY_SIZE)
        self.sequence = 0

    def receive(self, world, opcode, body):
        kind = TRIGGERS[opcode]
        cutscene_id, = struct.unpack("<I", body)
        if not cutscene_id:
            return
        if kind == "cinematic":
            world.send_packet(NEXT_CAMERA, b"")

        previous = self.active.pop(kind, None)
        if previous is not None:
            previous[0]["status"] = "superseded"
        self.sequence += 1
        record = {"kind": kind, "id": cutscene_id, "sequence": self.sequence, "status": "active"}
        if kind == "cinematic":
            record["cameras"] = world.client_catalog.cinematic_cameras(cutscene_id)
        self.active[kind] = (record, monotonic() + AUTO_SKIP_SECONDS)
        self.recent.append(record)
        emit_data(world, "cutscene_started", {**record, "auto_skip_seconds": AUTO_SKIP_SECONDS})

    def _send_completion(self, world, kind, reason):
        record, _ = self.active[kind]
        world.send_packet(COMPLETE[kind], b"")
        del self.active[kind]
        record.update(status="completion_sent", reason=reason)
        emit_data(world, "cutscene_completion_sent", record)
        return record

    def tick(self, world):
        now = monotonic()
        for kind, (_, deadline) in list(self.active.items()):
            if now >= deadline:
                self._send_completion(world, kind, "automatic")

    def finish_before_logout(self, world):
        for kind in list(self.active):
            self._send_completion(world, kind, "logout")

    def execute(self, world, args):
        if not args or args[0] == "status":
            limit = 10
            if len(args) == 2 and args[1].startswith("limit="):
                value = args[1].partition("=")[2]
                if value.isascii() and value.isdecimal() and len(value) <= 2:
                    limit = int(value)
                else:
                    raise ValueError(f"usage: {USAGE}")
            elif len(args) > 1:
                raise ValueError(f"usage: {USAGE}")
            if not 0 <= limit <= HISTORY_SIZE:
                raise ValueError(f"limit must be between 0 and {HISTORY_SIZE}")
            now = monotonic()
            active = [dict(record, remaining_ms=max(0, round((deadline - now) * 1000)))
                      for record, deadline in self.active.values()]
            emit_data(world, "cutscene_state", {"active": active,
                                               "recent": list(islice(reversed(self.recent), limit))})
            return

        if args[0] != "skip" or len(args) > 2 or len(args) == 2 and args[1] not in COMPLETE:
            raise ValueError(f"usage: {USAGE}")
        if len(args) == 1 and len(self.active) > 1:
            emit_data(world, "cutscene_result", {"status": "select_kind", "kinds": list(self.active)})
            return
        kind = args[1] if len(args) == 2 else next(iter(self.active), None)
        if kind not in self.active:
            emit_data(world, "cutscene_result", {"status": "not_active", "kind": kind})
            return
        record = self._send_completion(world, kind, "manual")
        emit_data(world, "cutscene_result", record)
